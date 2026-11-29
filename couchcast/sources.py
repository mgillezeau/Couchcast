"""Search sources beyond the built-in Internet Archive: Torznab feeds from
config.toml, ones added in the phone app, and Jackett, found and connected
automatically when it's installed on this PC."""

from __future__ import annotations

import json
import logging
import os
import xml.etree.ElementTree as ET
from pathlib import Path

import httpx

from .db import DB
from .search import Source, is_local

log = logging.getLogger("couchcast.sources")
JACKETT_FEED = "http://127.0.0.1:{port}/api/v2.0/indexers/all/results/torznab/api"


class SourceError(RuntimeError):
    pass


def torznab_error(content: bytes) -> str | None:
    """Torznab reports problems as <error code=".." description=".."/>."""
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return "didn't answer like a Torznab feed"
    if root.tag == "error":
        return root.get("description") or f"error {root.get('code')}"
    return None


async def test_source(url: str, apikey: str) -> dict:
    """Ask a feed what it can do. Returns {"ok", "sites"?}; raises SourceError."""
    params = {"t": "caps"}
    if apikey:
        params["apikey"] = apikey
    async with httpx.AsyncClient(timeout=15, follow_redirects=True, trust_env=not is_local(url)) as c:
        try:
            r = await c.get(url, params=params)
        except httpx.HTTPError as e:
            raise SourceError(f"couldn't reach it ({e.__class__.__name__})") from e
        err = torznab_error(r.content)
        if err or r.status_code >= 400:
            raise SourceError(err or f"HTTP {r.status_code}")
        out = {"ok": True}
        # Jackett's "all" feed can list the sites behind it.
        try:
            r = await c.get(url, params={**params, "t": "indexers", "configured": "true"})
            if r.status_code < 400 and not torznab_error(r.content):
                out["sites"] = len(ET.fromstring(r.content).findall(".//indexer"))
        except (httpx.HTTPError, ET.ParseError):
            pass
        return out


def find_jackett() -> dict | None:
    """Jackett keeps its API key in ServerConfig.json; on Windows under
    ProgramData (service install) or the user's AppData."""
    candidates = []
    for var in ("ProgramData", "LOCALAPPDATA", "APPDATA"):
        if os.environ.get(var):
            candidates.append(Path(os.environ[var]) / "Jackett" / "ServerConfig.json")
    candidates.append(Path.home() / ".config" / "Jackett" / "ServerConfig.json")
    for p in candidates:
        try:
            cfg = json.loads(p.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if cfg.get("APIKey"):
            return {"name": "Jackett", "url": JACKETT_FEED.format(port=cfg.get("Port") or 9117),
                    "apikey": cfg["APIKey"], "auto": True}
    return None


class SourceManager:
    def __init__(self, db: DB, from_config: list[dict]):
        self.db = db
        self.from_config = [{**s, "from": "config"} for s in from_config]
        self.status: dict[str, dict] = {}  # url -> last test result

    def saved(self) -> list[dict]:
        return self.db.get_setting("sources", [])

    def all(self) -> list[dict]:
        seen, out = set(), []
        for s in self.from_config + [{**s, "from": "app"} for s in self.saved()]:
            if s["url"] not in seen:
                seen.add(s["url"])
                out.append(s)
        return out

    def as_sources(self) -> list[Source]:
        return [Source(s.get("name") or "Source", s["url"], s.get("apikey", ""), s.get("kind") or "torznab")
                for s in self.all()]

    async def add(self, name: str, url: str, apikey: str, auto: bool = False, kind: str = "torznab") -> dict:
        url = url.strip()
        if not url.startswith(("http://", "https://")):
            raise SourceError("the address should start with http:// or https://")
        result = await self.test(url, apikey.strip(), kind)
        saved = [s for s in self.saved() if s["url"] != url]
        saved.append({"name": name.strip() or "Source", "url": url, "apikey": apikey.strip(), "auto": auto,
                      "kind": kind})
        self.db.set_setting("sources", saved)
        self.status[url] = result
        return result

    @staticmethod
    async def test(url: str, apikey: str, kind: str) -> dict:
        if kind == "web":
            from . import websource
            try:
                return await websource.test(url)
            except websource.WebSourceError as e:
                raise SourceError(str(e)) from None
        return await test_source(url, apikey)

    def remove(self, url: str) -> None:
        self.db.set_setting("sources", [s for s in self.saved() if s["url"] != url])
        if any(s["url"] == url for s in [find_jackett() or {}]):
            self.db.set_setting("jackett_dismissed", True)  # don't re-add it automatically

    async def connect_jackett(self) -> dict | None:
        """Connect Jackett if it's installed and not connected yet."""
        j = find_jackett()
        if not j or self.db.get_setting("jackett_dismissed") or any(s["url"] == j["url"] for s in self.all()):
            return None
        try:
            result = await self.add(j["name"], j["url"], j["apikey"], auto=True)
            log.info("connected Jackett at %s", j["url"])
            return result
        except SourceError as e:
            log.info("Jackett found but not usable yet: %s", e)
            return None

    async def overview(self) -> dict:
        """Everything the phone's Sources screen shows, freshly tested."""
        j = find_jackett()
        sources = []
        for s in self.all():
            try:
                st = await self.test(s["url"], s.get("apikey", ""), s.get("kind") or "torznab")
            except SourceError as e:
                st = {"ok": False, "error": str(e)}
            self.status[s["url"]] = st
            sources.append({"name": s.get("name"), "url": s["url"], "from": s.get("from"),
                            "kind": s.get("kind") or "torznab",
                            "jackett": bool(j and s["url"] == j["url"]), **st})
        return {
            "sources": sources,
            "jackett": {"installed": bool(j), "connected": bool(j and any(s["url"] == j["url"] for s in sources)),
                        "dismissed": bool(self.db.get_setting("jackett_dismissed"))},
        }

    def reconnect_jackett_allowed(self) -> None:
        self.db.delete_setting("jackett_dismissed")
