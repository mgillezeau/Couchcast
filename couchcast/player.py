"""Drives a long-lived mpv process over its JSON IPC socket.

On Windows that socket is a named pipe, which only asyncio's Proactor event
loop (the default on Windows) can open asynchronously.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

from .config import IS_WINDOWS

log = logging.getLogger("couchcast.player")

OBSERVED = [
    "time-pos", "duration", "pause", "volume", "mute", "media-title",
    "paused-for-cache", "cache-buffering-state", "idle-active", "track-list",
    "sid", "aid",
]


class _Proto(asyncio.Protocol):
    def __init__(self, on_line: Callable[[dict], None], on_lost: Callable[[], None]):
        self.buf = b""
        self.on_line = on_line
        self.on_lost = on_lost
        self.transport: asyncio.Transport | None = None

    def connection_made(self, transport):
        self.transport = transport

    def data_received(self, data: bytes):
        self.buf += data
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            if line.strip():
                try:
                    self.on_line(json.loads(line))
                except json.JSONDecodeError:
                    log.debug("bad mpv line: %r", line)

    def connection_lost(self, exc):
        self.on_lost()


EventHandler = Callable[[str, dict], Awaitable[None]]


# Languages offered on the phone: name, and the codes video files use for it
# (two-letter, and the three-letter ones in both common spellings).
LANGUAGES = {
    "en": ("English", ["en", "eng"]), "es": ("Spanish", ["es", "spa"]), "fr": ("French", ["fr", "fre", "fra"]),
    "de": ("German", ["de", "ger", "deu"]), "it": ("Italian", ["it", "ita"]), "pt": ("Portuguese", ["pt", "por"]),
    "nl": ("Dutch", ["nl", "dut", "nld"]), "sv": ("Swedish", ["sv", "swe"]), "no": ("Norwegian", ["no", "nor", "nob"]),
    "da": ("Danish", ["da", "dan"]), "fi": ("Finnish", ["fi", "fin"]), "pl": ("Polish", ["pl", "pol"]),
    "ru": ("Russian", ["ru", "rus"]), "tr": ("Turkish", ["tr", "tur"]), "ar": ("Arabic", ["ar", "ara"]),
    "hi": ("Hindi", ["hi", "hin"]), "ja": ("Japanese", ["ja", "jpn"]), "ko": ("Korean", ["ko", "kor"]),
    "zh": ("Chinese", ["zh", "chi", "zho"]),
}
SUB_MODES = {
    "on": "Whenever a video has them in my language",
    "foreign": "Only when the audio isn't in my language",
    "off": "Off unless I turn them on",
}
SUB_SIZES = {"small": 0.8, "normal": 1.0, "large": 1.3, "huge": 1.7}
DEFAULT_PREFS = {"audio": "en", "subs": "en", "sub_mode": "on", "sub_size": "normal"}


def clean_prefs(prefs: dict | None) -> dict:
    """Playback preferences with anything unknown replaced by the default."""
    p = {**DEFAULT_PREFS, **(prefs or {})}
    for key, allowed in (("audio", LANGUAGES), ("subs", LANGUAGES), ("sub_mode", SUB_MODES), ("sub_size", SUB_SIZES)):
        if p.get(key) not in allowed:
            p[key] = DEFAULT_PREFS[key]
    return {k: p[k] for k in DEFAULT_PREFS}


def lang_codes(lang: str) -> list[str]:
    return LANGUAGES.get(lang, LANGUAGES["en"])[1]


def wanted_subtitle(tracks: list[dict], prefs: dict) -> int | None | bool:
    """Which subtitle track a video should start with: a track id, None for
    "off", or True for "leave it to mpv" (which picks by language)."""
    mode = prefs["sub_mode"]
    if mode == "off":
        return None
    if mode == "foreign":
        audio = next((t for t in tracks if t.get("type") == "audio" and t.get("selected")), None)
        lang = (audio or {}).get("lang")
        # No language label on the audio: assume it's yours rather than
        # putting subtitles over everything.
        if not lang or lang.lower() in lang_codes(prefs["audio"]):
            return None
        subs = [t for t in tracks if t.get("type") == "sub"]
        mine = next((t for t in subs if (t.get("lang") or "").lower() in lang_codes(prefs["subs"])), None)
        return mine["id"] if mine else None
    return True


class Player:
    def __init__(self, mpv_path: str | None, fullscreen: bool = True,
                 extra_args: list[str] | None = None, headless: bool = False, prefs: dict | None = None):
        self.prefs = clean_prefs(prefs)
        self.mpv_path = mpv_path
        self.fullscreen = fullscreen
        self.extra_args = extra_args or []
        self.headless = headless
        if IS_WINDOWS:
            self.ipc_path = r"\\.\pipe\couchcast-mpv-%d" % os.getpid()
        else:
            self.ipc_path = str(Path(tempfile.gettempdir()) / f"couchcast-mpv-{os.getpid()}.sock")
        self.proc: subprocess.Popen | None = None
        self.proto: _Proto | None = None
        self.props: dict[str, Any] = {}
        self.current: dict | None = None  # {"hash", "index", "title"}
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future] = {}
        self._handlers: list[EventHandler] = []
        self._start_lock = asyncio.Lock()
        self._seek_on_load: float | None = None
        self._next_meta: dict | None = None
        self._entries: dict[int, dict] = {}  # mpv playlist_entry_id -> {meta, position, duration}
        self._cur_entry: int | None = None
        self._pos_changed_at = 0.0

    def on_event(self, handler: EventHandler) -> None:
        self._handlers.append(handler)

    @property
    def available(self) -> bool:
        return bool(self.mpv_path)

    # process management ------------------------------------------------------
    def _args(self) -> list[str]:
        args = [
            self.mpv_path,
            "--idle=yes",
            "--force-window=no",
            "--keep-open=no",
            f"--input-ipc-server={self.ipc_path}",
            "--title=CouchCast",
            "--network-timeout=600",
            "--cache=yes",
            "--demuxer-max-bytes=400MiB",
            "--demuxer-readahead-secs=120",
            "--cache-pause-wait=3",
            "--hwdec=auto-safe",
            "--sub-auto=fuzzy",
            f"--slang={','.join(lang_codes(self.prefs['subs']))}",
            f"--alang={','.join(lang_codes(self.prefs['audio']))}",
            f"--sub-scale={SUB_SIZES[self.prefs['sub_size']]}",
            "--no-terminal",
            "--input-default-bindings=yes",
        ]
        if self.headless:
            args += ["--vo=null", "--ao=null"]
        elif self.fullscreen:
            args += ["--fullscreen", "--ontop"]
        return args + self.extra_args

    async def ensure_started(self) -> None:
        async with self._start_lock:
            if self.proc and self.proc.poll() is None and self.proto:
                return
            if not self.mpv_path:
                raise RuntimeError("mpv not found. Install it or set player.mpv_path in config.toml")
            if not IS_WINDOWS and os.path.exists(self.ipc_path):
                os.unlink(self.ipc_path)
            log.info("Starting mpv")
            flags = subprocess.CREATE_NO_WINDOW if IS_WINDOWS else 0
            self.proc = subprocess.Popen(self._args(), stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         creationflags=flags)
            await self._connect()
            for i, name in enumerate(OBSERVED, start=1):
                await self.command("observe_property", i, name)

    async def _connect(self) -> None:
        loop = asyncio.get_running_loop()
        self.proto = None

        def factory():
            return _Proto(self._on_message, self._on_lost)

        for _ in range(100):
            if self.proc.poll() is not None:
                raise RuntimeError(f"mpv exited immediately (code {self.proc.returncode})")
            try:
                if IS_WINDOWS:
                    if not hasattr(loop, "create_pipe_connection"):
                        raise RuntimeError("Windows needs the Proactor event loop for mpv IPC")
                    transport, proto = await loop.create_pipe_connection(factory, self.ipc_path)
                else:
                    transport, proto = await loop.create_unix_connection(factory, self.ipc_path)
                # On Windows the pipe connection returns before connection_made
                # has run, so set the transport here: otherwise the very first
                # command fails with "mpv not running" and the property
                # observers (position, pause, volume...) are never registered.
                proto.transport = transport
                self.proto = proto
                return
            except (FileNotFoundError, ConnectionRefusedError, OSError):
                await asyncio.sleep(0.1)
        raise RuntimeError("Could not connect to mpv's IPC socket")

    def _on_lost(self) -> None:
        log.info("mpv connection closed")
        self.proto = None
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(RuntimeError("mpv went away"))
        self._pending.clear()
        self.props.clear()
        if self.current:
            entry = self._entries.get(self._cur_entry) or {}
            self.current = None
            self._entries.clear()
            self._cur_entry = None
            asyncio.get_running_loop().create_task(
                self._emit("end-file", {"reason": "quit", **entry}))
            asyncio.get_running_loop().create_task(self._emit("player-died", {}))

    def _on_message(self, msg: dict) -> None:
        if "request_id" in msg and msg["request_id"] in self._pending:
            fut = self._pending.pop(msg["request_id"])
            if not fut.done():
                if msg.get("error") == "success":
                    fut.set_result(msg.get("data"))
                else:
                    fut.set_exception(RuntimeError(f"mpv: {msg.get('error')}"))
            return
        event = msg.get("event")
        if event == "property-change":
            name, data = msg["name"], msg.get("data")
            self.props[name] = data
            entry = self._entries.get(self._cur_entry)
            if name == "time-pos":
                self._pos_changed_at = time.monotonic()
            if entry and data is not None and name in ("time-pos", "duration"):
                entry["position" if name == "time-pos" else "duration"] = data
        elif event == "start-file":
            eid = msg.get("playlist_entry_id")
            self._entries[eid] = {"meta": self._next_meta, "position": 0, "duration": 0}
            self._cur_entry = eid
            self.current = self._next_meta
        elif event == "end-file":
            entry = self._entries.pop(msg.get("playlist_entry_id"), None) or {}
            if msg.get("playlist_entry_id") == self._cur_entry:
                self._cur_entry = None
                self.current = None
            msg = {**msg, **entry}
        elif event == "file-loaded" and self._seek_on_load:
            pos, self._seek_on_load = self._seek_on_load, None
            asyncio.get_running_loop().create_task(self._safe("seek", pos, "absolute"))
        if event:
            asyncio.get_running_loop().create_task(self._emit(event, msg))

    async def _emit(self, event: str, msg: dict) -> None:
        for h in self._handlers:
            try:
                await h(event, msg)
            except Exception:
                log.exception("player event handler failed")

    async def _safe(self, *args):
        try:
            return await self.command(*args)
        except Exception as e:
            log.debug("mpv command %s failed: %s", args, e)

    async def command(self, *args, timeout: float = 5.0):
        if not self.proto or not self.proto.transport:
            raise RuntimeError("mpv not running")
        rid = next(self._ids)
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        self.proto.transport.write(json.dumps({"command": list(args), "request_id": rid}).encode() + b"\n")
        return await asyncio.wait_for(fut, timeout)

    async def shutdown(self) -> None:
        if self.proc and self.proc.poll() is None:
            await self._safe("quit")
            try:
                self.proc.wait(3)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    # high-level controls ---------------------------------------------------------
    async def play(self, source: str, title: str, start: float, meta: dict) -> None:
        await self.ensure_started()
        self._next_meta = {**meta, "title": title}
        self._seek_on_load = start if start > 0 else None
        await self.command("set_property", "force-media-title", title)
        await self.command("loadfile", source, "replace")
        await self.command("set_property", "pause", False)

    async def stop(self) -> None:
        await self._safe("stop")

    async def toggle_pause(self) -> None:
        await self._safe("cycle", "pause")

    async def seek(self, seconds: float, mode: str = "relative") -> None:
        await self._safe("seek", seconds, mode)

    async def set_volume(self, vol: float) -> None:
        await self._safe("set_property", "volume", max(0, min(130, vol)))

    async def cycle(self, prop: str) -> None:
        if prop in ("sub", "audio"):
            await self._safe("cycle", prop)
            await self._safe("show-text", "${%s}" % ("sub" if prop == "sub" else "audio"), 1500)

    async def set_track(self, kind: str, track_id) -> None:
        prop = {"sub": "sid", "audio": "aid"}[kind]
        await self._safe("set_property", prop, track_id if track_id is not None else "no")

    async def toggle_subs(self) -> None:
        """Captions on/off. Turning on picks English if there is one."""
        sid = self.props.get("sid")
        if sid not in (None, False, "no"):
            await self._safe("set_property", "sid", "no")
            await self._safe("show-text", "Subtitles off", 1200)
            return
        subs = [t for t in (self.props.get("track-list") or []) if t.get("type") == "sub"]
        if not subs:
            await self._safe("show-text", "No subtitles for this video", 1500)
            return
        mine = lang_codes(self.prefs["subs"])
        pick = next((t for t in subs if (t.get("lang") or "").lower() in mine), subs[0])
        await self._safe("set_property", "sid", pick["id"])
        await self._safe("show-text", "Subtitles: ${sub}", 1500)

    async def set_prefs(self, prefs: dict) -> dict:
        """Change playback preferences. Takes effect straight away, including
        on whatever is playing."""
        self.prefs = clean_prefs({**self.prefs, **prefs})
        if self.proc and self.proc.poll() is None and self.proto:
            await self._safe("set_property", "slang", lang_codes(self.prefs["subs"]))
            await self._safe("set_property", "alang", lang_codes(self.prefs["audio"]))
            await self._safe("set_property", "sub-scale", SUB_SIZES[self.prefs["sub_size"]])
            if self.current:
                await self.apply_subtitle_choice(announce=True)
        return self.prefs

    async def apply_subtitle_choice(self, announce: bool = False) -> None:
        """Start a video with subtitles on or off as the preferences say."""
        tracks = await self._safe("get_property", "track-list") or self.props.get("track-list") or []
        want = wanted_subtitle(tracks, self.prefs)
        if want is True:
            if announce:   # preference just changed mid-video: let mpv choose again by language
                await self._safe("set_property", "sid", "auto")
            return
        await self._safe("set_property", "sid", want if want is not None else "no")

    async def add_subtitle(self, path: str) -> None:
        await self._safe("sub-add", path, "auto")

    def current_position(self) -> tuple[dict, float, float] | None:
        entry = self._entries.get(self._cur_entry)
        if not entry or not entry["meta"]:
            return None
        return entry["meta"], entry["position"], entry["duration"]

    def state(self) -> dict:
        p = self.props
        playing = bool(self.current) and not p.get("idle-active", True)
        tracks = [
            {"id": t.get("id"), "type": t.get("type"), "lang": t.get("lang"),
             "title": t.get("title"), "selected": t.get("selected", False)}
            for t in (p.get("track-list") or []) if t.get("type") in ("audio", "sub")
        ]
        return {
            "available": self.available,
            "playing": playing,
            "current": self.current if playing else None,
            "position": p.get("time-pos"),
            "duration": p.get("duration"),
            "paused": p.get("pause", False),
            # mpv doesn't always flag a stall when its reads block on our
            # stream, so also call it buffering if the clock stopped moving.
            "buffering": playing and (bool(p.get("paused-for-cache")) or (
                not p.get("pause") and time.monotonic() - self._pos_changed_at > 1.5)),
            "cache_percent": p.get("cache-buffering-state"),
            "volume": p.get("volume"),
            "subs_on": p.get("sid") not in (None, False, "no"),
            "tracks": tracks,
        }
