"""Works out what a video file *is* from its path: an episode of a show
(and which one) or a movie."""

from __future__ import annotations

import re
from pathlib import PurePath

_TAGS = re.compile(
    r"\b(2160p|1080p|1080i|720p|576p|480p|4k|uhd|hdr|hdr10|hdr10plus|dv|dovi|web[- ]?dl|webrip|web|"
    r"bluray|blu-ray|brrip|bdrip|bdremux|dvdrip|dvd|hdtv|pdtv|remux|x264|x265|h ?264|h ?265|hevc|avc|"
    r"xvid|divx|aac\d?|ac3|eac3|dts(-hd)?|truehd|atmos|ddp?\s?\d\s?\d|\d+bit|proper|repack|internal|"
    r"extended|unrated|remastered|criterion|complete|multi|dual|subbed|dubbed|amzn|nf|dsnp|hmax|atvp|hulu)\b.*",
    re.I,
)
_SXXEYY = re.compile(r"\b[Ss](\d{1,2})[ ._-]?[Ee](\d{1,3})(?:[ ._-]?[Ee]\d{1,3})*\b")
_NXNN = re.compile(r"\b(\d{1,2})x(\d{2,3})\b")
_LONG = re.compile(r"\bseason[ ._-]?(\d{1,2})[ ._-]*(?:episode|ep)[ ._-]?(\d{1,3})\b", re.I)
_SEASON_DIR = re.compile(r"\b(?:season|series|s)[ ._-]?(\d{1,2})\b", re.I)
_EP_ONLY = re.compile(r"^(?:e|ep|episode)?[ ._-]?(\d{1,3})\b", re.I)
_ANIME = re.compile(r"\s-\s(\d{1,3})(?:v\d)?\b")
_YEAR = re.compile(r"\b(19[2-9]\d|20[0-4]\d)\b")


def _clean(s: str) -> str:
    s = re.sub(r"[\[\(]((?:19|20)\d{2})[\]\)]", r" \1 ", s)  # keep years in brackets
    s = re.sub(r"[\[\(\{][^\]\)\}]*[\]\)\}]", " ", s)  # drop [group], (720p) ...
    s = re.sub(r"[._]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def split_title(s: str) -> tuple[str, int | None]:
    """'Doctor Who 2005 1080p WEB' -> ('Doctor Who', 2005)"""
    s = _TAGS.sub("", _clean(s)).strip(" -")
    year = None
    m = None
    for m in _YEAR.finditer(s):
        pass  # last year wins: "2001 A Space Odyssey 1968"
    if m and m.start() > 0:
        year = int(m.group(1))
        s = s[: m.start()]
    s = re.sub(r"\s+", " ", s).strip(" -:")
    return s, year


def _show_from_dirs(dirs: list[str], torrent_name: str) -> str:
    for d in reversed(dirs + [torrent_name]):
        c = _clean(d)
        c = _SEASON_DIR.sub(" ", c)
        c = re.sub(r"\b(complete|series|collection|pack)\b", " ", c, flags=re.I)
        title, _ = split_title(c)
        if title and not re.fullmatch(r"(season|series|s|disc|cd)?\s*\d*", title, re.I):
            return c
    return ""


def parse(path: str, torrent_name: str = "", n_videos: int = 1) -> dict:
    p = PurePath(path)
    stem = p.stem
    dirs = list(p.parts[:-1])
    clean = _clean(stem)

    for rx in (_SXXEYY, _NXNN, _LONG):
        m = rx.search(clean)
        if m:
            season, episode = int(m.group(1)), int(m.group(2))
            prefix = clean[: m.start()]
            show = prefix if split_title(prefix)[0] else _show_from_dirs(dirs, torrent_name)
            ep_title = split_title(clean[m.end():])[0]
            return _episode(show, season, episode, ep_title, torrent_name)

    # Folder says the season, file says the episode: "Show/Season 2/03 - Title.mkv"
    season_dir = next((int(m.group(1)) for d in reversed(dirs + [torrent_name])
                       if (m := _SEASON_DIR.search(_clean(d)))), None)
    if season_dir is not None and n_videos > 1:
        m = _EP_ONLY.search(clean)
        if m:
            return _episode(_show_from_dirs(dirs, torrent_name), season_dir, int(m.group(1)),
                            split_title(clean[m.end():])[0], torrent_name)

    # Anime style: "[Group] Show Name - 05 [1080p].mkv"
    m = _ANIME.search(clean)
    if m and n_videos > 1:
        return _episode(clean[: m.start()], season_dir or 1, int(m.group(1)), "",
                        torrent_name)

    # Movie. The release folder / torrent name is usually the most complete
    # ("Movie.2008.1080p/movie.mp4"), unless the torrent holds several films.
    candidates = [stem] if n_videos > 1 else [dirs[0] if dirs else "", torrent_name, stem]
    for c in candidates:
        title, year = split_title(c)
        if title and len(title) > 1:
            return {"type": "movie", "title": title, "year": year}
    return {"type": "movie", "title": stem, "year": None}


def _episode(show: str, season: int, episode: int, ep_title: str, torrent_name: str) -> dict:
    show, year = split_title(show) if show else ("", None)
    if not show:
        show, year = split_title(_SEASON_DIR.sub(" ", _clean(torrent_name)))
    return {"type": "episode", "show": show or "Unknown show", "year": year,
            "season": season, "episode": episode, "episode_title": ep_title}


def key(title: str, year: int | None = None) -> str:
    """Stable id used to group files. Shows are keyed by title only, so
    'Doctor.Who.2005.S10E01' and 'Doctor.Who.S10E02' land in one show."""
    k = re.sub(r"[^a-z0-9]+", "-", title.lower().replace("&", "and")).strip("-")
    k = re.sub(r"^the-", "", k) or "untitled"
    return f"{k}-{year}" if year else k
