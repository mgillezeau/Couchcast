"""Direct HTTPS downloads. Nothing starts new ones any more (they were for
Internet Archive titles, whose search has been removed); this stays so that
ones already in a library keep playing, resuming and deleting properly.

The Archive's "torrents" are really its own web servers behind a torrent
wrapper, and those torrents break at file boundaries (pieces shared with
metadata files that change after the torrent was made). Downloading the
chosen file directly is faster and exact, and lets playback jump anywhere:
when the player asks for bytes we don't have yet, we fetch from there.

An HttpState looks like a TorrentState to the rest of CouchCast."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from pathlib import Path, PurePath
from urllib.parse import quote

import httpx

from .library import SUB_EXT, VIDEO_EXT, FileInfo, TorrentState

log = logging.getLogger("couchcast.http")
CHUNK = 256 * 1024
TAIL = 4 * 1024 * 1024  # MP4/MKV keep their index at the end; get it first


def http_id(url: str) -> str:
    return "http-" + hashlib.sha1(url.encode()).hexdigest()[:35]


class Ranges:
    """Sorted, merged list of downloaded [start, end) byte ranges."""

    def __init__(self, spans=None):
        self.spans: list[list[int]] = [list(s) for s in (spans or [])]

    def add(self, start: int, end: int) -> None:
        out = []
        for s, e in self.spans:
            if e < start or s > end:
                out.append([s, e])
            else:
                start, end = min(s, start), max(e, end)
        out.append([start, end])
        out.sort()
        merged = []
        for s, e in out:
            if merged and s <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], e)
            else:
                merged.append([s, e])
        self.spans = merged

    def covers(self, start: int, end: int) -> bool:  # end exclusive
        return any(s <= start and end <= e for s, e in self.spans)

    def contiguous_from(self, start: int) -> int:
        for s, e in self.spans:
            if s <= start < e:
                return e
        return start

    def first_gap(self, start: int, size: int) -> tuple[int, int] | None:
        pos = start
        for s, e in self.spans:
            if e <= pos:
                continue
            if s > pos:
                return pos, min(s, size)
            pos = e
        return (pos, size) if pos < size else None

    def total(self) -> int:
        return sum(e - s for s, e in self.spans)


class HttpState(TorrentState):
    """One direct download (one or more files from one Archive item)."""

    def __init__(self, hid: str, name: str, base_url: str, files: list[dict], save_dir: Path, state_dir: Path):
        super().__init__(hid, {"name": name, "progress": 0.0, "state": "downloading", "dlspeed": 0,
                               "eta": 8640000, "num_seeds": None, "num_leechs": 0, "size": 0,
                               "save_path": str(save_dir), "http": True})
        self.base_url = base_url
        self.save_dir = save_dir
        self.state_file = state_dir / f"{hid}.json"
        self.piece_size = 1  # unused; keeps TorrentState helpers happy
        saved = json.loads(self.state_file.read_text()) if self.state_file.exists() else {}
        self.ranges = {i: Ranges(saved.get(str(i))) for i in range(len(files))}
        self.deleted: set[int] = set(saved.get("deleted", []))
        for i, f in enumerate(files):
            ext = PurePath(f["name"]).suffix.lower()
            kind = "video" if ext in VIDEO_EXT or ext == ".ogv" else "sub" if ext in SUB_EXT else "other"
            self.files.append(FileInfo(i, f["name"], int(f["size"]), 0.0, 0, kind))
        self.remote = {i: f.get("remote") or f["name"] for i, f in enumerate(files)}
        self.want: tuple[int, int] | None = None  # (file index, offset) the player is waiting for
        self.retarget = asyncio.Event()
        self.task: asyncio.Task | None = None
        self.error: str | None = None
        self._speed_bytes = 0
        self._speed_at = time.monotonic()
        self._saved_at = 0.0
        self._update()

    # TorrentState interface -------------------------------------------------
    def live_files(self) -> list[FileInfo]:
        return [f for f in self.files if f.index not in self.deleted]

    @property
    def complete(self) -> bool:
        return all(self.ranges[f.index].covers(0, f.size) for f in self.live_files())

    def disk_path(self, f: FileInfo) -> Path | None:
        p = self.save_dir / f.name
        return p if p.exists() else None

    def has_range(self, f: FileInfo, start: int, end: int) -> bool:
        return self.ranges[f.index].covers(start, end + 1)

    def buffered(self, f: FileInfo) -> int:
        return min(f.size, self.ranges[f.index].contiguous_from(0))

    def videos(self) -> list[FileInfo]:
        return sorted((f for f in self.live_files() if f.kind == "video"), key=lambda f: f.name.lower())

    def delete_file(self, f: FileInfo) -> Path:
        """Stop fetching one file and forget its data; returns its path."""
        self.deleted.add(f.index)
        self.ranges[f.index] = Ranges()
        if self.want and self.want[0] == f.index:
            self.want = None
        self.retarget.set()
        self._save()
        return self.save_dir / f.name

    def demand(self, f: FileInfo, offset: int) -> None:
        """The player needs bytes we don't have: download from there next."""
        if self.want != (f.index, offset):
            self.want = (f.index, offset)
            self.retarget.set()

    # bookkeeping --------------------------------------------------------------
    def _update(self) -> None:
        total = sum(f.size for f in self.live_files()) or 1
        have = sum(min(self.ranges[f.index].total(), f.size) for f in self.live_files())
        for f in self.files:
            f.progress = min(1.0, self.ranges[f.index].total() / (f.size or 1))
        now = time.monotonic()
        if now - self._speed_at >= 1:
            self.info["dlspeed"] = int(self._speed_bytes / (now - self._speed_at))
            self._speed_bytes, self._speed_at = 0, now
        speed = self.info["dlspeed"]
        self.info.update(progress=have / total, size=total,
                         eta=int((total - have) / speed) if speed else 8640000,
                         state="error" if self.error else "uploading" if have >= total else "downloading")
        if now - self._saved_at > 3 or have >= total:
            self._save()

    def _save(self) -> None:
        self._saved_at = time.monotonic()
        data = {str(i): r.spans for i, r in self.ranges.items()}
        data["deleted"] = sorted(self.deleted)
        self.state_file.write_text(json.dumps(data))

    # downloading ------------------------------------------------------------------
    def start(self, client: httpx.AsyncClient) -> None:
        if not self.complete and (self.task is None or self.task.done()):
            self.task = asyncio.create_task(self._run(client))

    async def stop(self) -> None:
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):
                pass
        self._save()

    def _next_job(self) -> tuple[FileInfo, int, int] | None:
        if self.want:
            # Stay ahead of where you're watching; fill skipped parts later.
            idx, off = self.want
            f = self.file(idx)
            gap = self.ranges[idx].first_gap(off, f.size) if f else None
            if gap:
                return f, gap[0], gap[1]
            self.want = None
        for f in self.live_files():
            if f.kind not in ("video", "sub"):
                continue
            r = self.ranges[f.index]
            if f.kind == "video" and f.size > TAIL * 2 and not r.covers(f.size - TAIL, f.size):
                return f, f.size - TAIL, f.size
            gap = r.first_gap(0, f.size)
            if gap:
                return f, gap[0], gap[1]
        return None

    async def _run(self, client: httpx.AsyncClient) -> None:
        failures = 0
        while True:
            job = self._next_job()
            if job is None:
                self._update()
                log.info("finished %s", self.info["name"])
                return
            f, start, end = job
            self.retarget.clear()
            path = self.save_dir / f.name
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists():
                with open(path, "wb") as fh:
                    fh.truncate(f.size)
            url = self.base_url + quote(self.remote[f.index])
            try:
                async with client.stream("GET", url, headers={"Range": f"bytes={start}-{end - 1}"}) as r:
                    if r.status_code not in (200, 206):
                        raise httpx.HTTPStatusError(f"HTTP {r.status_code}", request=r.request, response=r)
                    if r.status_code == 200 and start:
                        raise httpx.HTTPError("server ignored the byte range")
                    pos = start
                    with open(path, "r+b") as fh:
                        async for chunk in r.aiter_bytes(CHUNK):
                            fh.seek(pos)
                            await asyncio.to_thread(fh.write, chunk)
                            self.ranges[f.index].add(pos, pos + len(chunk))
                            pos += len(chunk)
                            self._speed_bytes += len(chunk)
                            self._update()
                            if self.retarget.is_set() or pos >= end:
                                break
                failures = 0
                self.error = None
            except asyncio.CancelledError:
                raise
            except Exception as e:
                failures += 1
                self.error = str(e) if failures >= 5 else None
                log.warning("download %s (%s-%s) failed: %s", f.name, start, end, e)
                await asyncio.sleep(min(60, 2 ** failures))
            self._update()


class HttpDownloads:
    def __init__(self, save_dir: Path, state_dir: Path):
        self.save_dir = save_dir
        self.state_dir = state_dir
        state_dir.mkdir(parents=True, exist_ok=True)
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(30, read=60), follow_redirects=True,
                                        headers={"User-Agent": "CouchCast/1.0"})
        self.states: dict[str, HttpState] = {}

    def add(self, hid: str, name: str, base_url: str, files: list[dict]) -> HttpState:
        st = self.states.get(hid)
        if st is None:
            st = HttpState(hid, name, base_url, files, self.save_dir, self.state_dir)
            self.states[hid] = st
        st.start(self.client)
        return st

    async def remove(self, hid: str, delete_files: bool) -> None:
        st = self.states.pop(hid, None)
        if not st:
            return
        await st.stop()
        st.state_file.unlink(missing_ok=True)
        if delete_files:
            for f in st.files:
                (self.save_dir / f.name).unlink(missing_ok=True)
            folder = self.save_dir / PurePath(st.files[0].name).parts[0] if st.files else None
            if folder and folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()

    async def close(self) -> None:
        for st in self.states.values():
            await st.stop()
        await self.client.aclose()
