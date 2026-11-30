"""CouchCast's own torrent engine: qBittorrent run with a private profile.

CouchCast used to borrow the qBittorrent you already had: it edited that
copy's settings and had to close it to do so. Now it keeps a profile of its
own (settings, torrent list and Web UI port) under CouchCast's data folder
and starts qBittorrent with `--profile`. Your own qBittorrent, if you use
one, is left alone and can run at the same time.

Nothing here is a separate program to install: it's the same qbittorrent.exe,
pointed at a different folder.
"""

from __future__ import annotations

import base64
import configparser
import hashlib
import logging
import os
import re
import secrets
import shutil
import subprocess
from pathlib import Path

from .config import IS_WINDOWS

log = logging.getLogger("couchcast.engine")
TAG = b"couchcast"


# --------------------------------------------------------------- where things are
def ini_path(profile: Path) -> Path:
    """qBittorrent's settings file inside a `--profile` folder."""
    return profile / "qBittorrent" / "config" / ("qBittorrent.ini" if IS_WINDOWS else "qBittorrent.conf")


def backup_dir(profile: Path) -> Path:
    """Where a `--profile` qBittorrent keeps its torrent list."""
    return profile / "qBittorrent" / "data" / "BT_backup"


def log_path(profile: Path) -> Path:
    return profile / "qBittorrent" / "data" / "logs" / "qbittorrent.log"


def default_ini() -> Path:
    """Settings file of the qBittorrent a person runs themselves."""
    if IS_WINDOWS:
        return Path(os.environ["APPDATA"]) / "qBittorrent" / "qBittorrent.ini"
    return Path.home() / ".config" / "qBittorrent" / "qBittorrent.conf"


def default_backup_dir() -> Path:
    if IS_WINDOWS:
        return Path(os.environ["LOCALAPPDATA"]) / "qBittorrent" / "BT_backup"
    return Path.home() / ".local" / "share" / "qBittorrent" / "BT_backup"


def default_log() -> Path:
    if IS_WINDOWS:
        return Path(os.environ["LOCALAPPDATA"]) / "qBittorrent" / "logs" / "qbittorrent.log"
    return Path.home() / ".local" / "share" / "qBittorrent" / "logs" / "qbittorrent.log"


# --------------------------------------------------------------- settings
def webui_password_hash(password: str) -> str:
    """A password in the form qBittorrent stores it (WebUI\\Password_PBKDF2):
    PBKDF2-HMAC-SHA512, 100000 rounds, 16-byte salt, as salt:key in base64."""
    salt = secrets.token_bytes(16)
    key = hashlib.pbkdf2_hmac("sha512", password.encode(), salt, 100_000, dklen=64)
    return '"@ByteArray(%s:%s)"' % (base64.b64encode(salt).decode(), base64.b64encode(key).decode())


