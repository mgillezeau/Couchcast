"""Looks up artwork and descriptions: TVmaze for shows (no key needed),
TMDB for movies (optional key). Images are cached on disk and served by
CouchCast, so the phone and TV load them over the LAN."""

from __future__ import annotations

import asyncio
import difflib
import hashlib
import html
import logging
import re
import time
from pathlib import Path
from urllib.parse import quote, urlparse

import httpx

from .db import DB

log = logging.getLogger("couchcast.metadata")

IMAGE_HOSTS = {"static.tvmaze.com", "image.tmdb.org", "archive.org"}
RETRY_FAILED_AFTER = 24 * 3600
TMDB_IMG = "https://image.tmdb.org/t/p/"


def _text(s: str | None) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def _norm(s: str) -> str:
    s = re.sub(r"[^a-z0-9]+", " ", (s or "").lower().replace("&", "and"))
    return re.sub(r"^the ", "", s).strip()


def similar(a: str, b: str) -> bool:
    """Is a search result plausibly the thing we asked for? Avoids
    'Test Show' quietly becoming 'Best Shot'."""
    a, b = _norm(a), _norm(b)
    if a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.88:
        return True
    short, long_ = sorted((a, b), key=len)
    return len(short) >= 5 and long_.startswith(short + " ")  # "house" / "house md"


def _img(url: str | None) -> str | None:
    return f"/img?u={quote(url, safe='')}" if url else None


