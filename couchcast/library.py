"""Joins qBittorrent's view of the downloads with CouchCast's watch history,
and knows which bytes of each video are on disk yet."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path, PurePath

from .db import DB
from .qbit import Qbit, QbitError

log = logging.getLogger("couchcast.library")

VIDEO_EXT = {".mkv", ".mp4", ".m4v", ".avi", ".mov", ".webm", ".ts", ".m2ts", ".wmv", ".mpg", ".mpeg", ".flv"}
SUB_EXT = {".srt", ".ass", ".ssa", ".sub", ".idx", ".vtt", ".sup"}
JUNK_RE = re.compile(r"\bsample\b", re.I)

_TAG_RE = re.compile(
    r"\b(2160p|1080p|720p|480p|4k|uhd|hdr|hdr10|dv|web[- ]?dl|webrip|web|bluray|blu-ray|brrip|"
    r"bdrip|dvdrip|hdtv|remux|x264|x265|h ?264|h ?265|hevc|avc|aac|ac3|dts|ddp?5 ?1|10bit|proper|repack)\b.*",
    re.I,
)
_EP_RE = re.compile(r"\b[Ss](\d{1,2})[ ._-]?[Ee](\d{1,3})\b")


def pretty_title(filename: str) -> str:
    stem = PurePath(filename).stem if PurePath(filename).suffix.lower() in VIDEO_EXT else PurePath(filename).name
    s = re.sub(r"[\[\(]((?:19|20)\d{2})[\]\)]", r" \1 ", stem)  # keep "(1968)"
    s = re.sub(r"[\[\(][^\]\)]*[\]\)]", " ", s)
    s = re.sub(r"[._]+", " ", s)
    ep = _EP_RE.search(s)
    if ep:
        show = s[: ep.start()].strip(" -")
        tag = f"S{int(ep.group(1)):02d}E{int(ep.group(2)):02d}"
        return f"{show} · {tag}" if show else tag
    s = _TAG_RE.sub("", s)
    year = re.search(r"\b(19|20)\d{2}\b", s)
    if year and year.start() > 0:
        s = s[: year.start()].strip() + f" ({year.group(0)})"
    return re.sub(r"\s+", " ", s).strip(" -") or stem


@dataclass
class FileInfo:
    index: int
    name: str
    size: int
    progress: float
    offset: int  # byte offset of this file inside the torrent's piece space
    kind: str  # "video" | "sub" | "other"
    priority: int = 1  # 0 = not downloading


@dataclass
class TorrentState:
    hash: str
    info: dict
    files: list[FileInfo] = field(default_factory=list)
    piece_size: int = 0
    pieces: list[int] = field(default_factory=list)
    pieces_at: float = 0.0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    # Pieces shared with a file we deleted. They were complete and verified
    # when we deleted it, and the other file's bytes in them are untouched,
    # but the torrent can't re-verify them any more. Count them as present.
    trusted: set[int] = field(default_factory=set)

    def _have(self, p: int) -> bool:
        return self.pieces[p] == 2 or p in self.trusted

    @property
    def complete(self) -> bool:
        return self.info.get("progress", 0) >= 1.0

    def file(self, idx: int) -> FileInfo | None:
        return next((f for f in self.files if f.index == idx), None)

    def videos(self) -> list[FileInfo]:
        vids = [f for f in self.files if f.kind == "video" and f.priority != 0]
        real = [f for f in vids if not JUNK_RE.search(f.name)]
        return sorted(real or vids, key=lambda f: f.name.lower())

    def disk_path(self, f: FileInfo) -> Path | None:
        roots = [self.info.get("save_path"), self.info.get("download_path")]
        for root in filter(None, roots):
            for suffix in ("", ".!qB"):
                p = Path(root) / (f.name + suffix)
                if p.exists():
                    return p
        return None

    def piece_span(self, f: FileInfo, start: int, end: int) -> range:
        ps = self.piece_size
        return range((f.offset + start) // ps, (f.offset + end) // ps + 1)

    def has_range(self, f: FileInfo, start: int, end: int) -> bool:
        if self.complete or f.progress >= 1.0:
            return True
        if not self.pieces or not self.piece_size:
            return False
        span = self.piece_span(f, start, end)
        if span.stop > len(self.pieces):
            return False
        return all(self._have(p) for p in span)

    def buffered(self, f: FileInfo) -> int:
        """Bytes available contiguously from the start of the file."""
        if self.complete or f.progress >= 1.0:
            return f.size
        if not self.pieces or not self.piece_size or f.size == 0:
            return 0
        ps = self.piece_size
        p = f.offset // ps
        while p < len(self.pieces) and self._have(p):
            p += 1
        return max(0, min(f.size, p * ps - f.offset))


def _layout(files: list[dict], piece_size: int) -> list[FileInfo]:
    """Compute each file's offset in the torrent. qBittorrent hides BEP47 pad
    files, so when the running sum disagrees with the file's first piece we
    snap to the piece boundary (that's what pad files do)."""
    out, offset = [], 0
    for f in sorted(files, key=lambda x: x["index"]):
        first_piece = (f.get("piece_range") or [0, 0])[0]
        if piece_size and f["size"] > 0 and offset // piece_size != first_piece:
            offset = first_piece * piece_size
        ext = PurePath(f["name"]).suffix.lower()
        kind = "video" if ext in VIDEO_EXT else "sub" if ext in SUB_EXT else "other"
        out.append(FileInfo(f["index"], f["name"], f["size"], f.get("progress", 0.0), offset, kind,
                            f.get("priority", 1)))
        offset += f["size"]
    return out


class Library:
    def __init__(self, qbit: Qbit, db: DB, download_dir: Path, ready_bytes: int,
                 state_dir: Path | None = None):
        from .httpdl import HttpDownloads

        self.http = HttpDownloads(download_dir, state_dir or download_dir / ".couchcast")
        self.qbit = qbit
        self.db = db
        self.download_dir = download_dir
        self.ready_bytes = ready_bytes
        self.torrents: dict[str, TorrentState] = {}
        self._pending_deletes: set[Path] = set()
        self._recheck_after: set[str] = set()
        self.error: str | None = None

    # polling ---------------------------------------------------------------
    def restore_direct(self) -> None:
        """Resume direct downloads after a restart."""
        for item in self.db.items():
            if item.get("source") and item["hash"] not in self.http.states:
                src = json.loads(item["source"])
                self.http.add(item["hash"], src["name"], src["base_url"], src["files"])

    async def refresh(self) -> None:
        if self._pending_deletes:
            self._delete_pending()
        for h in list(self._recheck_after):
            if not any(str(p).startswith(str(self.download_dir)) for p in self._pending_deletes):
                self._recheck_after.discard(h)
                try:
                    await self.qbit.recheck(h)
                except QbitError as e:
                    log.warning("recheck %s: %s", h[:8], e)
        for h, st in self.http.states.items():
            st._update()
            self.torrents[h] = st
        try:
            infos = {t["hash"]: t for t in await self.qbit.torrents()}
            self.error = None
        except QbitError as e:
            self.error = str(e)
            return
        items = {i["hash"]: i for i in self.db.items()}
        aliases = {}
        for h, t in infos.items():
            for alt in (t.get("infohash_v1"), (t.get("infohash_v2") or "")[:40]):
                if alt and alt != h:
                    aliases[alt] = h
        for h in [h for h in items if h not in infos and h in aliases]:
            self.db.rekey(h, aliases[h])  # hybrid torrent's ID changed under us
            items[aliases[h]] = items.pop(h)
        for h in list(self.torrents):
            if h not in infos and h not in self.http.states:
                del self.torrents[h]
        for h, info in infos.items():
            if h not in items:  # tagged in qBittorrent but unknown to us: adopt
                self.db.add_item(h, info.get("name", h), autoplay=False)
                items[h] = {"hash": h, "prepared": 0, "autoplay": 0}
            if h not in self.torrents:
                self.torrents[h] = TorrentState(h, info, trusted=set(self.db.get_setting(f"trusted:{h}", [])))
            st = self.torrents[h]
            st.info = info
            try:
                await self._refresh_torrent(st, items[h])
            except QbitError as e:
                log.warning("refresh %s: %s", h[:8], e)

    async def _refresh_torrent(self, st: TorrentState, item: dict) -> None:
        if st.piece_size <= 0:
            # qBittorrent reports -1 until a magnet's metadata has arrived.
            props = await self.qbit.properties(st.hash)
            st.piece_size = max(0, props.get("piece_size") or 0)
        files = await self.qbit.files(st.hash)
        if files and st.piece_size:
            st.files = _layout(files, st.piece_size)
        if st.files and not item.get("prepared"):
            await self._prepare(st, item)
        elif st.files and not st.complete and not (st.info.get("seq_dl") and st.info.get("f_l_piece_prio")):
            await self.qbit.ensure_sequential(st.hash, st.info)
        if not st.complete and st.files and time.monotonic() - st.pieces_at > 0.8:
            await self.update_pieces(st)
        if st.trusted and st.pieces:
            self._apply_trusted(st)

    def _apply_trusted(self, st: TorrentState) -> None:
        """A file whose only missing pieces are trusted ones is complete; a
        torrent whose wanted files are all complete is done."""
        wanted = [f for f in st.files if f.priority != 0 and f.size]
        for f in wanted:
            if f.progress < 1.0 and st.has_range(f, 0, f.size - 1):
                f.progress = 1.0
        if wanted and all(f.progress >= 1.0 for f in wanted) and st.info.get("progress", 0) < 1.0:
            st.info = {**st.info, "progress": 1.0, "amount_left": 0,
                       "state": "stalledUP" if "DL" in st.info.get("state", "") else st.info.get("state")}

    async def _prepare(self, st: TorrentState, item: dict) -> None:
        """Once metadata arrives: skip files we'll never play (samples, nfo,
        art), and when one version was picked, everything but that version."""
        videos = st.videos()
        wanted = set(json.loads(item["files"])) if item.get("files") else None
        if wanted:
            picked = [f for f in st.files if PurePath(f.name).name in wanted
                      or any(f.name.endswith("/" + w) for w in wanted)]
            videos = picked or videos
        if videos:
            stems = {PurePath(f.name).stem.lower() for f in videos}
            subs = {f.index for f in st.files if f.kind == "sub" and (not wanted or any(
                PurePath(f.name).name.lower().startswith(stem) for stem in stems))}
            keep = {f.index for f in videos} | subs
            skip = [f.index for f in st.files if f.index not in keep]
            await self.qbit.set_file_priority(st.hash, skip, 0)
            await self.qbit.ensure_sequential(st.hash, reapply=bool(skip))
        self.db.set_item(st.hash, prepared=1, name=st.info.get("name", st.hash))

    async def update_pieces(self, st: TorrentState) -> None:
        async with st.lock:
            if time.monotonic() - st.pieces_at < 0.4:
                return
            st.pieces = await self.qbit.piece_states(st.hash)
            st.pieces_at = time.monotonic()

    async def wait_for_range(self, h: str, idx: int, start: int, end: int) -> None:
        """Block until bytes [start, end] of a file are downloaded."""
        while True:
            st = self.torrents.get(h)
            if st is None:
                raise FileNotFoundError(h)
            f = st.file(idx)
            if f is None:
                raise FileNotFoundError(f"{h}/{idx}")
            if st.has_range(f, start, end):
                return
            if hasattr(st, "demand"):
                st.demand(f, start)  # direct download: fetch from here next
                await asyncio.sleep(0.2)
                continue
            await asyncio.sleep(0.4)
            try:
                await self.update_pieces(st)
            except QbitError:
                pass

    # actions ---------------------------------------------------------------
    async def add(self, source: str, autoplay: bool, files: list[str] | None = None,
                  torrent: bytes | None = None, hint: dict | None = None) -> str:
        h = await self.qbit.add(source, str(self.download_dir), torrent)
        self.db.add_item(h, h, autoplay, files, hint=hint)
        await self.refresh()
        return h

    async def add_direct(self, hid: str, name: str, base_url: str, files: list[dict], autoplay: bool,
                         hint: dict | None) -> str:
        self.db.add_item(hid, name, autoplay, source={"name": name, "base_url": base_url, "files": files},
                         hint=hint)
        self.torrents[hid] = self.http.add(hid, name, base_url, files)
        return hid

    async def remove(self, h: str, delete_files: bool = True) -> None:
        if h in self.http.states:
            await self.http.remove(h, delete_files)
        else:
            try:
                await self.qbit.delete(h, delete_files)
            except QbitError as e:
                log.warning("delete %s: %s", h[:8], e)
        self.db.remove_item(h)
        self.db.delete_setting(f"trusted:{h}")
        self.torrents.pop(h, None)

    async def delete_file(self, h: str, idx: int) -> bool:
        """Delete one video (an episode, or one film of several) from a
        download. If it was the last video left, the whole download goes.
        Returns True if the whole download was removed."""
        st = self.torrents.get(h)
        f = st.file(idx) if st else None
        if not f:
            raise FileNotFoundError(f"{h}:{idx}")
        if [v.index for v in st.videos()] == [idx]:
            await self.remove(h, delete_files=True)
            return True
        doomed = [f] + [s for s in st.files if s.kind == "sub" and PurePath(s.name).stem.lower()
                        .startswith(PurePath(f.name).stem.lower())]
        if h in self.http.states:
            paths = [st.delete_file(x) for x in doomed]
        else:
            if not st.complete:
                st.pieces_at = 0
                await self.update_pieces(st)
            keep = [x for x in st.files if x.priority != 0 and x not in doomed and x.size]
            shared = set()
            for x in doomed:
                if not x.size:
                    continue
                span = st.piece_span(x, 0, x.size - 1)
                for p in {span.start, span.stop - 1}:
                    if any(p in st.piece_span(k, 0, k.size - 1) for k in keep) and \
                            (st.complete or (p < len(st.pieces) and st.pieces[p] == 2)):
                        shared.add(p)
            st.trusted |= shared
            self.db.set_setting(f"trusted:{h}", sorted(st.trusted))
            paths = [p for x in doomed if (p := st.disk_path(x))]
            await self.qbit.set_file_priority(h, [x.index for x in doomed], 0)
            for x in doomed:
                x.priority = 0
        for p in paths:
            self._pending_deletes.add(p)
        self._delete_pending()
        if h not in self.http.states:
            # The torrent still believes it has those pieces; re-verify so it
            # doesn't try to share data that's gone (which would error it).
            self._recheck_after.add(h)
        return False

    def _delete_pending(self) -> None:
        """Delete files, retrying ones Windows still has open (qBittorrent
        lets go of them shortly after their priority drops to zero)."""
        for p in list(self._pending_deletes):
            try:
                p.unlink(missing_ok=True)
                self._pending_deletes.discard(p)
                for parent in p.parents:  # tidy up now-empty folders
                    if parent == self.download_dir or not parent.is_dir() or any(parent.iterdir()):
                        break
                    parent.rmdir()
            except PermissionError:
                pass
            except OSError as e:
                log.warning("couldn't delete %s: %s", p, e)
                self._pending_deletes.discard(p)

    def is_ready(self, st: TorrentState, f: FileInfo) -> bool:
        if st.complete or f.progress >= 1.0:
            return True
        need = min(self.ready_bytes, f.size)
        return st.buffered(f) >= need and st.has_range(f, max(0, f.size - 1), f.size - 1)

    def resume_point(self, h: str, idx: int) -> float:
        p = self.db.progress().get((h, idx))
        if not p or p["watched"] or p["position"] < 15:
            return 0.0
        return max(0.0, p["position"] - 5)

    def default_file(self, h: str) -> int | None:
        """Which episode to play when the user taps the show itself."""
        st = self.torrents.get(h)
        if not st or not st.videos():
            return None
        prog = self.db.progress()
        vids = st.videos()
        started = [(prog[(h, f.index)]["last_played"], f) for f in vids
                   if (h, f.index) in prog and not prog[(h, f.index)]["watched"]]
        if started:
            return max(started, key=lambda x: x[0])[1].index
        for f in vids:
            if not prog.get((h, f.index), {}).get("watched"):
                return f.index
        return vids[0].index

    # snapshot for the UIs ---------------------------------------------------
    def snapshot(self) -> dict:
        prog = self.db.progress()
        items = []
        for item in self.db.items():
            h = item["hash"]
            st = self.torrents.get(h)
            info = st.info if st else {}
            files = []
            for f in st.videos() if st else []:
                p = prog.get((h, f.index), {})
                files.append({
                    "index": f.index,
                    "title": pretty_title(PurePath(f.name).name),
                    "size": f.size,
                    "progress": 1.0 if st.complete else f.progress,
                    "buffered": st.buffered(f),
                    "ready": self.is_ready(st, f),
                    "position": p.get("position", 0),
                    "duration": p.get("duration", 0),
                    "watched": bool(p.get("watched")),
                    "last_played": p.get("last_played"),
                })
            items.append({
                "hash": h,
                "name": pretty_title(info.get("name") or item["name"] or h),
                "raw_name": info.get("name") or item["name"],
                "added_at": item["added_at"],
                "missing": st is None,
                "metadata": bool(st and st.files),
                "state": info.get("state", "missing"),
                "progress": info.get("progress", 0),
                "dlspeed": info.get("dlspeed", 0),
                "eta": info.get("eta", 0),
                "seeds": info.get("num_seeds", 0),
                "http": bool(info.get("http")),
                "peers": info.get("num_leechs", 0),
                "size": info.get("size", 0),
                "autoplay": bool(item["autoplay"]),
                "files": files,
                "default_file": self.default_file(h),
            })
        return {"items": items, "error": self.error}
