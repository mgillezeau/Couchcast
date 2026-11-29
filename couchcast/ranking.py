"""Picks which version of something to download.

Every candidate gets two plain estimates, from its size, how many people
share it and your measured download speed:
  * how long until it can start playing, and
  * whether it will play through without pausing (download speed vs. the
    video's bitrate).
"Recommended" is the best quality, up to your cap, that starts quickly and
plays smoothly. "Faster" and "Best quality" are the alternatives.
"""

from __future__ import annotations

import math
import re

DEFAULT_SPEED = 4_000_000          # bytes/s assumed until we've measured yours
WEBSEED_SPEED = 3_000_000          # Internet Archive's own servers, roughly
CONNECT_OVERHEAD = 8               # seconds to find peers / fetch metadata
TYPICAL_RUNTIME = {"movie": 6600, "episode": 2700}
# When a site doesn't say how big a file is, assume a typical size for its quality.
TYPICAL_SIZE = {2160: 15e9, 1080: 3e9, 720: 1.3e9, 480: 0.7e9, 240: 0.3e9}

_RES = [(re.compile(r"\b(2160p|4k|uhd)\b", re.I), 2160), (re.compile(r"\b1080[pi]\b", re.I), 1080),
        (re.compile(r"\b720p\b", re.I), 720),
        (re.compile(r"\b(480p|576p|dvdrip|dvd|sdtv|pdtv|xvid|divx)\b", re.I), 480)]
_HEVC = re.compile(r"\b(x265|h ?265|hevc|av1)\b", re.I)
# Bitrate (bits/s, H.264) at which each resolution looks as good as it gets.
_GOOD_BITRATE = {240: 0.8e6, 480: 2.0e6, 720: 4.0e6, 1080: 8.0e6, 2160: 20e6}
_RES_POINTS = {240: 1, 480: 2, 720: 3, 1080: 4, 2160: 5}
_JUNK = re.compile(r"\b(cam|camrip|hdcam|ts|telesync|hdts|tc|telecine|screener|scr|dvdscr)\b", re.I)


def resolution_from_name(name: str) -> int | None:
    n = name.replace(".", " ").replace("_", " ")
    for rx, res in _RES:
        if rx.search(n):
            return res
    return None


def resolution_from_height(h: int | None) -> int | None:
    if not h:
        return None
    for res in (2160, 1080, 720, 480):
        if h >= res * 0.85:
            return res
    return 240


def res_label(res: int | None) -> str:
    return {2160: "4K", 240: "Low-res"}.get(res, f"{res}p") if res else "Unknown quality"


def _fmt_secs(s: float) -> str:
    if s < 60:
        return f"~{max(5, int(round(s / 5) * 5))} s"
    if s < 3600:
        return f"~{round(s / 60)} min"
    return f"~{s / 3600:.1f} h"


def assess(r: dict, speed: float, ready_bytes: int) -> dict:
    """Adds expected_speed, start_secs, finish_secs, bitrate, smooth to r."""
    seeds = r.get("seeders")
    r["seeders_unknown"] = seeds is None and not r.get("webseed")
    if r.get("webseed"):
        swarm = min(speed, WEBSEED_SPEED)
    elif r["seeders_unknown"]:
        swarm = speed * 0.5   # the site doesn't say; assume a so-so swarm
    elif not seeds:
        swarm = 0.0
    else:
        # Diminishing returns: 500 seeds isn't ten times better than 50.
        swarm = speed * (1 - math.exp(-seeds / 12))
    r["size_unknown"] = not r.get("size")
    size = r.get("size") or TYPICAL_SIZE.get(r.get("resolution") or 480, 0.7e9) * max(1, r.get("videos", 1))
    runtime = r.get("duration") or TYPICAL_RUNTIME.get(r.get("kind", "movie"), 6600) * max(1, r.get("videos", 1))
    bitrate = size / runtime if runtime else 0
    r["expected_speed"] = swarm
    r["bitrate"] = bitrate
    r["start_secs"] = CONNECT_OVERHEAD + min(size, ready_bytes) / swarm if swarm else math.inf
    r["finish_secs"] = size / swarm if swarm else math.inf
    r["smooth"] = bool(swarm) and swarm >= bitrate * 1.25
    r["junk"] = bool(_JUNK.search((r.get("name") or "").replace(".", " "))) or \
        "sample" in (r.get("name") or "").lower()
    r["score"] = quality_score(r)
    return r


