"""Turns torrents + files into a media library: shows (with seasons and
episodes, merged across torrents) and movies, with watch state and artwork."""

from __future__ import annotations

import json

from . import media
from .library import Library


def _rank(ep: dict) -> tuple:
    return (ep["progress"] >= 1, ep["ready"], ep["progress"])


class Catalog:
    def __init__(self, library: Library):
        self.library = library
        self.db = library.db
        self._parsed: dict[tuple[str, int], dict] = {}

    def _parse(self, h: str, f, torrent_name: str, n_videos: int, hint: dict | None = None) -> dict:
        k = (h, f.index)
        if k not in self._parsed:
            p = media.parse(f.name, (hint or {}).get("title") or torrent_name, n_videos)
            if hint and n_videos == 1 and p["type"] == "movie":
                # Picked from search: we already know what it is.
                p = {"type": "movie", "title": hint["title"], "year": hint.get("year")}
            self._parsed[k] = p
        return self._parsed[k]

    def wanted_metadata(self, cat: dict) -> dict[str, dict]:
        return {s["meta_key"]: {"title": s["parsed_title"], "year": s["year_hint"]} for s in cat["shows"]} | \
               {m["meta_key"]: {"title": m["parsed_title"], "year": m["year_hint"]} for m in cat["movies"]}

    def build(self, full: bool = False) -> dict:
        """full=True includes long text (summaries) for detail pages."""
        lib = self.library
        prog = self.db.progress()
        metas = self.db.all_meta()
        items = {i["hash"]: i for i in self.db.items()}
        shows: dict[str, dict] = {}
        movies: list[dict] = []

        for h, st in lib.torrents.items():
            vids = st.videos()
            tname = st.info.get("name") or ""
            item = items.get(h) or {}
            added = item.get("added_at") or 0
            hint = json.loads(item["hint"]) if item.get("hint") else None
            for f in vids:
                p = self._parse(h, f, tname, len(vids), hint)
                pr = prog.get((h, f.index), {})
                entry = {
                    "id": f"{h}:{f.index}",
                    "hash": h,
                    "index": f.index,
                    "size": f.size,
                    "progress": 1.0 if st.complete else f.progress,
                    "ready": lib.is_ready(st, f),
                    "position": pr.get("position", 0),
                    "duration": pr.get("duration", 0),
                    "watched": bool(pr.get("watched")),
                    "last_played": pr.get("last_played"),
                    "added_at": added,
                }
                if p["type"] == "episode":
                    sid = media.key(p["show"])
                    show = shows.setdefault(sid, {
                        "id": sid, "meta_key": f"show:{sid}", "parsed_title": p["show"],
                        "year_hint": p["year"], "episodes": {}, "hashes": set(), "added_at": 0,
                    })
                    show["year_hint"] = show["year_hint"] or p["year"]
                    show["hashes"].add(h)
                    show["added_at"] = max(show["added_at"], added)
                    entry.update(season=p["season"], episode=p["episode"], parsed_title=p["episode_title"])
                    slot = (p["season"], p["episode"])
                    if slot not in show["episodes"] or _rank(entry) > _rank(show["episodes"][slot]):
                        show["episodes"][slot] = entry
                else:
                    mid = media.key(p["title"], p["year"])
                    entry.update(id=f"{h}:{f.index}", movie_id=mid, meta_key=f"movie:{mid}",
                                 parsed_title=p["title"], year_hint=p["year"])
                    movies.append(entry)

        out_shows = [self._finish_show(s, metas.get(s["meta_key"]), full) for s in shows.values()]
        out_movies = [self._finish_movie(m, metas.get(m["meta_key"]), full) for m in movies]
        out_shows.sort(key=lambda s: s["title"].lower().removeprefix("the "))
        out_movies.sort(key=lambda m: m["title"].lower().removeprefix("the "))

        cont = []
        for s in out_shows:
            nxt = s["next"]
            if s["last_played"] and nxt:
                cont.append({"kind": "show", "id": s["id"], "last_played": s["last_played"]})
        for m in out_movies:
            if m["position"] > 15 and not m["watched"]:
                cont.append({"kind": "movie", "id": m["id"], "last_played": m["last_played"] or 0})
        cont.sort(key=lambda c: c["last_played"], reverse=True)

        recent = sorted(
            [{"kind": "show", "id": s["id"], "added_at": s["added_at"]} for s in out_shows] +
            [{"kind": "movie", "id": m["id"], "added_at": m["added_at"]} for m in out_movies],
            key=lambda r: r["added_at"], reverse=True)
        return {"shows": out_shows, "movies": out_movies, "continue": cont[:12], "recent": recent[:12]}

    def _finish_show(self, s: dict, meta_row: dict | None, full: bool) -> dict:
        meta = (meta_row or {}).get("data") or {}
        meta_eps = meta.get("episodes") or {}
        eps = []
        for (season, number), e in sorted(s["episodes"].items()):
            m = meta_eps.get(f"{season}x{number}") or {}
            e["title"] = m.get("name") or e.pop("parsed_title", "") or f"Episode {number}"
            e.pop("parsed_title", None)
            e["still"] = m.get("still")
            e["runtime"] = m.get("runtime")
            e["airdate"] = m.get("airdate")
            e["code"] = f"S{season:02d}E{number:02d}"
            if full:
                e["summary"] = m.get("summary") or ""
            eps.append(e)

        # What "Play" should do: carry on with the last episode you played if
        # you didn't finish it, else the next unwatched one after it, else the
        # first unwatched one, else (all watched) nothing.
        played = [e for e in eps if e["last_played"]]
        nxt = None
        if played:
            last = max(played, key=lambda e: e["last_played"])
            if not last["watched"]:
                nxt = last
            else:
                later = [e for e in eps if (e["season"], e["episode"]) > (last["season"], last["episode"])
                         and not e["watched"]]
                nxt = later[0] if later else next((e for e in eps if not e["watched"]), None)
        elif eps:
            nxt = next((e for e in eps if not e["watched"]), None)

        title = meta.get("title") or s["parsed_title"]
        out = {
            "kind": "show",
            "id": s["id"],
            "meta_key": s["meta_key"],
            "parsed_title": s["parsed_title"],
            "year_hint": s["year_hint"],
            "title": title,
            "year": meta.get("year") or s["year_hint"],
            "poster": meta.get("poster"),
            "backdrop": meta.get("backdrop"),
            "genres": meta.get("genres") or [],
            "rating": meta.get("rating"),
            "matched": bool(meta),
            "episodes": eps,
            "seasons": sorted({e["season"] for e in eps}),
            "hashes": sorted(s["hashes"]),
            "unwatched": sum(not e["watched"] for e in eps),
            "disk": int(sum(e["size"] * e["progress"] for e in eps)),
            "downloading": sum(e["progress"] < 1 for e in eps),
            "added_at": s["added_at"],
            "last_played": max((e["last_played"] or 0 for e in eps), default=0) or None,
            "next": nxt and {k: nxt[k] for k in ("id", "hash", "index", "code", "title", "position",
                                                  "duration", "ready", "still", "watched")},
        }
        if full:
            out["summary"] = meta.get("summary") or ""
        return out

    def _finish_movie(self, m: dict, meta_row: dict | None, full: bool) -> dict:
        meta = (meta_row or {}).get("data") or {}
        m.update(
            kind="movie",
            title=meta.get("title") or m["parsed_title"],
            year=meta.get("year") or m["year_hint"],
            poster=meta.get("poster"),
            backdrop=meta.get("backdrop"),
            genres=meta.get("genres") or [],
            rating=meta.get("rating"),
            matched=bool(meta),
        )
        if full:
            m["summary"] = meta.get("summary") or ""
        return m

    def find(self, kind: str, id_: str) -> dict | None:
        cat = self.build(full=True)
        pool = cat["shows"] if kind == "show" else cat["movies"]
        return next((x for x in pool if x["id"] == id_), None)


    def locate(self, h: str, idx: int, cat: dict | None = None) -> dict | None:
        """What a file is in the library: its show/movie and display labels."""
        cat = cat or self.build()
        fid = f"{h}:{idx}"
        for s in cat["shows"]:
            for i, e in enumerate(s["episodes"]):
                if e["id"] == fid:
                    nxt = s["episodes"][i + 1] if i + 1 < len(s["episodes"]) else None
                    prv = s["episodes"][i - 1] if i > 0 else None
                    return {"kind": "show", "id": s["id"], "title": s["title"],
                            "subtitle": f"{e['code']} · {e['title']}", "art": e["still"] or s["poster"],
                            "poster": s["poster"], "next": nxt and (nxt["hash"], nxt["index"]),
                            "next_label": nxt and f"{nxt['code']} · {nxt['title']}",
                            "prev": prv and (prv["hash"], prv["index"]),
                            "prev_label": prv and f"{prv['code']} · {prv['title']}"}
        for m in cat["movies"]:
            if m["id"] == fid:
                return {"kind": "movie", "id": m["id"], "title": m["title"],
                        "subtitle": str(m["year"] or ""), "art": m["backdrop"] or m["poster"],
                        "poster": m["poster"], "next": None, "next_label": None,
                        "prev": None, "prev_label": None}
        return None