def configure(path: Path, port: int, download_dir: Path | None = None) -> None:
    """Make a qBittorrent settings file serve its Web UI on this machine
    only, on `port`, with no login for local programs. Safe to run again;
    anything else already in the file is kept. qBittorrent must not be
    running with this file (it rewrites it when it closes)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    ini = configparser.RawConfigParser(strict=False)
    ini.optionxform = str  # keep qBittorrent's key casing
    if path.exists():
        ini.read(path, encoding="utf-8-sig")
    for section in ("Preferences", "LegalNotice", "BitTorrent", "WebUI", "GUI"):
        if not ini.has_section(section):
            ini.add_section(section)
    ini.set("LegalNotice", "Accepted", "true")
    webui = {"Enabled": "true", "Address": "127.0.0.1", "Port": str(port), "LocalHostAuth": "false"}
    # qBittorrent 4.6.1+ won't start its Web UI at all without credentials
    # ("WebUI: Credentials are not set" in its log), even though local clients
    # skip the login. Set a random password nobody needs to know; keep any
    # credentials already chosen.
    for section, prefix in (("WebUI", ""), ("Preferences", "WebUI\\")):
        if ini.has_option(section, prefix + "Username") and ini.has_option(section, prefix + "Password_PBKDF2"):
            webui["Username"] = ini.get(section, prefix + "Username")
            webui["Password_PBKDF2"] = ini.get(section, prefix + "Password_PBKDF2")
            break
    else:
        webui["Username"] = "couchcast"
        webui["Password_PBKDF2"] = webui_password_hash(secrets.token_urlsafe(24))
    # Newer qBittorrent (5.x) keeps Web UI settings in their own [WebUI]
    # section; older versions read them from [Preferences]. Write both.
    for k, v in webui.items():
        ini.set("Preferences", "WebUI\\" + k, v)
        ini.set("WebUI", k, v)
    for k in ("CloseToTray", "StartMinimized", "MinimizeToTray"):
        ini.set("Preferences", "General\\" + k, "true")
    ini.set("GUI", "StartUpWindowState", "Hidden")
    if download_dir is not None:
        ini.set("BitTorrent", "Session\\DefaultSavePath", str(download_dir).replace("\\", "/"))
    with open(path, "w", encoding="utf-8") as fh:
        ini.write(fh, space_around_delimiters=False)


def webui_ready(path: Path) -> bool:
    """Does this settings file have everything the Web UI needs to start?"""
    if not path.exists():
        return False
    ini = configparser.RawConfigParser(strict=False)
    ini.optionxform = str
    try:
        ini.read(path, encoding="utf-8-sig")
    except configparser.Error:
        return False
    for section, prefix in (("WebUI", ""), ("Preferences", "WebUI\\")):
        if (ini.has_option(section, prefix + "Enabled") and ini.get(section, prefix + "Enabled") == "true"
                and ini.has_option(section, prefix + "Password_PBKDF2")):
            return True
    return False


def why_webui_is_down(logfile: Path) -> str | None:
    """qBittorrent says in its own log why its Web UI didn't start. Returns
    that reason in plain words, or None if the log doesn't say."""
    try:
        tail = logfile.read_text(encoding="utf-8", errors="replace")[-6000:]
    except OSError:
        return None
    last_start = tail.rfind(" started. Process ID")
    if last_start >= 0:
        tail = tail[last_start:]
    for line in reversed(tail.splitlines()):
        m = re.search(r"WebUI: (.+)$", line) or re.search(r"Web ?UI.*?(Unable to bind.+|failed.+)$", line, re.I)
        if not m:
            continue
        reason = m.group(1).strip()
        if "Now listening" in reason:
            return None
        if "Credentials are not set" in reason:
            return "its Web UI has no login set up"
        if "bind" in reason.lower():
            return "another program is using its Web UI port"
        return reason
    return None


# --------------------------------------------------------------- moving in
def _tagged(fastresume: bytes) -> bool:
    """Is this saved torrent one of CouchCast's (tagged "couchcast")?"""
    i = fastresume.find(b"8:qBt-tagsl")
    if i < 0:
        return False
    i += len(b"8:qBt-tagsl")
    while i < len(fastresume) and fastresume[i:i + 1] != b"e":
        m = re.match(rb"(\d+):", fastresume[i:i + 12])
        if not m:
            return False
        start = i + m.end()
        n = int(m.group(1))
        if fastresume[start:start + n] == TAG:
            return True
        i = start + n
    return False


def adopt_downloads(profile: Path, source: Path | None = None) -> list[str]:
    """First run with a private profile: copy CouchCast's torrents over from
    the qBittorrent it used to share, so nothing has to download again. The
    files on disk stay where they are. Returns the hashes copied. Runs once."""
    marker = profile / ".adopted"
    if marker.exists():
        return []
    source = source or default_backup_dir()
    dest = backup_dir(profile)
    copied: list[str] = []
    if source.is_dir() and source.resolve() != dest.resolve():
        dest.mkdir(parents=True, exist_ok=True)
        for resume in sorted(source.glob("*.fastresume")):
            try:
                if not _tagged(resume.read_bytes()):
                    continue
                if not (dest / resume.name).exists():
                    shutil.copy2(resume, dest / resume.name)
                    torrent = resume.with_suffix(".torrent")
                    if torrent.exists():
                        shutil.copy2(torrent, dest / torrent.name)
                copied.append(resume.stem)
            except OSError as e:
                log.warning("couldn't carry over %s: %s", resume.name, e)
    profile.mkdir(parents=True, exist_ok=True)
    marker.write_text("\n".join(copied), encoding="utf-8")
    if copied:
        log.info("Carried %d download(s) over from your qBittorrent to CouchCast's own", len(copied))
    return copied


# --------------------------------------------------------------- stopping
def stop(profile: Path) -> None:
    """Close the qBittorrent that's using this profile, and only that one."""
    needle = str(profile)
    try:
        if IS_WINDOWS:
            script = ("Get-CimInstance Win32_Process -Filter \"Name = 'qbittorrent.exe'\" | "
                      "Where-Object { $_.CommandLine -and $_.CommandLine.Contains($env:CC_PROFILE) } | "
                      "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }")
            subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                           env={**os.environ, "CC_PROFILE": needle}, timeout=30,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            subprocess.run(["pkill", "-f", f"--profile={needle}"], timeout=10,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("couldn't stop qBittorrent: %s", e)
