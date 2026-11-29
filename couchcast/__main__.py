"""python -m couchcast [run | setup-qbittorrent]"""

from __future__ import annotations

import argparse
import asyncio
import base64
import configparser
import hashlib
import logging
import os
import secrets
import sys
from pathlib import Path

from .config import IS_WINDOWS, load_config

NOTICE = (
    "qBittorrent is a file sharing program. When you run a torrent, its data is made "
    "available to others by means of upload. Any content you share is your sole "
    "responsibility."
)


def qbittorrent_ini() -> Path:
    if IS_WINDOWS:
        return Path(os.environ["APPDATA"]) / "qBittorrent" / "qBittorrent.ini"
    return Path.home() / ".config" / "qBittorrent" / "qBittorrent.conf"  # Linux/macOS name


def webui_password_hash(password: str) -> str:
    """A password in the form qBittorrent stores it (WebUI\\Password_PBKDF2):
    PBKDF2-HMAC-SHA512, 100000 rounds, 16-byte salt, as salt:key in base64."""
    salt = secrets.token_bytes(16)
    key = hashlib.pbkdf2_hmac("sha512", password.encode(), salt, 100_000, dklen=64)
    return '"@ByteArray(%s:%s)"' % (base64.b64encode(salt).decode(), base64.b64encode(key).decode())


def setup_qbittorrent(port: int, assume_yes: bool) -> int:
    """Turn on qBittorrent's Web UI, bound to this machine only, no password
    for local clients. qBittorrent must be closed while this runs."""
    print(NOTICE)
    if not assume_yes and input("Accept and continue? [y/N] ").strip().lower() != "y":
        return 1
    path = qbittorrent_ini()
    path.parent.mkdir(parents=True, exist_ok=True)
    ini = configparser.RawConfigParser(strict=False)
    ini.optionxform = str  # keep qBittorrent's key casing
    if path.exists():
        ini.read(path, encoding="utf-8-sig")
    for section in ("Preferences", "LegalNotice", "BitTorrent"):
        if not ini.has_section(section):
            ini.add_section(section)
    ini.set("LegalNotice", "Accepted", "true")
    prefs = {
        "WebUI\\Enabled": "true",
        "WebUI\\Address": "127.0.0.1",
        "WebUI\\Port": str(port),
        "WebUI\\LocalHostAuth": "false",
        "General\\CloseToTray": "true",
        "General\\StartMinimized": "true",
        "General\\MinimizeToTray": "true",
    }
    # qBittorrent 4.6.1+ won't start its Web UI at all without credentials
    # ("WebUI: Credentials are not set" in its log), even though local clients
    # skip the login. Set a random password nobody needs to know; keep any
    # credentials the user already chose.
    webui = {k: prefs.pop(k) for k in list(prefs) if k.startswith("WebUI\\")}
    for section, prefix in (("WebUI", ""), ("Preferences", "WebUI\\")):
        if ini.has_option(section, prefix + "Username") and ini.has_option(section, prefix + "Password_PBKDF2"):
            webui["WebUI\\Username"] = ini.get(section, prefix + "Username")
            webui["WebUI\\Password_PBKDF2"] = ini.get(section, prefix + "Password_PBKDF2")
            break
    else:
        webui["WebUI\\Username"] = "couchcast"
        webui["WebUI\\Password_PBKDF2"] = webui_password_hash(secrets.token_urlsafe(24))
    for k, v in prefs.items():
        ini.set("Preferences", k, v)
    # Newer qBittorrent (5.x) keeps Web UI settings in their own [WebUI]
    # section; older versions read them from [Preferences]. Write both.
    if not ini.has_section("WebUI"):
        ini.add_section("WebUI")
    for k, v in webui.items():
        ini.set("Preferences", k, v)
        ini.set("WebUI", k.removeprefix("WebUI\\"), v)
    with open(path, "w", encoding="utf-8") as fh:
        ini.write(fh, space_around_delimiters=False)
    print(f"Updated {path}")
    print(f"qBittorrent Web UI: http://127.0.0.1:{port} (local only, no password)")
    return 0


async def serve(cfg, host: str, headless: bool) -> None:
    import uvicorn

    from .app import create_app

    app = create_app(cfg, headless_player=headless)
    # log_config=None: we set up logging ourselves. uvicorn's own setup
    # crashes when there's no console (pythonw on Windows).
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=cfg.port, log_level="warning",
                                           log_config=None))
    # Calling serve() directly (not run()) keeps asyncio's default loop, which on
    # Windows is the Proactor loop that mpv's named-pipe IPC needs.
    await server.serve()


def main() -> int:
    # Started without a console (pythonw), there's no stdout/stderr at all;
    # several libraries assume there is.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")
    ap = argparse.ArgumentParser(prog="couchcast")
    ap.add_argument("command", nargs="?", default="run", choices=["run", "setup-qbittorrent"])
    ap.add_argument("--config", help="path to config.toml")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--headless", action="store_true", help="run mpv without video/audio (testing)")
    ap.add_argument("--yes", action="store_true", help="don't prompt")
    ap.add_argument("--log-file", help="also write logs to this file")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    handlers = [logging.StreamHandler()]
    if args.log_file:
        Path(args.log_file).parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(args.log_file, encoding="utf-8"))
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, handlers=handlers,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    cfg = load_config(args.config)

    if args.command == "setup-qbittorrent":
        from urllib.parse import urlparse
        return setup_qbittorrent(urlparse(cfg.qbittorrent.url).port or 8080, args.yes)

    try:
        asyncio.run(serve(cfg, args.host, args.headless))
    except KeyboardInterrupt:
        pass
    except BaseException:
        logging.getLogger("couchcast").exception("CouchCast stopped because of an error")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