class Metadata:
    def __init__(self, db: DB, cache_dir: Path, enabled: bool = True, tmdb_key: str = ""):
        self.db = db
        self.enabled = enabled
        self.tmdb_key = tmdb_key
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.client = httpx.AsyncClient(timeout=20, follow_redirects=True,
                                        headers={"User-Agent": "CouchCast/1.0"})
        self._busy = False
        self._img_locks: dict[str, asyncio.Lock] = {}

    async def close(self) -> None:
        await self.client.aclose()

    # lookups -----------------------------------------------------------------
    async def fill_missing(self, wanted: dict[str, dict]) -> bool:
        """wanted: meta key -> {"title", "year"}. Fetches at most one missing
        entry per call (callers tick every second); returns True if it did."""
        if not self.enabled or self._busy:
            return False
        have = self.db.all_meta()
        now = time.time()
        for key, hint in wanted.items():
            row = have.get(key)
            if row and (row["ok"] or now - (row["fetched_at"] or 0) < RETRY_FAILED_AFTER):
                continue
            if key.startswith("movie:") and not self.tmdb_key:
                continue
            self._busy = True
            try:
                user_query = (row or {}).get("query")
                query = user_query or hint["title"]
                year = None if user_query else hint.get("year")
                data = await (self._show(query, year) if key.startswith("show:")
                              else self._movie(query, year))
                if data and not user_query and not similar(data["title"], query):
                    log.info("metadata %s: best result %r doesn't match, skipping", key, data["title"])
                    data = None
                self.db.save_meta(key, data)
                log.info("metadata %s -> %s", key, data and data.get("title"))
            except Exception as e:
                log.warning("metadata lookup for %s failed: %s", key, e)
                self.db.save_meta(key, None)
            finally:
                self._busy = False
            return True
        return False

    async def _show(self, title: str, year: int | None) -> dict | None:
        r = await self.client.get("https://api.tvmaze.com/search/shows", params={"q": title})
        r.raise_for_status()
        results = [x["show"] for x in r.json()]
        if not results:
            return None
        show = results[0]
        if year:  # "Doctor Who 2005" should not match the 1963 series
            for s in results:
                if (s.get("premiered") or "").startswith(str(year)):
                    show = s
                    break
        return await self._show_by_id(show["id"])

    async def refresh_show(self, key: str) -> dict | None:
        """Fetch a matched show's episode list again (new episodes get
        announced, air dates move). Returns the fresh data, or what we
        already had if TVmaze can't be reached."""
        row = self.db.all_meta().get(key) or {}
        data = row.get("data")
        if not self.enabled or not data or data.get("source") != "tvmaze":
            return data
        try:
            fresh = await self._show_by_id(data["id"])
        except (httpx.HTTPError, KeyError, ValueError) as e:
            log.info("couldn't refresh %s: %s", key, e)
            return data
        self.db.save_meta(key, fresh)
        return fresh

    async def _show_by_id(self, show_id: int) -> dict:
        r = await self.client.get(f"https://api.tvmaze.com/shows/{show_id}", params={"embed": "episodes"})
        r.raise_for_status()
        show = r.json()
        episodes = {}
        for e in show.get("_embedded", {}).get("episodes", []):
            if e.get("season") is None or e.get("number") is None:
                continue
            episodes[f"{e['season']}x{e['number']}"] = {
                "name": e.get("name"),
                "summary": _text(e.get("summary")),
                "airdate": e.get("airdate"),
                "airstamp": e.get("airstamp"),   # exact time it airs, with time zone
                "runtime": e.get("runtime"),
                "still": _img((e.get("image") or {}).get("medium")),
            }
        img = show.get("image") or {}
        return {
            "source": "tvmaze",
            "id": show["id"],
            "title": show.get("name"),
            "year": int(show["premiered"][:4]) if show.get("premiered") else None,
            "summary": _text(show.get("summary")),
            "genres": show.get("genres") or [],
            "rating": (show.get("rating") or {}).get("average"),
            "poster": _img(img.get("medium")),
            "backdrop": _img(img.get("original")),
            "episodes": episodes,
        }

    async def _movie(self, title: str, year: int | None) -> dict | None:
        params = {"query": title}
        headers = {}
        if len(self.tmdb_key) > 40:  # v4 "read access token"
            headers["Authorization"] = f"Bearer {self.tmdb_key}"
        else:
            params["api_key"] = self.tmdb_key
        if year:
            params["year"] = str(year)
        r = await self.client.get("https://api.themoviedb.org/3/search/movie", params=params, headers=headers)
        r.raise_for_status()
        results = r.json().get("results") or []
        if not results and year:
            params.pop("year")
            r = await self.client.get("https://api.themoviedb.org/3/search/movie", params=params, headers=headers)
            results = r.json().get("results") or []
        if not results:
            return None
        m = results[0]
        return {
            "source": "tmdb",
            "id": m["id"],
            "title": m.get("title"),
            "year": int(m["release_date"][:4]) if m.get("release_date") else None,
            "summary": m.get("overview") or "",
            "genres": [],
            "rating": m.get("vote_average"),
            "poster": _img(m.get("poster_path") and TMDB_IMG + "w342" + m["poster_path"]),
            "backdrop": _img(m.get("backdrop_path") and TMDB_IMG + "w1280" + m["backdrop_path"]),
        }

    # image cache ---------------------------------------------------------------
    async def image(self, url: str) -> tuple[Path, str] | None:
        host = urlparse(url).hostname or ""
        if urlparse(url).scheme != "https" or host not in IMAGE_HOSTS:
            return None
        name = hashlib.sha1(url.encode()).hexdigest()
        path = self.cache_dir / (name + ".img")
        if path.exists():
            return path, _sniff(path)
        lock = self._img_locks.setdefault(name, asyncio.Lock())
        async with lock:
            if not path.exists():
                r = await self.client.get(url)
                r.raise_for_status()
                tmp = path.with_suffix(".part")
                tmp.write_bytes(r.content)
                tmp.replace(path)
        self._img_locks.pop(name, None)
        return path, _sniff(path)


def _sniff(path: Path) -> str:
    head = path.read_bytes()[:12]
    if head.startswith(b"\x89PNG"):
        return "image/png"
    if head.startswith(b"GIF8"):
        return "image/gif"
    if head[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"