def codec_efficiency(r: dict) -> float:
    """How much picture a bit buys, relative to H.264."""
    s = f"{r.get('format') or ''} {r.get('name') or ''}".lower().replace(".", " ")
    if _HEVC.search(s):
        return 1.6
    for keys, eff in ((("mpeg2", "mpeg-2", "vob"), 0.5), (("mpeg1", "mpeg-1"), 0.4),
                      (("ogg", "theora"), 0.6), (("divx", "xvid", "quicktime", "cinepak"), 0.7)):
        if any(k in s for k in keys):
            return eff
    return 1.0


def quality_score(r: dict) -> float:
    """Resolution, docked when the bitrate is too low for it to look right."""
    res = r.get("resolution") or 480
    bits = r["bitrate"] * 8 * codec_efficiency(r)
    adequacy = min(1.0, bits / _GOOD_BITRATE.get(res, 2e6)) if bits else 0.6
    return _RES_POINTS.get(res, 2) - (1 - adequacy) * 1.2


def explain(r: dict) -> str:
    if not r["expected_speed"]:
        return "Nobody is sharing this right now"
    parts = [f"Starts in {_fmt_secs(r['start_secs'])}"]
    parts.append("plays smoothly" if r["smooth"] else "may pause while it catches up")
    unknown = [w for w, k in (("size", "size_unknown"), ("seeders", "seeders_unknown")) if r.get(k)]
    if unknown:
        parts.append(f"a guess: the site doesn't show {' or '.join(unknown)}")
    return " · ".join(parts)


def rank(releases: list[dict], speed: float | None, ready_bytes: int, max_res: int = 1080) -> dict:
    speed = speed or DEFAULT_SPEED
    for r in releases:
        assess(r, speed, ready_bytes)
        r["why"] = explain(r)
        if r["junk"]:
            r["why"] = "A sample or a recording made in a cinema, not a proper copy"
        r["quality"] = res_label(r.get("resolution"))
    # Versions far shorter than the longest are trailers or excerpts.
    singles = [r for r in releases if not r.get("collection")]
    longest = max((r.get("duration") or 0) for r in singles) if singles else 0
    for r in singles:
        if longest and r.get("duration") and r["duration"] < longest * 0.6:
            r["junk"] = True
            r["why"] = "Looks like a clip, not the full thing"
    usable = [r for r in releases if r["expected_speed"] and not r["junk"]]
    res = lambda r: r.get("resolution") or 400  # noqa: E731  unknown ~ SD
    capped = [r for r in usable if res(r) <= max_res] or usable

    def pick_best(pool):
        # Highest quality; among near-equals, the smaller download.
        top = max(r["score"] for r in pool)
        return min((r for r in pool if r["score"] >= top - 0.35), key=lambda r: (r["size"] or 0, r["start_secs"]))

    rec = None
    smooth = [r for r in capped if r["smooth"]]
    if smooth:
        rec = pick_best(smooth)
    elif capped:
        rec = min(capped, key=lambda r: r["start_secs"])

    faster = min(usable, key=lambda r: (r["start_secs"], -r["score"]), default=None)
    if faster is rec or (rec and faster and faster["start_secs"] > rec["start_secs"] * 0.7):
        faster = None
    best = max(usable, key=lambda r: (r["score"], r["smooth"]), default=None)
    if best is rec or (rec and best and best["score"] <= rec["score"] + 0.3):
        best = None

    for r, tag in ((rec, "recommended"), (faster, "faster"), (best, "best")):
        if r:
            r["tag"] = tag
    order = sorted(releases, key=lambda r: (
        {"recommended": 0, "faster": 1, "best": 2}.get(r.get("tag"), 3),
        r["junk"], not r["expected_speed"], not r["smooth"], -r["score"], r["start_secs"]))
    return {"releases": order, "speed": speed}

