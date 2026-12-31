"""Offline checks for private Jackett and search across multiple sites."""

import asyncio
import hashlib
import io
import json
import socket
import zipfile

import httpx
import pytest

from couchcast import managed_jackett as managed
from couchcast.jackett import Jackett, JackettError
from couchcast.search import Search, Source
from couchcast.sources import find_jackett


def test_install_verifies_archive_before_extraction(tmp_path, monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Jackett/JackettConsole.exe", "test")
    data = buf.getvalue()
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=data)))
    monkeypatch.setattr(httpx, "stream", client.stream)
    with pytest.raises(ValueError, match="checksum"):
        managed.install(tmp_path)
    assert not (tmp_path / managed.VERSION).exists()
    monkeypatch.setattr(managed, "SHA256", hashlib.sha256(data).hexdigest())
    exe = managed.install(tmp_path)
    client.close()
    assert managed.install(tmp_path) == exe
    assert exe.read_bytes() == b"test"


def test_managed_config_is_private_and_preserved(tmp_path, monkeypatch):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        m = managed.ManagedJackett(tmp_path, sock.getsockname()[1])
    m.profile.mkdir(parents=True)
    cfg = m.profile / "ServerConfig.json"
    cfg.write_text(json.dumps({"APIKey": "keep", "AllowExternal": True}))
    calls = []

    class Process:
        pid = 42
        stopped = False

        def __init__(self, args, **kwargs):
            calls.append(args)

        def poll(self):
            return 0 if self.stopped else None

        def terminate(self):
            self.stopped = True

        def wait(self, timeout):
            assert self.stopped

    monkeypatch.setattr(managed, "lifetime_job", lambda pid: pid)
    monkeypatch.setattr(managed, "install", lambda root: "JackettConsole.exe")
    monkeypatch.setattr(managed.subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    monkeypatch.setattr(managed.subprocess, "Popen", Process)

    async def run():
        await m.start()
        await m.start()
        assert len(calls) == 1 and m.profile in calls[0]
        assert m.config()["AllowExternal"] is False
        assert m.config()["LocalBindAddress"] == "127.0.0.1"
        assert find_jackett(m.config)["apikey"] == "keep"
        m.stop()
        assert m.proc.stopped
        await m.start()
        assert len(calls) == 2
        m.stop()

    asyncio.run(run())


def test_catalog_and_per_site_health():
    def handler(req):
        if req.url.path == "/UI/Login":
            return httpx.Response(200)
        if req.method == "POST":
            return httpx.Response(204 if req.url.path.endswith("/alpha/test") else 500)
        configured = req.url.params["configured"] == "true"
        return httpx.Response(200, json=[
            {"id": "alpha", "name": "Alpha", "language": "en-US", "configured": configured,
             "caps": [{"ID": "5010"}]},
            {"id": "beta", "name": "Beta", "language": "fr-FR", "configured": configured},
        ])

    j = Jackett("http://jackett.test", httpx.MockTransport(handler))
    assert [s["id"] for s in asyncio.run(j.catalog(language="en", category="5"))] == ["alpha"]
    results = asyncio.run(j.test_all())
    assert all(s["tested"] for s in results)
    assert not results[0]["error"] and results[1]["error"]
    with pytest.raises(JackettError):
        asyncio.run(j.remove("../server"))


def test_stream_separates_sites_merges_magnets_and_keeps_good_results():
    class Dashboard(Jackett):
        async def sites(self):
            return [{"id": key, "name": key} for key in ["slow", "fast", "down"]]

    async def run():
        gate = asyncio.Event()

        async def feed(req):
            if "/down/" in req.url.path:
                raise httpx.ConnectError("unavailable")
            slow = "/slow/" in req.url.path
            if slow:
                await gate.wait()
            seeds = 10 if slow else 2
            xml = f"""<rss xmlns:t="http://torznab.com/schemas/2015/feed"><channel><item>
                <title>Sample.2025.1080p</title><link>magnet:?xt=urn:btih:{"a"*40}&amp;dn={seeds}</link>
                <t:attr name="seeders" value="{seeds}"/></item></channel></rss>"""
            return httpx.Response(200, text=xml)

        s = Search([Source("Jackett", "http://127.0.0.1/indexers/all/results/torznab/api",
                           "private-key", jackett=True)])
        await s.local_client.aclose()
        s.local_client = httpx.AsyncClient(transport=httpx.MockTransport(feed))
        try:
            async for snapshot in s.progress("sample", Dashboard()):
                assert "private-key" not in str(snapshot)
                if snapshot["sections"] and not gate.is_set():
                    assert snapshot["pending"] > 0
                    gate.set()
            assert snapshot["pending"] == 0 and len(snapshot["errors"]) == 1
            title = await s.title(snapshot["sections"][0]["titles"][0]["id"])
            assert len(title["releases"]) == 1
            assert title["releases"][0]["seeders"] == 10
        finally:
            await s.close()

    asyncio.run(asyncio.wait_for(run(), 10))

def test_disabled_sites_stay_out_of_search_even_if_dashboard_goes_offline():
    class Dashboard(Jackett):
        offline = False

        async def sites(self):
            if self.offline:
                raise JackettError("offline")
            return [{"id": key, "name": key} for key in ["alpha", "beta"]]

    async def run():
        visited = []
        dashboard = Dashboard()
        search = Search([Source("Jackett", "http://localhost/indexers/all/results/torznab/api",
                                jackett=True)], dashboard)
        search.disabled = {"beta"}

        async def record(source, query):
            visited.append(source.name)
            return []

        search._torznab_search = record
        try:
            await search.search("sample")
            assert visited == ["alpha"]
            dashboard.offline = True
            assert (await search.search("sample"))["errors"]
            assert visited == ["alpha"]
        finally:
            await search.close()

    asyncio.run(run())
