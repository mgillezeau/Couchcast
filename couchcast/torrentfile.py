"""Just enough bencode to get a .torrent's infohash."""

from __future__ import annotations

import hashlib


def _skip(data: bytes, i: int) -> int:
    c = data[i:i + 1]
    if c == b"i":
        return data.index(b"e", i) + 1
    if c in (b"l", b"d"):
        i += 1
        while data[i:i + 1] != b"e":
            i = _skip(data, i)
        return i + 1
    if c.isdigit():
        colon = data.index(b":", i)
        return colon + 1 + int(data[i:colon])
    raise ValueError(f"bad bencode at {i}")


def infohash_v1(data: bytes) -> str:
    """SHA-1 of the raw bencoded 'info' dictionary (hex, lowercase)."""
    if data[:1] != b"d":
        raise ValueError("not a torrent file")
    i = 1
    while data[i:i + 1] != b"e":
        colon = data.index(b":", i)
        klen = int(data[i:colon])
        key = data[colon + 1:colon + 1 + klen]
        vstart = colon + 1 + klen
        vend = _skip(data, vstart)
        if key == b"info":
            return hashlib.sha1(data[vstart:vend]).hexdigest()
        i = vend
    raise ValueError("torrent has no info dictionary")
