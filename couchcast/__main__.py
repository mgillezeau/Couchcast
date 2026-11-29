"""python -m couchcast [run | setup-qbittorrent]"""

from __future__ import annotations

import argparse
import asyncio
import configparser
import logging
import os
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
    for k, v in prefs.items():
        ini.set("Preferences", k, v)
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
