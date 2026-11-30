"""python -m couchcast [run | setup-qbittorrent]"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

from . import engine
from .config import load_config

NOTICE = (
    "qBittorrent is a file sharing program. When you run a torrent, its data is made "
    "available to others by means of upload. Any content you share is your sole "
    "responsibility."
)


def setup_qbittorrent(cfg, assume_yes: bool) -> int:
    """Turn on qBittorrent's Web UI, bound to this machine only, no password
    for local clients.

    Normally CouchCast keeps a qBittorrent profile of its own and sets it up
    by itself whenever it starts, so this isn't needed. It's for people who
    set `managed = false` to use their own qBittorrent, which must be closed
    while this runs."""
    from urllib.parse import urlparse

    print(NOTICE)
    if not assume_yes and input("Accept and continue? [y/N] ").strip().lower() != "y":
        return 1
    q = cfg.qbittorrent
    if q.managed:
        path, port = engine.ini_path(cfg.data_dir / "engine"), q.managed_port
        engine.stop(cfg.data_dir / "engine")
        engine.configure(path, port, cfg.download_dir)
    else:
        path, port = engine.default_ini(), urlparse(q.url).port or 8080
        engine.configure(path, port)
    print(f"Updated {path}")
    print(f"qBittorrent Web UI: http://127.0.0.1:{port} (local only, no password)")
    return 0


async def serve(cfg, host: str, headless: bool, log_file: str | None = None) -> None:
    import uvicorn

    from .app import create_app

    # On Windows, asyncio logs a full traceback every time a phone or the TV
    # drops its connection mid-request ("WinError 10054"). That's normal life
    # on Wi-Fi, not an error; keep it out of the log.
    loop = asyncio.get_running_loop()
    default_handler = loop.get_exception_handler()

    def quiet_disconnects(loop, context):
        if isinstance(context.get("exception"), (ConnectionResetError, ConnectionAbortedError)):
            return
        (default_handler or loop.default_exception_handler)(*((loop, context) if default_handler else (context,)))

    loop.set_exception_handler(quiet_disconnects)
    app = create_app(cfg, headless_player=headless, log_file=log_file)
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
    try:
        cfg = load_config(args.config)
    except Exception as e:
        # Say it where start.ps1's "couldn't start" message will show it.
        logging.getLogger("couchcast").error(
            "CouchCast can't start: there's a mistake in %s (%s). Fix that line, or delete the "
            "file and run the install line again to get a fresh one.", args.config or "config.toml", e)
        return 1

    if args.command == "setup-qbittorrent":
        return setup_qbittorrent(cfg, args.yes)

    try:
        asyncio.run(serve(cfg, args.host, args.headless, args.log_file))
    except KeyboardInterrupt:
        pass
    except BaseException:
        logging.getLogger("couchcast").exception("CouchCast stopped because of an error")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
