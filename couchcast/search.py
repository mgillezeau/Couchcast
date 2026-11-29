"""Search: the Internet Archive (built in, public-domain and freely licensed
films and TV) plus any Torznab sources you add yourself (Prowlarr/Jackett).

Results come back as *titles*. Picking a title gives its downloadable
versions, which ranking.py turns into a recommendation."""

from __future__ import annotations

import asyncio
import html
import logging
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import PurePath
from urllib.parse import quote

import httpx

from . import media
from .library import VIDEO_EXT
from .ranking import resolution_from_height, resolution_from_name

log = logging.getLogger("couchcast.search")
TORZNAB_NS = "{http://torznab.com/schemas/2015/feed}"
IA = "https://archive.org"


@dataclass
class Source:
    name: str
    url: str
    apikey: str = ""
    kind: str = "torznab"   # or "web": a site's search page, url contains {query}


def _text(s) -> str:
    if isinstance(s, list):
        s = " ".join(map(str, s))
    return html.unescape(re.sub(r"<[^>]+>", " ", s or "")).strip()


def is_local(url: str) -> bool:
    from urllib.parse import urlparse
    return (urlparse(url).hostname or "") in ("127.0.0.1", "localhost", "::1")


def _art(url: str | None) -> str | None:
    return f"/img?u={quote(url, safe='')}" if url else None


