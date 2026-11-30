"""What's wrong, in plain words, and whether CouchCast can fix it itself.

Every problem that used to show up only as a line in couchcast.log (or as a
page where nothing happened when you tapped) is checked here and sent to the
phone and the TV with the rest of the state. A problem is a dict:

    id      which check ("engine", "player", "storage", "live", "update")
    level   "error" (something doesn't work) or "warn" (it will soon)
    title   one short sentence
    detail  what's going on / what to do, one or two sentences
    fix     label for a button, when CouchCast can try to fix it itself
"""

from __future__ import annotations

import logging
import os
import shutil
import time
from pathlib import Path

log = logging.getLogger("couchcast.health")
LOW_SPACE = 2e9


def _websocket_library() -> bool:
    for name in ("websockets", "wsproto"):
        try:
            __import__(name)
            return True
        except ImportError:
            pass
    return False


HAS_WEBSOCKETS = _websocket_library()


def storage_problem(download_dir: Path) -> dict | None:
    if not download_dir.is_dir():
        return {"id": "storage", "level": "error", "title": "The download drive is missing",
                "detail": f"CouchCast saves videos to {download_dir}, which isn't there. "
                          "If it's a memory card or USB drive, put it back in.",
                "fix": "Check again"}
    if not os.access(download_dir, os.W_OK):
        return {"id": "storage", "level": "error", "title": "CouchCast can't save to the download folder",
                "detail": f"Windows won't let it write to {download_dir}.", "fix": "Check again"}
    try:
        free = shutil.disk_usage(download_dir).free
    except OSError:
        return None
    if free < LOW_SPACE:
        return {"id": "storage", "level": "warn", "title": "Almost out of space",
                "detail": f"Only {free / 1e9:.1f} GB left on the download drive. "
                          "Delete things you've watched to make room.", "fix": None}
    return None


def problems(cc) -> list[dict]:
    """Everything currently wrong, most serious first. Cheap: called on every
    state update."""
    out: list[dict] = []
    err = cc.library.error and (cc._engine_error or cc.library.error)
    if err and not cc._engine_error and time.monotonic() - cc._started_at < 45:
        err = None   # still starting up: not a problem yet
    if err:
        managed = cc.engine_profile is not None
        out.append({"id": "engine", "level": "error", "title": "Downloads aren't working",
                    "detail": err if err.endswith(".") else err + ".",
                    "fix": "Fix it" if managed else None})
    if not cc.player.available:
        out.append({"id": "player", "level": "error", "title": "The video player is missing",
                    "detail": "mpv wasn't found on the PC, so nothing can play on the TV. "
                              "Run the CouchCast install line again on the PC.", "fix": None})
    now = time.monotonic()
    if now - cc._storage_health[0] > 10:   # touching the disk every second is wasteful
        cc._storage_health = (now, storage_problem(cc.cfg.download_dir))
    if cc._storage_health[1]:
        out.append(cc._storage_health[1])
    if not HAS_WEBSOCKETS:
        out.append({"id": "live", "level": "warn", "title": "Live updates are off",
                    "detail": "A part of CouchCast is missing (the 'websockets' package), so this screen "
                              "refreshes once a second instead of instantly. Run the install line again.",
                    "fix": None})
    out.extend(cc.extra_problems())
    out.sort(key=lambda p: p["level"] != "error")
    return out


async def fix(cc, problem_id: str) -> None:
    """Try to fix one problem. Raises RuntimeError with a plain reason if it
    can't be fixed from here."""
    if problem_id == "engine":
        if cc.engine_profile is None:
            raise RuntimeError("CouchCast is set to use your own qBittorrent, so it can't restart it. "
                               "Close and reopen qBittorrent on the PC.")
        log.info("Fix requested: restarting CouchCast's qBittorrent")
        cc._qbit_failures = 0
        await cc._connect_qbit()   # closes a stuck copy, repairs settings, starts it
        if cc.library.error:
            raise RuntimeError(cc.library.error)
        await cc.library.refresh()
    elif problem_id == "storage":
        try:
            cc.cfg.download_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        cc._storage_health = (0.0, None)
        cc._storage = None
        p = storage_problem(cc.cfg.download_dir)
        if p and p["level"] == "error":
            raise RuntimeError(p["detail"])
    else:
        raise RuntimeError("That one can't be fixed from the phone.")
