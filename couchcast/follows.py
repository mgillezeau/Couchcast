"""Following a show: its new episodes download by themselves.

Follow a show that's in your library and CouchCast keeps an eye on its
episode list (TVmaze). When an episode after the last one you have has
aired, it searches your sources for it, picks the version it would have
recommended had you searched yourself, and downloads it. You get the usual
"Ready to watch" on your phone.

Deliberately modest:
  * only episodes that aired in the last two weeks are fetched, so following
    a show you're three seasons behind on doesn't download three seasons;
  * at most two episodes per show per check;
  * an episode nobody is sharing yet is tried again every few hours.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from . import media
from .metadata import similar
from .qbit import QbitError
from .ranking import rank

log = logging.getLogger("couchcast.follows")

CHECK_EVERY = 3 * 3600        # how often a followed show is looked at
RECENT = 14 * 86400           # episodes older than this aren't fetched
PER_RUN = 2
SETTLE = 3600                 # give an episode an hour after it airs before looking


def air_time(ep: dict) -> float | None:
    """When an episode airs, as a Unix time. None if not announced."""
    stamp = ep.get("airstamp")
    try:
        if stamp:
            return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
        if ep.get("airdate"):
            # Date only: assume the end of that day, anywhere in the world.
            return datetime.fromisoformat(ep["airdate"]).replace(tzinfo=timezone.utc).timestamp() + 36 * 3600
    except ValueError:
        pass
    return None


def code(season: int, episode: int) -> str:
    return f"S{season:02d}E{episode:02d}"


def _slot(key: str) -> tuple[int, int]:
    s, _, e = key.partition("x")
    return int(s), int(e)


def matches(release_name: str, title: str, show_id: str, season: int, episode: int) -> bool:
    """Is this release exactly that episode of that show (not a season pack,
    not another show with a similar name)?"""
    p = media.parse(release_name + ".mkv", release_name)
    if p["type"] != "episode" or (p["season"], p["episode"]) != (season, episode):
        return False
    return media.key(p["show"]) == show_id or similar(p["show"], title)


class Follows:
    def __init__(self, cc):
        self.cc = cc
        self._busy = False

    # stored as one setting: {show_id: {title, meta_key, since, checked, last: [s, e], tried: {"4x3": {...}}}}
    def all(self) -> dict[str, dict]:
        return self.cc.db.get_setting("follows", {})

    def _save(self, rows: dict) -> None:
        self.cc.db.set_setting("follows", rows)

    def is_followed(self, show_id: str) -> bool:
        return show_id in self.all()

    def follow(self, show: dict) -> None:
        rows = self.all()
        last = max(((e["season"], e["episode"]) for e in show["episodes"]), default=(0, 0))
        rows[show["id"]] = {"title": show["title"], "meta_key": show["meta_key"], "since": time.time(),
                            "checked": 0, "last": list(last), "tried": {}}
        self._save(rows)

    def unfollow(self, show_id: str) -> None:
        rows = self.all()
        if rows.pop(show_id, None) is not None:
            self._save(rows)

    # what's missing -----------------------------------------------------------
    def _owned(self, show_id: str, catalog: dict) -> set[tuple[int, int]]:
        s = next((s for s in catalog["shows"] if s["id"] == show_id), None)
        return {(e["season"], e["episode"]) for e in s["episodes"]} if s else set()

    def wanted(self, row: dict, episodes: dict, owned: set, now: float) -> list[tuple[int, int]]:
        """Episodes to go and get now, oldest first."""
        last = max([tuple(row.get("last") or (0, 0)), *owned])
        out = []
        for key, ep in episodes.items():
            slot = _slot(key)
            aired = air_time(ep)
            if slot <= last or slot in owned or slot[0] == 0 or aired is None:
                continue      # season 0 is specials
            if not (aired + SETTLE <= now <= aired + RECENT):
                continue
            tried = (row.get("tried") or {}).get(key) or {}
            if tried.get("hash") or now - tried.get("at", 0) < CHECK_EVERY:
                continue      # already downloading, or looked for it recently
            out.append(slot)
        return sorted(out)

    def upcoming(self, row: dict, episodes: dict, owned: set, now: float) -> dict | None:
        """The next episode that hasn't aired yet, for "Next: S04E03 · Dec 4"."""
        last = max([tuple(row.get("last") or (0, 0)), *owned])
        future = [(air_time(ep), _slot(k), ep) for k, ep in episodes.items()
                  if air_time(ep) and air_time(ep) > now and _slot(k) > last and _slot(k)[0] > 0]
        if not future:
            return None
        _, slot, ep = min(future, key=lambda x: x[0])
        return {"code": code(*slot), "airdate": ep.get("airdate"), "title": ep.get("name")}

    # doing it -----------------------------------------------------------------
    async def tick(self, force: bool = False) -> None:
        """Called every second by the main loop; does real work only when a
        followed show is due for a look."""
        if self._busy:
            return
        now = time.time()
        due = [sid for sid, row in self.all().items() if force or now - row.get("checked", 0) >= CHECK_EVERY]
        if not due:
            return
        self._busy = True
        try:
            for sid in due:
                await self._check(sid)
        except Exception:
            log.exception("checking followed shows failed")
        finally:
            self._busy = False

    async def _check(self, sid: str) -> None:
        cc = self.cc
        rows = self.all()
        row = rows.get(sid)
        if not row:
            return
        now = time.time()
        row["checked"] = now
        data = await cc.metadata.refresh_show(row["meta_key"]) or {}
        episodes = data.get("episodes") or {}
        owned = self._owned(sid, cc.catalog.build())
        if owned:
            row["last"] = list(max([tuple(row.get("last") or (0, 0)), *owned]))
        tried = row.setdefault("tried", {})
        # A download that was removed (or never appeared) may be tried again.
        have = set(cc.library.torrents) | {i["hash"] for i in cc.db.items()}
        for key, t in list(tried.items()):
            if t.get("hash") and t["hash"] not in have and _slot(key) not in owned:
                tried[key] = {"at": t.get("at", 0), "note": "removed"}
        row["status"] = None
        if not cc.search.sources:
            row["status"] = "Add a search source so new episodes can be found"
        elif cc.library.error:
            row["status"] = None      # the health banner already says downloads are down
        else:
            for season, episode in self.wanted(row, episodes, owned, now)[:PER_RUN]:
                key = f"{season}x{episode}"
                try:
                    h = await self._get(sid, row["title"], season, episode)
                except (QbitError, RuntimeError, OSError) as e:
                    log.warning("%s %s: %s", row["title"], code(season, episode), e)
                    h = None
                tried[key] = {"at": now, "hash": h} if h else {"at": now, "note": "not found yet"}
                if h:
                    cc.toast(f"New episode: {row['title']} {code(season, episode)} is downloading")
                    log.info("following %s: got %s (%s)", row["title"], code(season, episode), h[:8])
                else:
                    row["status"] = f"Looking for {code(season, episode)}: nobody is sharing it yet"
        rows = self.all()            # follow/unfollow may have happened meanwhile
        if sid in rows:
            rows[sid] = row
            self._save(rows)
        cc.kick()

    async def _get(self, sid: str, title: str, season: int, episode: int) -> str | None:
        """Search for one episode and start downloading the recommended
        version. Returns the download's id, or None if nothing suitable."""
        cc = self.cc
        found = await cc.search.search(f"{title} {code(season, episode)}")
        candidates, seen = [], set()
        for section in found["sections"]:
            for t in section["titles"]:
                full = await cc.search.title(t["id"]) or {}
                for r in full.get("releases") or []:
                    if r["link"] not in seen and matches(r["name"], title, sid, season, episode):
                        seen.add(r["link"])
                        candidates.append(dict(r))
        if not candidates:
            return None
        ranked = rank(candidates, cc.connection_speed(), cc.cfg.ready_bytes, cc.cfg.search.max_resolution)
        pick = next((r for r in ranked["releases"] if r.get("tag") == "recommended"), None)
        if not pick:
            return None
        return await cc.add(pick["link"], True, pick.get("files") or None, None)

    # for the phone --------------------------------------------------------------
    def snapshot(self, catalog: dict) -> list[dict]:
        metas = self.cc.db.all_meta()
        now = time.time()
        out = []
        for sid, row in self.all().items():
            show = next((s for s in catalog["shows"] if s["id"] == sid), None)
            data = (metas.get(row["meta_key"]) or {}).get("data") or {}
            owned = self._owned(sid, catalog)
            getting = [code(*_slot(k)) for k, t in (row.get("tried") or {}).items()
                       if t.get("hash") and _slot(k) not in owned]
            out.append({
                "id": sid, "title": (show or {}).get("title") or row["title"],
                "poster": (show or {}).get("poster") or data.get("poster"),
                "in_library": show is not None, "matched": bool(data),
                "next": self.upcoming(row, data.get("episodes") or {}, owned, now),
                "getting": getting, "status": row.get("status"),
            })
        return sorted(out, key=lambda f: f["title"].lower())