class Search:
    def __init__(self, sources: list[Source], archive: bool = True):
        self.sources = sources
        self.archive = archive
        self.client = httpx.AsyncClient(timeout=25, follow_redirects=True,
                                        headers={"User-Agent": "CouchCast/1.0"})
        # Feeds on this PC (Jackett, Prowlarr) must never go through a proxy.
        self.local_client = httpx.AsyncClient(timeout=25, follow_redirects=True, trust_env=False)
        self._titles: dict[str, dict] = {}  # id -> title with releases (for source results)

    async def close(self) -> None:
        await self.client.aclose()
        await self.local_client.aclose()

    # -------------------------------------------------------------- search
    async def search(self, query: str) -> dict:
        jobs = []
        if self.archive:
            jobs.append(self._archive_search(query))
        for src in self.sources:
            jobs.append(self._web_search(src, query) if src.kind == "web" else self._torznab_search(src, query))
        results = await asyncio.gather(*jobs, return_exceptions=True)
        sections, errors = [], []
        names = (["Internet Archive"] if self.archive else []) + [s.name for s in self.sources]
        for name, res in zip(names, results):
            if isinstance(res, Exception):
                log.warning("search %s failed: %s", name, res)
                errors.append(f"{name}: {res}")
            elif res:
                sections.append({"source": name, "titles": res})
        return {"sections": sections, "errors": errors}

    async def _archive_search(self, query: str) -> list[dict]:
        words = re.findall(r"[\w']+", query.lower())
        if not words:
            return []
        base = "mediatype:(movies) AND NOT access-restricted-item:(true) AND NOT collection:(stream_only)"
        fields = {"fl[]": ["identifier", "title", "year", "downloads"], "sort[]": "downloads desc",
                  "rows": "60", "output": "json"}
        # Every word in the title first; only if that finds nothing, any field.
        docs = []
        for q in (f"title:({' AND '.join(words)}) AND {base}", f"({' AND '.join(words)}) AND {base}"):
            r = await self.client.get(f"{IA}/advancedsearch.php", params={"q": q, **fields})
            r.raise_for_status()
            docs = r.json()["response"]["docs"]
            if docs:
                break
        want = " ".join(words)

        def closeness(d):
            t = " ".join(re.findall(r"[\w']+", _text(d.get("title")).lower()))
            return 0 if t == want else 1 if t.startswith(want) else 2 if want in t else 3
        docs.sort(key=lambda d: (closeness(d), -int(d.get("downloads") or 0)))
        groups: dict[str, dict] = {}
        for d in docs:
            title = _text(d.get("title")) or d["identifier"]
            if re.search(r"\btrailer\b", title, re.I) and "trailer" not in words:
                continue
            y = str(d.get("year") or "")[:4]
            year = int(y) if y.isdigit() else None
            # Several people upload the same film: one card, versions combined.
            g = groups.setdefault(media.key(title, year), {
                "ids": [], "title": title, "year": year, "downloads": 0,
                "art": _art(f"{IA}/services/img/{d['identifier']}"), "kind": "movie"})
            g["ids"].append(d["identifier"])
            g["downloads"] += int(d.get("downloads") or 0)
        out = []
        for g in list(groups.values())[:24]:
            n = len(g["ids"])
            out.append({"id": "ia:" + ",".join(g["ids"][:4]), "title": g["title"], "year": g["year"],
                        "art": g["art"], "kind": "movie",
                        "subtitle": f"{_count(g['downloads'])} downloads" + (f" · {n} uploads" if n > 1 else "")})
        return out

    async def _torznab_search(self, src: Source, query: str) -> list[dict]:
        params = {"t": "search", "q": query, "limit": "100"}
        if src.apikey:
            params["apikey"] = src.apikey
        client = self.local_client if is_local(src.url) else self.client
        try:
            r = await client.get(src.url, params=params)
        except httpx.ConnectError:
            raise RuntimeError("not running (couldn't connect)") from None
        try:
            root = ET.fromstring(r.content)
        except ET.ParseError:
            r.raise_for_status()
            raise RuntimeError("didn't answer like a Torznab feed") from None
        if root.tag == "error":
            raise RuntimeError(root.get("description") or f"error {root.get('code')}")
        r.raise_for_status()
        raws = []
        for item in root.iter("item"):
            attrs = {a.get("name"): a.get("value") for a in item.iter(f"{TORZNAB_NS}attr")}
            enc = item.find("enclosure")
            link = attrs.get("magneturl") or (enc.get("url") if enc is not None else None) or item.findtext("link")
            name = item.findtext("title") or ""
            if not link or not name:
                continue
            raws.append({"name": name, "link": link,
                         "size": int(attrs.get("size") or (enc.get("length") if enc is not None else 0)
                                     or item.findtext("size") or 0),
                         "seeders": int(attrs.get("seeders") or 0), "peers": int(attrs.get("peers") or 0)})
        return self._group(src, raws)

    async def _web_search(self, src: Source, query: str) -> list[dict]:
        """A site's own search page: collect the magnet links on it, or on the
        result pages it links to. Names, sizes and seeders are read from the
        page where it shows them."""
        from . import websource
        client = self.local_client if is_local(src.url) else self.client
        raws = await websource.search(client, src.url, query)
        return self._group(src, raws)

    def _group(self, src: Source, raws: list[dict]) -> list[dict]:
        """Releases -> titles (a movie, a season pack, an episode)."""
        groups: dict[str, dict] = {}
        for raw in raws:
            name = raw["name"]
            kind, title, year, is_pack = classify(name)
            gkey = media.key(title, year if kind == "movie" else None)
            g = groups.setdefault(gkey, {
                "id": f"src:{media.key(src.name)}:{gkey}", "title": title, "year": year, "art": None,
                "kind": kind, "releases": [], "source": src.name})
            if any(r["link"] == raw["link"] for r in g["releases"]):
                continue
            g["releases"].append({
                **raw, "resolution": resolution_from_name(name),
                "kind": kind, "videos": 10 if is_pack else 1, "source": src.name,
            })
        seeds = lambda g: max((r["seeders"] or 0) for r in g["releases"])  # noqa: E731
        out = sorted(groups.values(), key=lambda g: -seeds(g))
        for g in out:
            n = len(g["releases"])
            g["subtitle"] = f"{n} version{'s' if n != 1 else ''}" + (f" · up to {seeds(g)} seeds" if seeds(g) else "")
            self._titles[g["id"]] = {**g, "fetched": time.time()}
        if len(self._titles) > 500:
            for k in sorted(self._titles, key=lambda k: self._titles[k]["fetched"])[:200]:
                del self._titles[k]
        return [{k: v for k, v in g.items() if k != "releases"} for g in out[:24]]

    # -------------------------------------------------------------- one title
    async def title(self, tid: str) -> dict | None:
        if tid.startswith("ia:"):
            items = await asyncio.gather(*(self._archive_item(i) for i in tid[3:].split(",")[:4]),
                                         return_exceptions=True)
            items = [i for i in items if isinstance(i, dict)]
            if not items:
                return None
            first = items[0]
            first["releases"] = [r for i in items for r in i["releases"]]
            return first
        t = self._titles.get(tid)
        return dict(t) if t else None

    async def _archive_item(self, ident: str) -> dict | None:
        r = await self.client.get(f"{IA}/metadata/{ident}")
        r.raise_for_status()
        d = r.json()
        if not d.get("files"):
            return None
        m = d.get("metadata", {})
        torrent = next((f["name"] for f in d["files"] if f["name"].endswith("_archive.torrent")), None)
        if not torrent:
            return None
        videos = []
        for f in d["files"]:
            ext = PurePath(f["name"]).suffix.lower()
            if ext not in VIDEO_EXT and ext != ".ogv":
                continue
            try:
                length = float(f.get("length") or 0)
                if ":" in str(f.get("length", "")):  # "01:35:31"
                    length = sum(float(x) * 60 ** i for i, x in enumerate(reversed(f["length"].split(":"))))
            except ValueError:
                length = 0
            videos.append({"name": f["name"], "format": f.get("format") or ext[1:].upper(),
                           "size": int(f.get("size") or 0), "length": length,
                           "height": int(float(f.get("height") or 0)) or None})
        # One release per feature-length file, so seven different cuts of a
        # film are seven choices. Files named like episodes (S01E02) are
        # offered together as "all episodes" instead.
        by_fmt: dict[str, list[dict]] = {}
        for v in videos:
            by_fmt.setdefault(v["format"], []).append(v)
        link = f"{IA}/download/{ident}/{torrent}"

        def release(files, fmt, label):
            height = max((f["height"] or 0) for f in files) or None
            res = resolution_from_height(height) or resolution_from_name(files[0]["name"])
            if "512kb" in fmt.lower():
                res = res or 240
            return {"name": label, "format": fmt, "link": link, "files": [f["name"] for f in files],
                    "direct": {"base_url": f"{IA}/download/{quote(ident)}/",
                               "files": [{"name": f["name"], "size": f["size"]} for f in files]},
                    "size": sum(f["size"] for f in files), "seeders": None, "webseed": True,
                    "resolution": res, "duration": sum(f["length"] for f in files) or None,
                    "kind": "movie" if len(files) == 1 else "episode", "videos": len(files),
                    "collection": len(files) > 1, "source": "Internet Archive"}

        releases = []
        for fmt, vs in by_fmt.items():
            eps = [v for v in vs if media.parse(v["name"], ident, len(vs))["type"] == "episode"]
            if len(eps) >= 3:
                releases.append(release(eps, fmt, f"All {len(eps)} episodes · {fmt}"))
                continue
            for v in vs:
                if v["length"] and v["length"] < 60:  # menus, intros, bumpers
                    continue
                label = PurePath(v["name"]).stem.replace("_", " ")
                releases.append(release([v], fmt, f"{fmt} · {label}"))
        if not releases:
            return None
        year = str(m.get("year") or m.get("date") or "")[:4]
        return {
            "id": f"ia:{ident}",
            "title": _text(m.get("title")) or ident,
            "year": int(year) if year.isdigit() else None,
            "summary": _text(m.get("description"))[:1500],
            "art": _art(f"{IA}/services/img/{ident}"),
            "kind": "movie",
            "source": "Internet Archive",
            "page": f"{IA}/details/{ident}",
            "license": m.get("licenseurl"),
            "releases": releases,
        }


_PACK = re.compile(r"\b(?:[Ss](\d{1,2})(?![ ._-]?[Ee]\d)|Season[ ._-]?(\d{1,2}))\b", re.I)


def classify(name: str) -> tuple[str, str, int | None, bool]:
    """Release name -> (kind, display title, year, is_season_pack)."""
    p = media.parse(name + ".mkv", name)
    if p["type"] == "episode":
        return "episode", f"{p['show']} · S{p['season']:02d}E{p['episode']:02d}", p.get("year"), False
    m = _PACK.search(name.replace(".", " "))
    if m:
        show, year = media.split_title(name.replace(".", " ")[: m.start()])
        if show:
            return "episode", f"{show} · Season {int(m.group(1) or m.group(2))}", year, True
    return "movie", p["title"], p.get("year"), False


def _count(n) -> str:
    n = int(n or 0)
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}k" if n >= 1e3 else str(n)
