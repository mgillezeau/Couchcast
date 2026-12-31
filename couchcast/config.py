"""Loads settings from config.toml (see config.example.toml)."""

from __future__ import annotations

import os
import shutil
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"


@dataclass
class QbitConfig:
    # managed: CouchCast runs qBittorrent with a profile of its own (see
    # engine.py) and leaves any qBittorrent you use yourself alone. Set it to
    # false to make CouchCast use your qBittorrent at `url` instead.
    managed: bool = True
    managed_port: int = 18765
    url: str = "http://127.0.0.1:8080"
    username: str = ""
    password: str = ""
    launch: bool = True
    path: str = ""


@dataclass
class PlayerConfig:
    mpv_path: str = ""
    fullscreen: bool = True
    extra_args: list[str] = field(default_factory=list)


@dataclass
class SearchConfig:
    jackett: str = "auto"  # auto, managed or external
    jackett_port: int = 19175
    archive: bool = False           # no longer used; kept so older config.toml files still load
    max_resolution: int = 1080      # "Recommended" won't go above this
    sources: list[dict] = field(default_factory=list)  # [{name, url, apikey}] Torznab feeds
    torznab_url: str = ""           # older single-source form, still accepted
    torznab_apikey: str = ""

    def all_sources(self) -> list[dict]:
        out = [s for s in self.sources if s.get("url")]
        if self.torznab_url:
            out.append({"name": "My source", "url": self.torznab_url, "apikey": self.torznab_apikey})
        return out


@dataclass
class MetadataConfig:
    enabled: bool = True          # look up shows on TVmaze (free, no key)
    tmdb_api_key: str = ""        # optional, for movie posters/descriptions


@dataclass
class UpdatesConfig:
    check: bool = True            # look for new releases of CouchCast
    auto: bool = True             # install them by itself while nothing is playing


@dataclass
class Config:
    port: int = 8765
    download_dir: Path = Path("~/Videos/CouchCast")
    data_dir: Path = Path("~/.couchcast")
    ready_bytes: int = 40_000_000
    qbittorrent: QbitConfig = field(default_factory=QbitConfig)
    player: PlayerConfig = field(default_factory=PlayerConfig)
    search: SearchConfig = field(default_factory=SearchConfig)
    metadata: MetadataConfig = field(default_factory=MetadataConfig)
    updates: UpdatesConfig = field(default_factory=UpdatesConfig)


def _find_exe(configured: str, names: list[str], windows_dirs: list[str]) -> str | None:
    if configured:
        return configured
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    if IS_WINDOWS:
        for d in windows_dirs:
            p = Path(os.path.expandvars(d))
            if p.exists():
                return str(p)
    return None


def find_mpv(cfg: Config) -> str | None:
    return _find_exe(
        cfg.player.mpv_path,
        ["mpv"],
        [
            r"%ProgramFiles%\MPV Player\mpv.exe",
            r"%ProgramFiles%\mpv\mpv.exe",
            r"%LOCALAPPDATA%\Programs\mpv\mpv.exe",
            r"%USERPROFILE%\scoop\apps\mpv\current\mpv.exe",
        ],
    )


def find_qbittorrent(cfg: Config) -> str | None:
    return _find_exe(
        cfg.qbittorrent.path,
        ["qbittorrent-nox", "qbittorrent"],
        [
            r"%ProgramFiles%\qBittorrent\qbittorrent.exe",
            r"%ProgramFiles(x86)%\qBittorrent\qbittorrent.exe",
        ],
    )


def load_config(path: str | os.PathLike | None = None) -> Config:
    path = Path(path or os.environ.get("COUCHCAST_CONFIG", "config.toml"))
    raw: dict = {}
    if path.exists():
        raw = tomllib.loads(path.read_text(encoding="utf-8-sig"))

    cfg = Config(
        port=int(raw.get("port", 8765)),
        download_dir=Path(raw.get("download_dir", "~/Videos/CouchCast")),
        data_dir=Path(raw.get("data_dir", "~/.couchcast")),
        ready_bytes=int(raw.get("ready_bytes", 40_000_000)),
        qbittorrent=QbitConfig(**raw.get("qbittorrent", {})),
        player=PlayerConfig(**raw.get("player", {})),
        search=SearchConfig(**raw.get("search", {})),
        metadata=MetadataConfig(**raw.get("metadata", {})),
        updates=UpdatesConfig(**raw.get("updates", {})),
    )
    cfg.download_dir = cfg.download_dir.expanduser().resolve()
    cfg.data_dir = cfg.data_dir.expanduser().resolve()
    cfg.download_dir.mkdir(parents=True, exist_ok=True)
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    return cfg
