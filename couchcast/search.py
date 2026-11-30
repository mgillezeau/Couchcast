"""Search: the sources you add yourself. Torznab feeds (Jackett, Prowlarr)
and websites' own search pages.

Results come back as *titles*. Picking a title gives its downloadable
versions, which ranking.py turns into a recommendation."""

from __future__ import annotations

import asyncio
import logging
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass

import httpx

from . import media
from .ranking import resolution_from_name

log = logging.getLogger("couchcast.search")
TORZNAB_NS = "{http://torznab.com/schemas/2015/feed}"


@dataclass
class Source:
    name: str
    url: str
    apikey: str = ""
    kind: str = "torznab"   # or "web": a site's search page, url contains {query}


def is_local(url: str) -> bool:
    from urllib.parse import urlparse
    return (urlparse(url).hostname or "") in ("127.0.0.1", "localhost", "::1")


class Search:
    def __init__(self, sources: list[Source]):
        self.sources = sources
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
        jobs = [self._web_search(src, query) if src.kind == "web" else self._torznab_search(src, query)
                for src in self.sources]
        results = await asyncio.gather(*jobs, return_exceptions=True)
        sections, errors = [], []
        for name, res in zip([s.name for s in self.sources], results):
            if isinstance(res, Exception):
                log.warning("search %s failed: %s", name, res)
                errors.append(f"{name}: {res}")
            elif res:
                sections.append({"source": name, "titles": res})
        return {"sections": sections, "errors": errors}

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
        t = self._titles.get(tid)
        return dict(t) if t else None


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
