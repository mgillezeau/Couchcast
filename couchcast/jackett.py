"""Manage Jackett's sites from the phone.

Jackett searches many torrent sites at once, but adding a site meant opening
its dashboard in a browser on the PC. This talks to that same dashboard's
API (on this PC only) so the phone can list the sites Jackett knows, add
the ones that need no account, and remove them.

Sites that need a login are listed but not added from here: typing a site's
password into CouchCast to pass along isn't something it should ask for.
"""

from __future__ import annotations

import asyncio
import re
import json
import logging
import os
from pathlib import Path

import httpx

log = logging.getLogger("couchcast.jackett")


class JackettError(RuntimeError):
    pass


def server_config() -> dict | None:
    """Jackett's own settings (port, API key), wherever it keeps them."""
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
            return cfg
    return None


class Jackett:
    def __init__(self, base_url: str | None = None, transport: httpx.AsyncBaseTransport | None = None):
        self._base = base_url
        self._transport = transport

    def base_url(self) -> str | None:
        if self._base:
            return self._base
        cfg = server_config()
        return f"http://127.0.0.1:{cfg.get('Port') or 9117}" if cfg else None

    @staticmethod
    def validate(site_id: str):
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", site_id):
            raise JackettError("Invalid site ID.")

    async def ready(self):
        async with httpx.AsyncClient(trust_env=False, timeout=3) as c:
            try:
                return (await c.get(self.base_url() + "/UI/Login")).status_code < 400
            except httpx.HTTPError:
                return False

    async def _client(self) -> httpx.AsyncClient:
        """A signed-in client. With no admin password set (the default),
        visiting the login page signs you in; with one set, we can't."""
        base = self.base_url()
        if not base:
            raise JackettError("Jackett isn't installed on this PC.")
        c = httpx.AsyncClient(base_url=base, timeout=20, follow_redirects=True, trust_env=False,
                              transport=self._transport)
        try:
            await c.get("/UI/Login")
            r = await c.get("/api/v2.0/indexers", params={"configured": "true"})
            if r.status_code == 200 and "json" in r.headers.get("content-type", ""):
                return c
        except httpx.HTTPError as e:
            await c.aclose()
            raise JackettError("Jackett isn't answering. Is it running on the PC?") from e
        await c.aclose()
        raise JackettError("Jackett has a password set, so its sites have to be managed on the PC "
                           f"(open {base} in a browser there).")

    @staticmethod
    def _site(i: dict) -> dict:
        return {"id": i.get("id"), "name": i.get("name") or i.get("id"),
                "description": (i.get("description") or "")[:160], "language": i.get("language") or "",
                "categories": sorted({str(cap["ID"])[0] for cap in i.get("caps", [])
                                      if len(str(cap.get("ID", ""))) == 4}),
                "type": i.get("type") or "public", "error": i.get("last_error") or None}

    async def sites(self) -> list[dict]:
        """The sites Jackett is searching now."""
        c = await self._client()
        try:
            r = await c.get("/api/v2.0/indexers", params={"configured": "true"})
            r.raise_for_status()
            return sorted((self._site(i) for i in r.json() if i.get("configured", True)),
                          key=lambda s: s["name"].lower())
        except (httpx.HTTPError, ValueError) as e:
            raise JackettError(f"Jackett didn't answer properly ({e.__class__.__name__}).") from e
        finally:
            await c.aclose()

    async def catalog(self, query: str = "", limit: int = 40, *, language="", category="") -> list[dict]:
        """Sites that could be added, best matches for `query` first. Ones
        needing an account come last and are marked."""
        c = await self._client()
        try:
            r = await c.get("/api/v2.0/indexers", params={"configured": "false"})
            r.raise_for_status()
            items = [self._site(i) for i in r.json() if not i.get("configured")]
        except (httpx.HTTPError, ValueError) as e:
            raise JackettError(f"Jackett didn't answer properly ({e.__class__.__name__}).") from e
        finally:
            await c.aclose()
        q = query.strip().lower()
        if q:
            items = [s for s in items if q in s["name"].lower() or q in s["description"].lower()]
        if language:
            items = [s for s in items if s["language"].lower().startswith(language.lower())]
        if category:
            items = [s for s in items if category in s["categories"]]
        items.sort(key=lambda s: (s["type"] != "public", not s["name"].lower().startswith(q) if q else False,
                                  s["name"].lower()))
        return items[:limit]

    async def add(self, site_id: str) -> None:
        """Add a site with its default settings (what "Add indexer" then
        "Okay" does in Jackett's dashboard)."""
        self.validate(site_id)
        c = await self._client()
        try:
            r = await c.get(f"/api/v2.0/indexers/{site_id}/config")
            if r.status_code == 404:
                raise JackettError("Jackett doesn't know that site.")
            r.raise_for_status()
            config = r.json()
            needs = [f.get("name") or f.get("id") for f in config
                     if (f.get("id") or "").lower() in ("username", "password", "cookie", "apikey", "passkey", "rsskey")]
            if needs:
                raise JackettError("That site needs an account. Add it in Jackett on the PC.")
            r = await c.post(f"/api/v2.0/indexers/{site_id}/config", json=config)
            if r.status_code >= 400:
                try:
                    why = r.json().get("error")
                except ValueError:
                    why = None
                raise JackettError(why or f"Jackett couldn't add it (HTTP {r.status_code}). "
                                   "The site may be down or blocking automated visitors.")
        except httpx.HTTPError as e:
            raise JackettError(f"Jackett didn't answer ({e.__class__.__name__}).") from e
        finally:
            await c.aclose()

    async def remove(self, site_id: str) -> None:
        self.validate(site_id)
        c = await self._client()
        try:
            r = await c.delete(f"/api/v2.0/indexers/{site_id}")
            if r.status_code >= 400 and r.status_code != 404:
                raise JackettError(f"Jackett couldn't remove it (HTTP {r.status_code}).")
        except httpx.HTTPError as e:
            raise JackettError(f"Jackett didn't answer ({e.__class__.__name__}).") from e
        finally:
            await c.aclose()

    async def test_all(self) -> list[dict]:
        sites = await self.sites()
        limit = asyncio.Semaphore(4)
        c = await self._client()

        async def test(site):
            self.validate(site["id"])
            async with limit:
                try:
                    r = await c.post(f"/api/v2.0/indexers/{site['id']}/test")
                    site["error"] = None if r.status_code == 204 else "Test failed"
                except httpx.HTTPError:
                    site["error"] = "No response"
                site["tested"] = True

        try:
            async with asyncio.TaskGroup() as group:
                for site in sites:
                    group.create_task(test(site))
        finally:
            await c.aclose()
        return sites
