"""Starts the real server the way the installer does and checks the things
that have broken on a fresh PC before: pages that load but do nothing, live
updates that never arrive, a player whose state never reaches the phone, and
a qBittorrent whose Web UI won't start.

The qBittorrent and mpv checks need those programs and are skipped without
them, so the suite still runs anywhere."""

import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from couchcast import engine, health
from couchcast.config import Config, find_mpv, find_qbittorrent

ROOT = Path(__file__).resolve().parent.parent


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(url: str, seconds: float = 40) -> httpx.Response:
    deadline, last = time.monotonic() + seconds, None
    while time.monotonic() < deadline:
        try:
            r = httpx.get(url, timeout=3)
            if r.status_code < 500:
                return r
        except httpx.HTTPError as e:
            last = e
        time.sleep(0.4)
    raise AssertionError(f"{url} never answered: {last}")


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    """CouchCast as a real process, with no qBittorrent to talk to."""
    tmp = tmp_path_factory.mktemp("couchcast")
    port = free_port()
    posix = tmp.as_posix()
    (tmp / "config.toml").write_text(
        f'port = {port}\ndownload_dir = "{posix}/dl"\ndata_dir = "{posix}/data"\n'
        '[qbittorrent]\nmanaged = false\nlaunch = false\nurl = "http://127.0.0.1:9"\n'
        '[metadata]\nenabled = false\n', encoding="utf-8")
    log = open(tmp / "server.log", "w")
    proc = subprocess.Popen([sys.executable, "-m", "couchcast", "--headless", "--host", "127.0.0.1",
                             "--config", str(tmp / "config.toml")], cwd=ROOT, stdout=log, stderr=log)
    base = f"http://127.0.0.1:{port}"
    try:
        wait_for(base + "/api/state")
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()


def test_phone_page_and_its_script_load(server):
    page = httpx.get(server + "/")
    assert page.status_code == 200 and "phone.js" in page.text
    src = page.text.split('src="')[1].split('"')[0]
    script = httpx.get(server + src)
    # Windows often maps .js to text/plain, and browsers refuse to run modules served like that.
    assert script.status_code == 200
    assert script.headers["content-type"].split(";")[0] in ("text/javascript", "application/javascript")


def test_tv_page_loads(server):
    assert httpx.get(server + "/tv").status_code == 200
    assert httpx.get(server + "/api/qr.svg").headers["content-type"].startswith("image/svg")


def test_live_updates_arrive_over_a_websocket(server):
    # Without a WebSocket library uvicorn refuses the upgrade and the phone gets nothing live.
    from websockets.sync.client import connect
    with connect(server.replace("http", "ws") + "/ws", open_timeout=10) as ws:
        state = json.loads(ws.recv(timeout=10))
    assert {"items", "catalog", "player", "health"} <= set(state)


def test_a_dead_qbittorrent_is_reported_in_plain_words(server):
    for _ in range(40):   # the first connection attempt happens just after start-up
        problems = httpx.get(server + "/api/health").json()["problems"]
        if any(p["id"] == "engine" for p in problems):
            break
        time.sleep(0.25)
    engine_problem = next(p for p in problems if p["id"] == "engine")
    assert engine_problem["level"] == "error" and engine_problem["title"] == "Downloads aren't working"
    assert engine_problem["fix"] is None        # not CouchCast's own qBittorrent: can't restart it
    r = httpx.post(server + "/api/health/fix", json={"id": "engine"})
    assert r.status_code == 409 and "your own qBittorrent" in r.json()["error"]
    assert httpx.get(server + "/api/state").json()["health"] == problems


def test_missing_download_drive_is_reported(tmp_path):
    p = health.storage_problem(tmp_path / "not-there")
    assert p["level"] == "error" and p["id"] == "storage"
    assert health.storage_problem(tmp_path) is None


@pytest.mark.skipif(not find_mpv(Config()), reason="mpv isn't installed")
def test_player_reports_its_state_on_first_start():
    # On Windows the pipe connects before asyncio calls connection_made; the
    # first command used to fail and position/pause/volume never arrived.
    from couchcast.player import OBSERVED, Player

    async def run():
        p = Player(find_mpv(Config()), headless=True)
        try:
            await p.ensure_started()
            for _ in range(50):
                if set(OBSERVED) <= set(p.props):
                    break
                await asyncio.sleep(0.1)
            return set(p.props)
        finally:
            await p.shutdown()

    assert set(OBSERVED) <= asyncio.run(run())


@pytest.mark.skipif(not find_qbittorrent(Config()), reason="qBittorrent isn't installed")
def test_qbittorrent_serves_its_web_ui_from_a_private_profile(tmp_path):
    # The settings CouchCast writes must be ones this version of qBittorrent
    # accepts: 4.6.1 began requiring credentials, 5.x moved them to [WebUI].
    profile, port = tmp_path / "engine", free_port()
    engine.configure(engine.ini_path(profile), port, tmp_path / "dl")
    exe = find_qbittorrent(Config())
    args = [exe, f"--profile={profile}"] + ([f"--webui-port={port}"] if "nox" in exe.lower() else [])
    proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        r = wait_for(f"http://127.0.0.1:{port}/api/v2/app/version", 40)
        assert r.status_code == 200 and r.text.startswith("v"), engine.why_webui_is_down(engine.log_path(profile))
        httpx.post(f"http://127.0.0.1:{port}/api/v2/app/shutdown", timeout=5)
        proc.wait(20)
    finally:
        if proc.poll() is None:
            proc.kill()
        engine.stop(profile)
    assert os.path.isdir(engine.backup_dir(profile).parent)
    shutil.rmtree(profile, ignore_errors=True)
