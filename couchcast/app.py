"""The CouchCast server: web API for the phone, TV screen, and the stream that
feeds mpv while a torrent is still downloading."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import mimetypes
import shutil
import socket
import time
from contextlib import asynccontextmanager
from pathlib import Path, PurePath

import httpx
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import engine, health, updates
from .config import IS_WINDOWS, Config, find_mpv, find_qbittorrent
from .jackett import Jackett, JackettError
from .jackett import server_config as jackett_config
from .managed_jackett import ManagedJackett
from .db import DB
from .catalog import Catalog
from .follows import Follows
from .library import Library, pretty_title
from .metadata import Metadata
from .player import Player
from .qbit import Qbit, QbitError
from .ranking import rank
from .search import Search
from .sources import SourceError, SourceManager
from .updates import Updates

log = logging.getLogger("couchcast")
STATIC = Path(__file__).parent / "static"

# Python reads file types from the Windows registry, which often says .js is
# "text/plain". Browsers refuse to run JavaScript modules served like that,
# which leaves the phone app dead. Declare our own types, whatever it says.
for _mime, _ext in (("text/javascript", ".js"), ("text/css", ".css"), ("image/svg+xml", ".svg"),
                    ("application/manifest+json", ".webmanifest"), ("text/html", ".html")):
    mimetypes.add_type(_mime, _ext)
CHUNK = 1 << 20
ADOPT_KEEP_OLD = 7 * 86400   # how long carried-over downloads stay (paused) in the old qBittorrent

MIME = {".mkv": "video/x-matroska", ".mp4": "video/mp4", ".m4v": "video/mp4",
        ".webm": "video/webm", ".avi": "video/x-msvideo", ".mov": "video/quicktime",
        ".ts": "video/mp2t", ".m2ts": "video/mp2t"}


def lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no packets sent; just picks the LAN interface
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


class CouchCast:
    def __init__(self, cfg: Config, headless_player: bool = False):
        self.cfg = cfg
        self.db = DB(cfg.data_dir / "couchcast.db")
        q = cfg.qbittorrent
        self.engine_profile: Path | None = cfg.data_dir / "engine" if q.managed else None
        if q.managed:
            # CouchCast's own qBittorrent: private profile, its own port.
            self.qbit = Qbit(f"http://127.0.0.1:{q.managed_port}",
                             launch_args=[f"--profile={self.engine_profile}"],
                             before_launch=self._prepare_engine,
                             diagnose=lambda: engine.why_webui_is_down(engine.log_path(self.engine_profile)))
        else:
            self.qbit = Qbit(q.url, q.username, q.password,
                             diagnose=lambda: engine.why_webui_is_down(engine.default_log()))
        self._qbit_failures = 0
        self._last_adopt_check = time.monotonic()
        self._started_at = time.monotonic()
        self._last_playing = time.monotonic()
        self.updates = Updates(self.db, cfg.updates.check, cfg.updates.auto)
        self.follows = Follows(self)
        mode = cfg.search.jackett
        managed = IS_WINDOWS and (mode == "managed" or (
            mode == "auto" and updates.install_home() and (
                (cfg.data_dir / "jackett/profile/ServerConfig.json").exists() or not jackett_config())))
        self.managed = ManagedJackett(cfg.data_dir, cfg.search.jackett_port) if managed else None
        self.jackett = Jackett(self.managed.url if self.managed else None)
        self.jackett_task = None
        # Changes whenever the pages' files change; open pages reload when it does.
        self.static_version = hashlib.sha1(
            b"".join(p.read_bytes() for p in sorted(STATIC.iterdir()) if p.is_file())).hexdigest()[:10]
        self._engine_error: str | None = None
        self._storage_health: tuple[float, dict | None] = (0.0, None)
        self.library = Library(self.qbit, self.db, cfg.download_dir, cfg.ready_bytes,
                               cfg.data_dir / "downloads")
        self.catalog = Catalog(self.library)
        self.metadata = Metadata(self.db, cfg.data_dir / "images", cfg.metadata.enabled,
                                 cfg.metadata.tmdb_api_key)
        self._last_payload = ""
        self._storage: tuple[float, dict] | None = None
        self.sources = SourceManager(self.db, cfg.search.all_sources(),
                                     self.managed.config if self.managed else jackett_config)
        self.search = Search(self.sources.as_sources(), self.jackett)
        self.search.disabled = set(self.db.get_setting("jackett_disabled", []))
        self.player = Player(find_mpv(cfg), cfg.player.fullscreen, cfg.player.extra_args,
                             headless=headless_player, prefs=self.db.get_setting("playback"))
        self.player.on_event(self._on_player_event)
        self.sockets: set[WebSocket] = set()
        self.toasts: list[dict] = []
        self.lan_url = f"http://{lan_ip()}:{cfg.port}"
        self._task: asyncio.Task | None = None
        self._last_save = 0.0
        self._last_qbit_try = 0.0
        self._kick = asyncio.Event()

    # lifecycle -------------------------------------------------------------
    async def start(self) -> None:
        # Don't wait for qBittorrent before answering: the phone and TV get a
        # page straight away, and the loop connects (and reconnects) by itself.
        self.library.error = "Starting the download engine…"
        self._started_at = time.monotonic()
        self.library.restore_direct()
        self.jackett_task = asyncio.create_task(self._watch_jackett())
        self._task = asyncio.create_task(self._loop())
        log.info("Phone remote: %s   TV screen: %s/tv", self.lan_url, self.lan_url)

    def _prepare_engine(self) -> None:
        """Runs right before CouchCast starts its own qBittorrent: close a
        stuck copy, carry downloads over on the first run, repair settings."""
        profile = self.engine_profile
        engine.stop(profile)
        adopted = engine.adopt_downloads(profile)
        if adopted:
            self.db.set_setting("engine_adopted", {"hashes": adopted, "at": time.time()})
        engine.configure(engine.ini_path(profile), self.cfg.qbittorrent.managed_port, self.cfg.download_dir)

    async def _connect_qbit(self) -> None:
        self._last_qbit_try = time.monotonic()
        q = self.cfg.qbittorrent
        exe = find_qbittorrent(self.cfg)
        try:
            if q.managed and not exe:
                raise QbitError("qBittorrent isn't installed on this PC. Run the CouchCast install line again.")
            v = await self.qbit.ensure_running(exe, q.launch or q.managed)
            log.info("qBittorrent %s connected", v)
            self._qbit_failures = 0
            self._engine_error = None
            self.library.error = None
            await self._finish_adopting()
        except QbitError as e:
            log.error("%s", e)
            self._qbit_failures += 1
            self._engine_error = str(e)   # the reason; library.error only knows "not reachable"
            self.library.error = str(e)

    def _qbit_retry_delay(self) -> float:
        """Seconds to wait before trying to bring qBittorrent back: quick at
        first, then backing off so a broken install isn't restarted forever."""
        return min(300.0, 10.0 * 2 ** max(0, self._qbit_failures - 1))

    async def _finish_adopting(self) -> None:
        """After downloads were carried over to CouchCast's own qBittorrent:
        re-verify the unfinished ones (their saved state may be a little old),
        and take them off the qBittorrent they came from, keeping the files,
        so two programs don't manage the same download."""
        job = self.db.get_setting("engine_adopted")
        if not job or not self.engine_profile:
            return
        try:
            ours = {t["hash"]: t for t in await self.qbit.get("/torrents/info")}
            if not job.get("rechecked"):
                for h, t in ours.items():
                    if h in job["hashes"] and t.get("progress", 0) < 1:
                        await self.qbit.recheck(h)
                job["rechecked"] = True
                self.db.set_setting("engine_adopted", job)
        except QbitError as e:
            log.warning("re-verifying carried-over downloads: %s", e)
            return
        # Two programs mustn't manage the same download. Straight away, pause
        # them in the qBittorrent they came from; only a week later take them
        # off it (files kept). In between, going back to the previous
        # CouchCast (windows\rollback.ps1) still finds its library there.
        q = self.cfg.qbittorrent
        age = time.time() - job.get("at", 0)
        final = age > ADOPT_KEEP_OLD
        if job.get("paused") and not final:
            return
        old = Qbit(q.url, q.username, q.password)
        try:
            theirs = {t["hash"] for t in await old.torrents()}
            mine = [h for h in job["hashes"] if h in theirs and h in ours]  # only once our copy really has it
            for h in mine:
                if final:
                    await old.delete(h, delete_files=False)
                else:
                    await old.pause(h)
            if final:
                log.info("Took CouchCast's downloads off the qBittorrent at %s (files kept)", q.url)
                self.db.delete_setting("engine_adopted")
            else:
                log.info("Paused CouchCast's %d download(s) in the qBittorrent at %s; CouchCast's own has them now",
                         len(mine), q.url)
                job["paused"] = True
                self.db.set_setting("engine_adopted", job)
        except QbitError:
            # That qBittorrent isn't running, so it isn't touching them
            # either. Try again later; after two weeks leave it be.
            if age > 2 * ADOPT_KEEP_OLD:
                self.db.delete_setting("engine_adopted")
        finally:
            await old.close()

    async def _watch_jackett(self) -> None:
        """Connect Jackett automatically once it's installed and running."""
        while True:
            try:
                if self.db.get_setting("jackett_dismissed"):
                    if self.managed:
                        self.managed.stop()
                    await asyncio.sleep(5)
                    continue
                if self.managed:
                    await self.managed.start()
                if await self.sources.connect_jackett():
                    self.reload_sources()
                    self.toast("Jackett connected. Choose sites in Search.")
                    self.kick()
                if self.managed and self.managed.status:
                    if await self.jackett.ready():
                        self.managed.status = ""
                await asyncio.sleep(3 if self.managed else 30)
            except Exception as exc:
                log.warning("Jackett startup failed (%s)", type(exc).__name__)
                if self.managed:
                    self.managed.status = "Could not start Jackett. Check the network and port. Retrying in a minute."
                await asyncio.sleep(60)

    def reload_sources(self) -> None:
        self.search.sources = self.sources.as_sources()

    async def stop(self) -> None:
        self.save_progress()
        if self._task:
            self._task.cancel()
        if self.jackett_task:
            self.jackett_task.cancel()
            await asyncio.gather(self.jackett_task, return_exceptions=True)
        if self.managed:
            self.managed.stop()
        await self.player.shutdown()
        await self.qbit.close()
        await self.metadata.close()
        await self.search.close()
        await self.library.http.close()

    async def _loop(self) -> None:
        while True:
            try:
                if self._last_qbit_try:
                    await self.library.refresh()
                if self.library.error and (not self._last_qbit_try or
                                           time.monotonic() - self._last_qbit_try > self._qbit_retry_delay()):
                    await self._connect_qbit()  # first start, or qBittorrent quit or crashed: bring it back
                    if not self.library.error:
                        await self.library.refresh()
                await self._autoplay()
                self._check_updates()
                if not self.library.error and time.monotonic() - self._last_adopt_check > 3600:
                    self._last_adopt_check = time.monotonic()
                    await self._finish_adopting()
                if not self.library.error:
                    asyncio.create_task(self.follows.tick())   # new episodes of followed shows
                self._track_speed()
                self._fetch_metadata()
                if time.monotonic() - self._last_save > 5:
                    self.save_progress()
                await self.broadcast()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("tick failed")
            try:
                await asyncio.wait_for(self._kick.wait(), 1.0)
            except asyncio.TimeoutError:
                pass
            self._kick.clear()

    def _track_speed(self) -> None:
        """Remember how fast downloads actually go, to estimate start times.
        The best recent speed counts, fading 10% a day so a move to slower
        internet is noticed."""
        total = sum(t.info.get("dlspeed", 0) for t in self.library.torrents.values())
        now = time.time()
        best = self.connection_speed()
        if total > (best or 0):
            self.db.set_setting("speed", {"bps": total, "at": now})

    def connection_speed(self) -> float | None:
        s = self.db.get_setting("speed")
        if not s:
            return None
        days = (time.time() - s["at"]) / 86400
        return s["bps"] * 0.9 ** days

    async def add(self, source: str, autoplay: bool, files: list[str] | None = None,
                  hint: dict | None = None) -> str:
        torrent = None
        if source.startswith("http"):
            source, torrent = await self._fetch_torrent(source)
        return await self.library.add(source, autoplay, files, torrent, hint)

    async def _fetch_torrent(self, url: str) -> tuple[str, bytes | None]:
        """Download a .torrent ourselves (proxy-aware, and we learn its hash
        immediately). Indexer links sometimes redirect to a magnet instead."""
        c = self.search.client
        for _ in range(6):
            r = await c.get(url, follow_redirects=False)
            if r.is_redirect:
                loc = r.headers.get("location", "")
                if loc.startswith("magnet:"):
                    return loc, None
                url = str(r.url.join(loc))
                continue
            r.raise_for_status()
            if not r.content.startswith(b"d"):
                raise QbitError("That link didn't return a torrent file")
            return url, r.content
        raise QbitError("Too many redirects fetching the torrent")

    def _fetch_metadata(self) -> None:
        if self.metadata.enabled and not self.metadata._busy:
            wanted = self.catalog.wanted_metadata(self.catalog.build())

            async def run():
                if await self.metadata.fill_missing(wanted):
                    self.kick()
            asyncio.create_task(run())

    def kick(self) -> None:
        self._kick.set()

    def toast(self, text: str, play: str | None = None) -> None:
        self.toasts.append({"id": time.time(), "text": text, "play": play})
        self.toasts = self.toasts[-5:]

    # playback ----------------------------------------------------------------
    def save_progress(self) -> None:
        self._last_save = time.monotonic()
        pos = self.player.current_position()
        if pos:
            meta, position, duration = pos
            if position and duration:
                self.db.save_progress(meta["hash"], meta["index"], position, duration)

    async def play(self, h: str, idx: int | None = None, from_start: bool = False) -> None:
        st = self.library.torrents.get(h)
        if not st or not st.files:
            raise HTTPException(409, "Still fetching torrent info, try again in a moment")
        if idx is None:
            idx = self.library.default_file(h)
        f = st.file(idx) if idx is not None else None
        if f is None or f.kind != "video":
            raise HTTPException(404, "No playable video in this torrent")
        path = st.disk_path(f)
        if (st.complete or f.progress >= 1.0) and path:
            source = str(path)
        else:
            source = f"http://127.0.0.1:{self.cfg.port}/stream/{h}/{idx}"
        start = 0.0 if from_start else self.library.resume_point(h, idx)
        self.save_progress()
        info = self.catalog.locate(h, idx) or {}
        title = " · ".join(x for x in (info.get("title"), info.get("subtitle")) if x) \
            or pretty_title(PurePath(f.name).name)
        meta = {"hash": h, "index": idx, "local": path is not None and source == str(path),
                "kind": info.get("kind"), "item_id": info.get("id"), "show": info.get("title"),
                "subtitle": info.get("subtitle"), "art": info.get("art"), "poster": info.get("poster")}
        await self.player.play(source, title, start, meta)
        self.kick()

    async def _autoplay(self) -> None:
        """Tell the phone when something you asked for is ready to watch.
        Never starts playback by itself: that could cut off whatever is on."""
        for item in self.db.items():
            if not item["autoplay"]:
                continue
            h = item["hash"]
            st = self.library.torrents.get(h)
            idx = self.library.default_file(h)
            if not st or idx is None:
                continue
            f = st.file(idx)
            if f and self.library.is_ready(st, f):
                self.db.set_item(h, autoplay=0)
                info = self.catalog.locate(h, idx) or {}
                name = " · ".join(x for x in (info.get("title"), info.get("subtitle")) if x) \
                    or pretty_title(PurePath(f.name).name)
                self.toast(f"Ready to watch: {name}", play=f"{h}:{idx}")

    async def _on_player_event(self, event: str, msg: dict) -> None:
        if event == "end-file":
            meta, pos, dur = msg.get("meta"), msg.get("position"), msg.get("duration")
            reason = msg.get("reason")
            if meta and dur:
                watched = True if reason == "eof" else None
                self.db.save_progress(meta["hash"], meta["index"], pos or 0, dur, watched)
            if meta and reason == "eof":
                info = self.catalog.locate(meta["hash"], meta["index"]) or {}
                if info.get("next"):
                    self.toast(f"Up next: {info['next_label']}")
                    try:
                        await self.play(*info["next"], from_start=True)
                    except HTTPException as e:
                        self.toast(e.detail)
            if reason == "error":
                self.toast("mpv couldn't play that file")
        elif event == "file-loaded":
            await self._load_external_subs()
            await self.player.apply_subtitle_choice()
        elif event == "player-died":
            self.toast("Player closed")
        self.kick()

    async def _load_external_subs(self) -> None:
        cur = self.player.current
        if not cur:
            return
        st = self.library.torrents.get(cur["hash"])
        video = st.file(cur["index"]) if st else None
        if not st or not video:
            return
        vdir = PurePath(video.name).parent
        for f in st.files:
            if f.kind != "sub" or f.progress < 1.0:
                continue
            if cur.get("local") and PurePath(f.name).parent == vdir:
                continue  # mpv's --sub-auto already picks these up
            p = st.disk_path(f)
            if p:
                await self.player.add_subtitle(str(p))

    def storage(self) -> dict | None:
        """How full the download drive is, and how much of it is CouchCast's."""
        if self._storage and time.monotonic() - self._storage[0] < 10:
            return self._storage[1]
        try:
            du = shutil.disk_usage(self.cfg.download_dir)
        except OSError:
            return None
        ours = 0
        for st in self.library.torrents.values():
            if hasattr(st, "ranges"):  # direct download
                ours += sum(min(st.ranges[f.index].total(), f.size) for f in st.live_files())
            else:
                ours += st.info.get("completed") or int(st.info.get("size", 0) * st.info.get("progress", 0))
        used = du.total - du.free
        info = {"total": du.total, "free": du.free, "used": used, "couchcast": min(ours, used),
                "path": str(self.cfg.download_dir)}
        self._storage = (time.monotonic(), info)
        return info

    def _run_script(self, name: str, *args: str) -> None:
        """Start one of the windows\\*.ps1 scripts on its own, hidden, so it
        carries on even if it stops this process."""
        script = updates.ROOT / "windows" / name
        if not IS_WINDOWS or not script.is_file():
            raise RuntimeError("That only works on the Windows install of CouchCast.")
        updates.run_detached(script, *args, cwd=updates.ROOT)

    def restart(self) -> None:
        """Restart CouchCast (not the PC). Downloads carry on; the TV screen stays up."""
        if not self.updates.can_apply():
            raise RuntimeError("This copy of CouchCast wasn't set up by the installer, so it can't restart itself.")
        log.info("Restart requested from the phone")
        self._run_script("restart.ps1")

    def extra_problems(self) -> list[dict]:
        """Problems that aren't about the engine, player or disk (see health.py)."""
        p = self.updates.problem()
        return [p] if p else []

    def _check_updates(self) -> None:
        """Look for a new release now and then; install it by itself once
        nothing has been playing for a while (see updates.py)."""
        now = time.monotonic()
        if self.player.state()["playing"]:
            self._last_playing = now
        if not self.updates.enabled:
            return
        asyncio.create_task(self.updates.check())
        if self.updates.should_auto_apply(now - self._last_playing):
            try:
                self.save_progress()
                self.updates.apply()
                self.toast(f"Updating CouchCast to {self.updates.latest()}…")
            except (RuntimeError, OSError) as e:
                log.warning("couldn't start the update: %s", e)
                self.updates.auto = False   # don't retry every second

    # state -------------------------------------------------------------------
    def state(self) -> dict:
        snap = self.library.snapshot()
        snap["health"] = health.problems(self)
        snap["update"] = self.updates.state()
        snap["app_version"] = self.static_version
        snap["catalog"] = self.catalog.build()
        followed = self.follows.all()
        for s in snap["catalog"]["shows"]:
            s["followed"] = s["id"] in followed
        snap["following"] = self.follows.snapshot(snap["catalog"]) if followed else []
        snap["metadata_enabled"] = self.metadata.enabled
        snap["player"] = self.player.state()
        cur = self.player.current if snap["player"]["playing"] else None
        info = self.catalog.locate(cur["hash"], cur["index"], snap["catalog"]) if cur else None
        snap["player"]["next"] = info and info.get("next_label")
        snap["player"]["prev"] = info and info.get("prev_label")
        snap["toasts"] = self.toasts
        snap["lan_url"] = self.lan_url
        snap["search_enabled"] = bool(self.search.sources)
        snap["search_sources"] = [s.name for s in self.search.sources]
        snap["speed"] = self.connection_speed()
        snap["storage"] = self.storage()
        snap["download_dir"] = str(self.cfg.download_dir)
        snap["ready_bytes"] = self.cfg.ready_bytes
        return snap

    async def broadcast(self) -> None:
        if not self.sockets:
            return
        payload = json.dumps(self.state())
        if payload == self._last_payload:
            return
        self._last_payload = payload
        dead = []
        for ws in list(self.sockets):
            try:
                await ws.send_text(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.sockets.discard(ws)


def create_app(cfg: Config, headless_player: bool = False, log_file: str | None = None) -> FastAPI:
    cc = CouchCast(cfg, headless_player)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await cc.start()
        try:
            yield
        finally:
            await cc.stop()

    app = FastAPI(title="CouchCast", lifespan=lifespan)
    app.state.cc = cc
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    # Pages link to /v/<version>/..., with the version taken from the files'
    # contents, so a phone can never keep running an old cached copy of the
    # app after an update.
    version = cc.static_version

    def page(name: str) -> Response:
        html = (STATIC / name).read_text(encoding="utf-8").replace("/static/", f"/v/{version}/")
        return Response(html, media_type="text/html", headers={"Cache-Control": "no-cache"})

    @app.get("/v/{ver}/{name}")
    async def versioned(ver: str, name: str):
        path = (STATIC / name).resolve()
        if path.parent != STATIC.resolve() or not path.is_file():
            raise HTTPException(404)
        media = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        cache = "public, max-age=31536000, immutable" if ver == version else "no-cache"
        return FileResponse(path, media_type=media, headers={"Cache-Control": cache})

    @app.get("/")
    async def phone():
        return page("phone.html")

    @app.get("/tv")
    async def tv():
        return page("tv.html")

    @app.get("/manifest.webmanifest")
    async def manifest():
        return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")

    @app.get("/api/state")
    async def state():
        return cc.state()

    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        await sock.accept()
        cc.sockets.add(sock)
        await sock.send_text(json.dumps(cc.state()))
        try:
            while True:
                await sock.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            cc.sockets.discard(sock)

    @app.get("/api/qr.svg")
    async def qr():
        import qrcode
        import qrcode.image.svg
        img = qrcode.make(cc.lan_url, image_factory=qrcode.image.svg.SvgPathFillImage, box_size=10, border=1)
        buf = io.BytesIO()
        img.save(buf)
        return Response(buf.getvalue(), media_type="image/svg+xml")

    async def body(req: Request) -> dict:
        try:
            return await req.json()
        except Exception:
            return {}

    @app.get("/api/health")
    async def get_health():
        return {"problems": health.problems(cc)}

    @app.post("/api/health/fix")
    async def fix_health(req: Request):
        b = await body(req)
        try:
            await health.fix(cc, str(b.get("id") or ""))
        except RuntimeError as e:
            raise HTTPException(409, f"Couldn't fix it: {e}")
        cc.kick()
        return {"ok": True, "problems": health.problems(cc)}

    # ---- things that used to need a trip to the PC
    @app.get("/api/prefs")
    async def get_prefs():
        from .player import LANGUAGES, SUB_MODES, SUB_SIZES
        return {"prefs": cc.player.prefs, "languages": {k: v[0] for k, v in LANGUAGES.items()},
                "sub_modes": SUB_MODES, "sub_sizes": list(SUB_SIZES)}

    @app.post("/api/prefs")
    async def set_prefs(req: Request):
        prefs = await cc.player.set_prefs(await body(req))
        cc.db.set_setting("playback", prefs)
        return {"prefs": prefs}

    def site_status(sites):
        return {"ok": True, "sites": [{**site, "enabled": site["id"] not in cc.search.disabled}
                                      for site in sites]}

    @app.get("/api/jackett")
    async def jackett_sites():
        try:
            return site_status(await cc.jackett.sites())
        except JackettError as e:
            return {"ok": False, "reason": str(e), "sites": []}

    @app.get("/api/jackett/catalog")
    async def jackett_catalog(q: str = "", language: str = "", category: str = ""):
        try:
            return {"sites": await cc.jackett.catalog(q, language=language, category=category, limit=1000)}
        except JackettError as e:
            raise HTTPException(409, str(e))

    @app.post("/api/jackett/{action}")
    async def jackett_change(action: str, req: Request):
        b = await body(req)
        try:
            site_id = str(b.get("id") or "")
            if action == "toggle":
                sites = await cc.jackett.sites()
                if not any(s["id"] == site_id for s in sites) or type(b.get("enabled")) is not bool:
                    raise HTTPException(400, "Choose an existing site and enable or disable it.")
                if b["enabled"]:
                    cc.search.disabled.discard(site_id)
                else:
                    cc.search.disabled.add(site_id)
                cc.db.set_setting("jackett_disabled", sorted(cc.search.disabled))
                return site_status(sites)
            if action == "add":
                await cc.jackett.add(site_id)
            elif action == "remove":
                await cc.jackett.remove(site_id)
                cc.search.disabled.discard(site_id)
                cc.db.set_setting("jackett_disabled", sorted(cc.search.disabled))
            elif action == "test":
                return site_status(await cc.jackett.test_all())
            else:
                raise HTTPException(404, "unknown action")
        except (JackettError, RuntimeError) as e:
            raise HTTPException(409, str(e))
        await cc.sources.connect_jackett()
        cc.reload_sources()
        cc.kick()
        return site_status(await cc.jackett.sites())

    @app.get("/api/log")
    async def tail_log(lines: int = 80):
        """The end of CouchCast's log, for reading on the phone."""
        if not log_file or not Path(log_file).is_file():
            return {"lines": [], "path": log_file}
        with open(log_file, "rb") as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - 40_000))
            text = fh.read().decode("utf-8", errors="replace")
        return {"lines": text.splitlines()[-max(1, min(lines, 400)):], "path": str(log_file)}

    @app.post("/api/restart")
    async def restart():
        try:
            cc.save_progress()
            cc.restart()
        except RuntimeError as e:
            raise HTTPException(409, str(e))
        return {"ok": True}

    @app.post("/api/follow")
    async def follow(req: Request):
        b = await body(req)
        sid = str(b.get("id") or "")
        if b.get("follow", True):
            show = cc.catalog.find("show", sid)
            if not show:
                raise HTTPException(404, "That show isn't in your library")
            cc.follows.follow(show)
        else:
            cc.follows.unfollow(sid)
        cc.kick()
        return {"ok": True, "followed": cc.follows.is_followed(sid)}

    @app.get("/api/update")
    async def update_check():
        await cc.updates.check(force=True)
        return cc.updates.state()

    @app.post("/api/update")
    async def update_apply(req: Request):
        b = await body(req)
        if cc.player.state()["playing"] and not b.get("force"):
            raise HTTPException(409, "Something is playing. Stop it first, or CouchCast will update later by itself.")
        try:
            cc.save_progress()
            cc.updates.apply()
        except (RuntimeError, OSError) as e:
            raise HTTPException(409, str(e))
        cc.kick()
        return {"ok": True}

    @app.post("/api/add")
    async def add(req: Request):
        b = await body(req)
        source = (b.get("source") or "").strip()
        if not (source.startswith("magnet:") or source.startswith("http")):
            raise HTTPException(400, "Paste a magnet link or a .torrent URL")
        hint = None
        if b.get("title"):
            hint = {"title": str(b["title"])[:200], "year": b.get("year") if isinstance(b.get("year"), int) else None}
        try:
            h = await cc.add(source, bool(b.get("autoplay", True)), b.get("files") or None, hint)
        except QbitError as e:
            raise HTTPException(502, str(e))
        except httpx.HTTPError as e:
            raise HTTPException(502, f"Couldn't fetch the torrent: {e}")
        cc.kick()
        return {"hash": h}

    @app.post("/api/play")
    async def play(req: Request):
        b = await body(req)
        try:
            await cc.play(b["hash"], b.get("index"), bool(b.get("from_start")))
        except RuntimeError as e:
            raise HTTPException(500, str(e))
        return {"ok": True}

    @app.post("/api/remove")
    async def remove(req: Request):
        b = await body(req)
        cur = cc.player.current
        if cur and cur["hash"] == b["hash"]:
            await cc.player.stop()
        await cc.library.remove(b["hash"], bool(b.get("delete_files", True)))
        cc.kick()
        return {"ok": True}

    @app.post("/api/watched")
    async def watched(req: Request):
        b = await body(req)
        p = cc.db.progress().get((b["hash"], b["index"]), {})
        cc.db.save_progress(b["hash"], b["index"], 0 if not b.get("watched") else p.get("duration", 0),
                            p.get("duration", 0), bool(b.get("watched")))
        cc.kick()
        return {"ok": True}

    @app.post("/api/player/{action}")
    async def player(action: str, req: Request):
        b = await body(req)
        v = b.get("value")
        p = cc.player
        if action == "toggle":
            await p.toggle_pause()
        elif action == "seek":
            await p.seek(float(v), "relative")
        elif action == "seek_abs":
            await p.seek(float(v), "absolute")
        elif action == "stop":
            cc.save_progress()
            await p.stop()
        elif action == "volume":
            await p.set_volume(float(v))
        elif action in ("cycle_sub", "cycle_audio"):
            await p.cycle(action.split("_")[1])
        elif action == "track":
            await p.set_track(b["kind"], v)
        elif action == "subs":
            await p.toggle_subs()
        elif action in ("next", "prev"):
            cur = p.current
            info = cc.catalog.locate(cur["hash"], cur["index"]) if cur else None
            target = info and info.get(action)
            if not target:
                raise HTTPException(404, "No next episode" if action == "next" else "No previous episode")
            await cc.play(*target, from_start=False)
        else:
            raise HTTPException(404, "unknown action")
        await asyncio.sleep(0.05)
        cc.kick()
        return {"ok": True}

    @app.get("/img")
    async def img(u: str):
        try:
            got = await cc.metadata.image(u)
        except Exception:
            got = None
        if not got:
            raise HTTPException(404)
        path, mime = got
        return FileResponse(path, media_type=mime, headers={"Cache-Control": "public, max-age=604800"})

    @app.get("/api/library/{kind}/{item_id}")
    async def details(kind: str, item_id: str):
        if kind not in ("show", "movie"):
            raise HTTPException(404)
        found = cc.catalog.find(kind, item_id)
        if not found:
            raise HTTPException(404, "Not in your library anymore")
        return found

    @app.post("/api/watched_many")
    async def watched_many(req: Request):
        b = await body(req)
        prog = cc.db.progress()
        for fid in b.get("ids", []):
            h, _, idx = fid.rpartition(":")
            p = prog.get((h, int(idx)), {})
            dur = p.get("duration", 0)
            cc.db.save_progress(h, int(idx), dur if b.get("watched") else 0, dur, bool(b.get("watched")))
        cc.kick()
        return {"ok": True}

    @app.post("/api/delete_file")
    async def delete_file(req: Request):
        b = await body(req)
        h, idx = b.get("hash"), b.get("index")
        if not h or not isinstance(idx, int):
            raise HTTPException(400, "hash and index required")
        cur = cc.player.current
        if cur and cur["hash"] == h and cur["index"] == idx:
            cc.save_progress()
            await cc.player.stop()
        try:
            whole = await cc.library.delete_file(h, idx)
        except FileNotFoundError:
            raise HTTPException(404, "Already gone")
        except QbitError as e:
            raise HTTPException(502, str(e))
        cc._storage = None
        cc.kick()
        return {"ok": True, "removed_download": whole}

    @app.get("/api/sources")
    async def sources():
        result = await cc.sources.overview()
        if cc.managed:
            result["jackett"].update(managed=True, status=cc.managed.status, url=cc.managed.url)
        return result

    @app.post("/api/sources/add")
    async def add_source(req: Request):
        b = await body(req)
        try:
            kind = "web" if b.get("kind") == "web" else "torznab"
            result = await cc.sources.add(str(b.get("name") or ""), str(b.get("url") or ""),
                                          str(b.get("apikey") or ""), kind=kind)
        except SourceError as e:
            raise HTTPException(400, f"That source didn't work: {e}")
        cc.reload_sources()
        cc.kick()
        return result

    @app.post("/api/sources/remove")
    async def remove_source(req: Request):
        b = await body(req)
        cc.sources.remove(str(b.get("url") or ""))
        cc.reload_sources()
        cc.kick()
        return {"ok": True}

    @app.post("/api/sources/jackett")
    async def reconnect_jackett():
        cc.sources.reconnect_jackett_allowed()
        if cc.managed:
            return {"ok": True}
        result = await cc.sources.connect_jackett()
        cc.reload_sources()
        cc.kick()
        if result is None:
            raise HTTPException(400, "Jackett isn't answering yet. Is it running on the PC?")
        return result

    @app.post("/api/remove_many")
    async def remove_many(req: Request):
        b = await body(req)
        cur = cc.player.current
        for h in b.get("hashes", []):
            if cur and cur["hash"] == h:
                await cc.player.stop()
            await cc.library.remove(h, bool(b.get("delete_files", True)))
        cc._storage = None
        cc.kick()
        return {"ok": True}

    @app.post("/api/fix_match")
    async def fix_match(req: Request):
        b = await body(req)
        if not b.get("key") or not (b.get("query") or "").strip():
            raise HTTPException(400, "Type the show or movie name")
        cc.db.set_meta_query(b["key"], b["query"].strip())
        cc.kick()
        return {"ok": True}

    @app.get("/api/search/stream")
    async def search_stream(q: str):
        async def results():
            if q.strip():
                async for snapshot in cc.search.progress(q.strip(), cc.jackett):
                    yield json.dumps(snapshot) + "\n"
        return StreamingResponse(results(), media_type="application/x-ndjson",
                                 headers={"Cache-Control": "no-store"})

    @app.get("/api/search")
    async def search(q: str):
        if not q.strip():
            return {"sections": [], "errors": []}
        return await cc.search.search(q.strip())

    @app.get("/api/title/{tid:path}")
    async def title(tid: str):
        try:
            t = await cc.search.title(tid)
        except Exception as e:
            raise HTTPException(502, f"Couldn't load that title: {e}")
        if not t:
            raise HTTPException(404, "Nothing downloadable there")
        ranked = rank(t["releases"], cc.connection_speed(), cfg.ready_bytes, cfg.search.max_resolution)
        t["releases"] = ranked["releases"]
        t["speed"] = ranked["speed"]
        t["speed_measured"] = cc.connection_speed() is not None
        for r in t["releases"]:  # JSON can't carry infinity
            for k in ("start_secs", "finish_secs"):
                if r[k] == float("inf"):
                    r[k] = None
        return t

    @app.api_route("/stream/{h}/{idx}", methods=["GET", "HEAD"])
    async def stream(h: str, idx: int, request: Request):
        st = cc.library.torrents.get(h)
        f = st.file(idx) if st else None
        if not f:
            raise HTTPException(404)
        size = f.size
        start, end = 0, size - 1
        status = 200
        rng = request.headers.get("range")
        if rng and rng.startswith("bytes="):
            a, _, b = rng[6:].split(",")[0].partition("-")
            if a:
                start = int(a)
                end = min(int(b), size - 1) if b else size - 1
            else:  # suffix range: last N bytes
                start = max(0, size - int(b))
            if start >= size:
                return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
            status = 206
        headers = {"Accept-Ranges": "bytes", "Content-Length": str(end - start + 1)}
        if status == 206:
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        mime = MIME.get(PurePath(f.name).suffix.lower()) or mimetypes.guess_type(f.name)[0] \
            or "application/octet-stream"
        if request.method == "HEAD":
            return Response(status_code=status, headers=headers, media_type=mime)

        async def body_iter():
            pos = start
            while pos <= end:
                n = min(CHUNK, end - pos + 1)
                await cc.library.wait_for_range(h, idx, pos, pos + n - 1)
                path = None
                while path is None:
                    path = st.disk_path(f)
                    if path is None:
                        await asyncio.sleep(0.5)
                data = await asyncio.to_thread(_read, path, pos, n)
                if not data:
                    await asyncio.sleep(0.5)
                    continue
                pos += len(data)
                yield data

        return StreamingResponse(body_iter(), status_code=status, headers=headers, media_type=mime)

    @app.exception_handler(HTTPException)
    async def http_err(request: Request, exc: HTTPException):
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)

    return app


def _read(path: Path, pos: int, n: int) -> bytes:
    with open(path, "rb") as fh:
        fh.seek(pos)
        return fh.read(n)
