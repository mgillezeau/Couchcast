"""Knows which version is installed, whether a newer release exists, and how
to start the updater.

Releases are tags on GitHub ("v1.2.0") made from the VERSION file. The work
of updating is done by windows\\update.ps1, outside this process (it has to
stop and replace CouchCast): it keeps the previous version, checks that the
new one actually starts, and puts the old one back if it doesn't. What
happened is left in update-status.json for us to report.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import time
from pathlib import Path

import httpx

from .config import IS_WINDOWS
from .db import DB

log = logging.getLogger("couchcast.updates")
REPO = "mgillezeau/couchcast"
ROOT = Path(__file__).resolve().parent.parent
CHECK_EVERY = 6 * 3600
IDLE_BEFORE_AUTO = 20 * 60


def parse_version(v: str | None) -> tuple[int, ...]:
    """'v1.10.2' -> (1, 10, 2). Anything unreadable sorts lowest."""
    nums = re.findall(r"\d+", (v or "").split("-")[0].split("+")[0])
    return tuple(int(n) for n in nums[:4]) if nums else (0,)


def current_version(root: Path = ROOT) -> str:
    try:
        return (root / "VERSION").read_text(encoding="utf-8").strip() or "0"
    except OSError:
        return "0"


def install_home(root: Path = ROOT) -> Path | None:
    """The folder the one-line installer made (…\\CouchCast, holding app\\),
    or None when running from a developer's checkout, which never updates
    itself."""
    if (IS_WINDOWS and root.name == "app" and (root / ".venv").is_dir()
            and (root / "windows" / "update.ps1").is_file() and not (root / ".git").exists()):
        return root.parent
    return None


def run_detached(script: Path, *args: str, cwd: Path | None = None) -> None:
    """Start a PowerShell script, hidden, that outlives this process (it's
    usually about to stop or replace us).

    Two things matter here, both learned the hard way:
      * DETACHED_PROCESS gives PowerShell no console at all and it then does
        nothing, silently. CREATE_NO_WINDOW gives it a hidden one.
      * Python's venv launcher runs the real interpreter inside a job that
        is killed when the launcher is, so the script must break away from
        that job or it dies halfway through stopping us.
    """
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
           "-File", str(script), *args]
    base = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    for flags in (base | subprocess.CREATE_BREAKAWAY_FROM_JOB, base):
        try:
            subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=flags, close_fds=True, cwd=str(cwd or script.parent))
            return
        except OSError as e:   # a job that doesn't allow breaking away: try without
            last = e
    raise RuntimeError(f"Couldn't start {script.name}: {last}")


class Updates:
    def __init__(self, db: DB, enabled: bool = True, auto: bool = True, root: Path = ROOT):
        self.db = db
        self.root = root
        self.home = install_home(root)
        self.enabled = enabled
        self.auto = auto
        self.current = current_version(root)
        self.started = False
        self._checking = False

    # what we know ------------------------------------------------------------
    def latest(self) -> str | None:
        return (self.db.get_setting("update_latest") or {}).get("version")

    def last_result(self) -> dict | None:
        """What the updater reported the last time it ran, if it has."""
        if not self.home:
            return None
        try:
            return json.loads((self.home / "update-status.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return None

    def failed_version(self) -> str | None:
        r = self.last_result()
        return r.get("failed") if r and not r.get("ok") else None

    def available(self) -> bool:
        latest = self.latest()
        return bool(latest and parse_version(latest) > parse_version(self.current))

    def can_apply(self) -> bool:
        return self.home is not None

    def state(self) -> dict:
        r = self.last_result() or {}
        return {"current": self.current, "latest": self.latest(), "available": self.available(),
                "can_apply": self.can_apply(), "auto": self.auto and self.enabled, "updating": self.started,
                "rolled_back": r.get("failed") if r.get("rolled_back") and not r.get("manual") else None,
                "checked_at": (self.db.get_setting("update_latest") or {}).get("at")}

    def problem(self) -> dict | None:
        """An update that didn't take is worth telling people about once it
        has been undone; they're still on a working version."""
        failed = self.failed_version()
        if (self.last_result() or {}).get("manual"):
            return None   # they chose to go back; nothing to warn about
        if failed and parse_version(failed) > parse_version(self.current):
            return {"id": "update", "level": "warn", "title": f"Update {failed} didn't work and was undone",
                    "detail": f"CouchCast is still on {self.current}, which works. "
                              "It won't try that update again by itself.", "fix": None}
        return None

    # checking ----------------------------------------------------------------
    async def check(self, force: bool = False) -> None:
        if not self.enabled or self._checking:
            return
        seen = self.db.get_setting("update_latest") or {}
        if not force and time.time() - seen.get("at", 0) < CHECK_EVERY:
            return
        self._checking = True
        try:
            async with httpx.AsyncClient(timeout=15, follow_redirects=True,
                                         headers={"User-Agent": "CouchCast", "Accept": "application/vnd.github+json"}) as c:
                r = await c.get(f"https://api.github.com/repos/{REPO}/releases/latest")
            if r.status_code == 404:        # no releases published yet
                self.db.set_setting("update_latest", {"version": None, "at": time.time()})
                return
            r.raise_for_status()
            tag = r.json().get("tag_name") or ""
            self.db.set_setting("update_latest", {"version": tag.lstrip("v") or None, "at": time.time()})
            if self.available():
                log.info("Update available: %s (installed: %s)", tag, self.current)
        except (httpx.HTTPError, ValueError) as e:
            log.info("Couldn't check for updates: %s", e)
            # try again in an hour rather than every tick
            self.db.set_setting("update_latest", {**seen, "at": time.time() - CHECK_EVERY + 3600})
        finally:
            self._checking = False

    def should_auto_apply(self, idle_seconds: float) -> bool:
        return (self.enabled and self.auto and self.can_apply() and not self.started and self.available()
                and self.latest() != self.failed_version() and idle_seconds >= IDLE_BEFORE_AUTO)

    # applying ----------------------------------------------------------------
    def apply(self) -> None:
        """Start the updater. It stops this process, so nothing after this
        call can be relied on."""
        if not self.home:
            raise RuntimeError("This copy of CouchCast wasn't set up by the installer, so it can't update itself.")
        if not self.available():
            raise RuntimeError("CouchCast is already up to date.")
        script = self.root / "windows" / "update.ps1"
        log.info("Updating CouchCast %s -> %s", self.current, self.latest())
        run_detached(script, "-Tag", f"v{self.latest()}", "-Dest", str(self.root), cwd=self.home)
        self.started = True
