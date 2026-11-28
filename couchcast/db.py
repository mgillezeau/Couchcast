"""Tiny SQLite store: which torrents belong to CouchCast and watch progress."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    hash      TEXT PRIMARY KEY,
    name      TEXT,
    added_at  REAL,
    autoplay  INTEGER DEFAULT 0,
    prepared  INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS meta (
    key        TEXT PRIMARY KEY,   -- "show:<id>" or "movie:<id>"
    data       TEXT,               -- JSON from TVmaze/TMDB, normalised
    query      TEXT,               -- user-supplied search override
    fetched_at REAL,
    ok         INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS progress (
    hash        TEXT,
    file_index  INTEGER,
    position    REAL DEFAULT 0,
    duration    REAL DEFAULT 0,
    watched     INTEGER DEFAULT 0,
    last_played REAL,
    PRIMARY KEY (hash, file_index)
);
"""


class DB:
    def __init__(self, path: Path):
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(SCHEMA)
            cols = {r[1] for r in self._conn.execute("PRAGMA table_info(items)")}
            for col in ("files", "source", "hint"):  # added in later versions
                if col not in cols:
                    self._conn.execute(f"ALTER TABLE items ADD COLUMN {col} TEXT")
            self._conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
            self._conn.commit()

    def _exec(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            cur = self._conn.execute(sql, args)
            rows = cur.fetchall()
            self._conn.commit()
            return rows

    # items -----------------------------------------------------------------
    def add_item(self, h: str, name: str, autoplay: bool, files: list[str] | None = None,
                 source: dict | None = None, hint: dict | None = None) -> None:
        """files: which files of a torrent to download. source: how to resume
        a direct download. hint: title/year from search, to name it nicely."""
        self._exec(
            "INSERT INTO items (hash, name, added_at, autoplay, files, source, hint) VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(hash) DO UPDATE SET autoplay=excluded.autoplay, "
            "files=COALESCE(excluded.files, items.files), source=COALESCE(excluded.source, items.source), "
            "hint=COALESCE(excluded.hint, items.hint), "
            "prepared=CASE WHEN excluded.files IS NULL THEN items.prepared ELSE 0 END",
            (h, name, time.time(), int(autoplay), json.dumps(files) if files else None,
             json.dumps(source) if source else None, json.dumps(hint) if hint else None),
        )

    def get_setting(self, key: str, default=None):
        rows = self._exec("SELECT value FROM settings WHERE key=?", (key,))
        return json.loads(rows[0]["value"]) if rows else default

    def delete_setting(self, key: str) -> None:
        self._exec("DELETE FROM settings WHERE key=?", (key,))

    def set_setting(self, key: str, value) -> None:
        self._exec("INSERT INTO settings (key, value) VALUES (?, ?) "
                   "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))

    def items(self) -> list[dict]:
        return [dict(r) for r in self._exec("SELECT * FROM items ORDER BY added_at DESC")]

    def set_item(self, h: str, **fields) -> None:
        cols = ", ".join(f"{k}=?" for k in fields)
        self._exec(f"UPDATE items SET {cols} WHERE hash=?", (*fields.values(), h))

    def rekey(self, old: str, new: str) -> None:
        self._exec("UPDATE OR REPLACE items SET hash=? WHERE hash=?", (new, old))
        self._exec("UPDATE OR REPLACE progress SET hash=? WHERE hash=?", (new, old))

    def remove_item(self, h: str) -> None:
        self._exec("DELETE FROM items WHERE hash=?", (h,))
        self._exec("DELETE FROM progress WHERE hash=?", (h,))

    # metadata --------------------------------------------------------------
    def all_meta(self) -> dict[str, dict]:
        out = {}
        for r in self._exec("SELECT * FROM meta"):
            d = dict(r)
            d["data"] = json.loads(d["data"]) if d["data"] else None
            out[d["key"]] = d
        return out

    def save_meta(self, key: str, data: dict | None, query: str | None = None) -> None:
        self._exec(
            "INSERT INTO meta (key, data, query, fetched_at, ok) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET data=excluded.data, fetched_at=excluded.fetched_at, "
            "ok=excluded.ok, query=COALESCE(excluded.query, meta.query)",
            (key, json.dumps(data) if data else None, query, time.time(), int(bool(data))),
        )

    def set_meta_query(self, key: str, query: str) -> None:
        self._exec("INSERT INTO meta (key, query, fetched_at, ok) VALUES (?, ?, 0, 0) "
                   "ON CONFLICT(key) DO UPDATE SET query=excluded.query, fetched_at=0, ok=0", (key, query))

    # progress --------------------------------------------------------------
    def progress(self) -> dict[tuple[str, int], dict]:
        return {(r["hash"], r["file_index"]): dict(r) for r in self._exec("SELECT * FROM progress")}

    def save_progress(self, h: str, idx: int, position: float, duration: float,
                      watched: bool | None = None) -> None:
        if watched is None:
            watched = duration > 0 and position >= duration * 0.93
        self._exec(
            "INSERT INTO progress (hash, file_index, position, duration, watched, last_played) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(hash, file_index) DO UPDATE SET "
            "position=excluded.position, duration=excluded.duration, "
            "watched=excluded.watched, last_played=excluded.last_played",
            (h, idx, position, duration, int(watched), time.time()),
        )
