"""Minimal async client for the qBittorrent Web API (v4.x and v5.x)."""

from __future__ import annotations

import asyncio
import base64
import logging
import re
import subprocess
import time
from urllib.parse import parse_qs, urlparse

import httpx

log = logging.getLogger("couchcast.qbit")

TAG = "couchcast"


class QbitError(RuntimeError):
    pass


def infohash_from_magnet(uri: str) -> str | None:
    """Return the lowercase hex v1 infohash in a magnet link, if any."""
    if not uri.startswith("magnet:"):
        return None
    for xt in parse_qs(urlparse(uri).query).get("xt", []):
        m = re.fullmatch(r"urn:btih:([0-9a-fA-F]{40}|[A-Za-z2-7]{32})", xt)
        if m:
            h = m.group(1)
            if len(h) == 32:
                h = base64.b32decode(h.upper()).hex()
            return h.lower()
    return None


class Qbit:
    def __init__(self, url: str, username: str = "", password: str = "",
                 launch_args: list[str] | None = None, before_launch=None, diagnose=None):
        """launch_args / before_launch: extra arguments for qBittorrent, and
        something to run right before starting it, when CouchCast runs a copy
        of its own. diagnose: returns why the Web UI is down, if known."""
        self.url = url.rstrip("/")
        self.username = username
        self.password = password
        self.launch_args = launch_args or []
        self.before_launch = before_launch
        self.diagnose = diagnose
        # trust_env=False: never route local qBittorrent calls through a system proxy
        self.client = httpx.AsyncClient(base_url=self.url + "/api/v2", timeout=15, trust_env=False)
        self._logged_in = False
        self._proc: subprocess.Popen | None = None

    async def close(self) -> None:
        await self.client.aclose()

    # plumbing --------------------------------------------------------------
    async def _login(self) -> None:
        if not self.username:
            return
        r = await self.client.post(
            "/auth/login", data={"username": self.username, "password": self.password}
        )
        if r.text.strip() != "Ok.":
            raise QbitError("qBittorrent login failed: check username/password in config.toml")
        self._logged_in = True

    async def _req(self, method: str, path: str, **kw) -> httpx.Response:
        for attempt in range(2):
            try:
                r = await self.client.request(method, path, **kw)
            except httpx.TransportError as e:
                raise QbitError(f"qBittorrent not reachable at {self.url}: {e}") from e
            if r.status_code == 403 and attempt == 0:
                await self._login()
                continue
            if r.status_code >= 400:
                raise QbitError(f"qBittorrent {path} -> HTTP {r.status_code}: {r.text[:200]}")
            return r
        raise QbitError("qBittorrent refused the request (403). Enable 'Bypass authentication "
                        "for clients on localhost' or set username/password.")

    async def get(self, path: str, **params):
        return (await self._req("GET", path, params=params)).json()

    async def post(self, path: str, **data) -> str:
        return (await self._req("POST", path, data=data)).text

    # lifecycle ---------------------------------------------------------------
    async def version(self) -> str:
        return (await self._req("GET", "/app/version")).text

    async def ensure_running(self, exe: str | None, launch: bool, timeout: float = 30) -> str:
        try:
            return await self.version()
        except QbitError:
            if not (launch and exe):
                raise
        if self._proc and self._proc.poll() is None and not self.before_launch:
            # Ours is still running but its Web UI isn't answering. Launching
            # it again wouldn't help: the new copy just pops the running one's
            # window up on the TV and exits.
            raise QbitError(
                "qBittorrent is running but its Web UI isn't answering at "
                f"{self.url}. Close qBittorrent, run `python -m couchcast "
                "setup-qbittorrent`, and check qBittorrent's log."
            )
        if self._proc and self._proc.poll() is not None:
            log.warning("qBittorrent exited (code %s), restarting it", self._proc.returncode)
        if self.before_launch:
            # CouchCast's own copy: close a stuck one and repair its settings.
            await asyncio.to_thread(self.before_launch)
        port = urlparse(self.url).port or 8080
        args = [exe, *self.launch_args]
        if "nox" in exe.lower():
            args.append(f"--webui-port={port}")
        log.info("Starting qBittorrent: %s", " ".join(args))
        try:
            self._proc = subprocess.Popen(args, stdin=subprocess.DEVNULL,
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as e:
            raise QbitError(f"qBittorrent couldn't be started from {exe} ({e.strerror or e})") from e
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            await asyncio.sleep(1)
            try:
                return await self.version()
            except QbitError:
                if self._proc.poll() is not None:
                    break
        why = self.diagnose() if self.diagnose else None
        if self.before_launch:
            raise QbitError("The download engine (qBittorrent) didn't start"
                            + (f": {why}." if why else ". CouchCast will keep trying."))
        raise QbitError(
            "qBittorrent didn't come up" + (f": {why}" if why else "")
            + ". Run `python -m couchcast setup-qbittorrent` to enable its Web UI, then try again."
        )

    # torrents ----------------------------------------------------------------
    async def torrents(self) -> list[dict]:
        return await self.get("/torrents/info", tag=TAG)

    async def all_hashes(self) -> set[str]:
        return {t["hash"] for t in await self.get("/torrents/info")}

    async def find(self, infohash: str) -> str | None:
        """qBittorrent's ID for a torrent given any of its infohashes. For
        hybrid v1+v2 torrents the ID is the truncated v2 hash, not the v1
        hash a magnet link usually carries."""
        for t in await self.get("/torrents/info"):
            ids = {t["hash"], t.get("infohash_v1") or "", (t.get("infohash_v2") or "")[:40]}
            if infohash in ids:
                return t["hash"]
        return None

    async def files(self, h: str) -> list[dict]:
        return await self.get("/torrents/files", hash=h)

    async def properties(self, h: str) -> dict:
        return await self.get("/torrents/properties", hash=h)

    async def piece_states(self, h: str) -> list[int]:
        return await self.get("/torrents/pieceStates", hash=h)

    async def add(self, source: str, save_path: str, torrent: bytes | None = None) -> str:
        """Add a magnet/URL, or a .torrent's bytes; returns qBittorrent's ID
        for it once qBittorrent knows it."""
        from .torrentfile import infohash_v1

        before = await self.all_hashes()
        known = infohash_v1(torrent) if torrent else infohash_from_magnet(source)
        fields = {
            "urls": source,
            "savepath": save_path,
            "tags": TAG,
            "sequentialDownload": "true",
            "firstLastPiecePrio": "true",
        }
        existing = await self.find(known) if known else None
        if torrent:
            fields.pop("urls")
            r = await self._req("POST", "/torrents/add", data=fields,
                                files={"torrents": ("file.torrent", torrent, "application/x-bittorrent")})
            text = r.text
        else:
            text = await self.post("/torrents/add", **fields)
        if existing:  # already in qBittorrent: adopt it
            await self.post("/torrents/addTags", hashes=existing, tags=TAG)
            await self.ensure_sequential(existing)
            return existing
        if text.strip() == "Fails." and not known:
            raise QbitError("qBittorrent rejected that torrent (bad link, or already added).")
        for _ in range(30):
            if known:
                found = await self.find(known)
                if found:
                    return found
            else:
                new = (await self.all_hashes()) - before
                if new:
                    return new.pop()
            await asyncio.sleep(0.5)
        raise QbitError("Torrent was sent to qBittorrent but never showed up.")

    async def ensure_sequential(self, h: str, info: dict | None = None, reapply: bool = False) -> None:
        """Make sure a torrent downloads in order with each file's first and
        last pieces fetched early (players read the index at the end of MKV/MP4).
        `reapply` forces qBittorrent to recompute the first/last pieces, which
        is needed after file priorities change."""
        if info is None:
            rows = await self.get("/torrents/info", hashes=h)
            if not rows:
                return
            info = rows[0]
        if not info.get("seq_dl"):
            await self.post("/torrents/toggleSequentialDownload", hashes=h)
        if info.get("f_l_piece_prio"):
            if reapply:
                await self.post("/torrents/toggleFirstLastPiecePrio", hashes=h)
                await self.post("/torrents/toggleFirstLastPiecePrio", hashes=h)
        else:
            await self.post("/torrents/toggleFirstLastPiecePrio", hashes=h)

    async def set_file_priority(self, h: str, indexes: list[int], prio: int) -> None:
        if indexes:
            await self.post("/torrents/filePrio", hash=h,
                            id="|".join(map(str, indexes)), priority=str(prio))

    async def recheck(self, h: str) -> None:
        await self.post("/torrents/recheck", hashes=h)

    async def delete(self, h: str, delete_files: bool = True) -> None:
        await self.post("/torrents/delete", hashes=h,
                        deleteFiles="true" if delete_files else "false")

    async def pause(self, h: str) -> None:
        try:
            await self.post("/torrents/stop", hashes=h)  # v5
        except QbitError:
            await self.post("/torrents/pause", hashes=h)  # v4

    async def resume(self, h: str) -> None:
        try:
            await self.post("/torrents/start", hashes=h)
        except QbitError:
            await self.post("/torrents/resume", hashes=h)
