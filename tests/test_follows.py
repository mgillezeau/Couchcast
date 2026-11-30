"""Following a show: which episodes get fetched, and which never do."""

import asyncio
import time
from datetime import datetime, timezone
from types import SimpleNamespace

from couchcast import follows as F
from couchcast.db import DB
from couchcast.follows import Follows, air_time, matches

NOW = 1_800_000_000.0
DAY = 86400


def stamp(days_ago: float) -> str:
    return datetime.fromtimestamp(NOW - days_ago * DAY, timezone.utc).isoformat()


def test_air_time_reads_exact_stamps_and_plain_dates():
    assert air_time({"airstamp": "2026-11-20T02:00:00+00:00"}) == datetime(2026, 11, 20, 2, tzinfo=timezone.utc).timestamp()
    assert air_time({"airstamp": "2026-11-20T02:00:00Z"}) == air_time({"airstamp": "2026-11-20T02:00:00+00:00"})
    # Date only: not before the day is over everywhere.
    assert air_time({"airdate": "2026-11-20"}) > datetime(2026, 11, 21, tzinfo=timezone.utc).timestamp()
    assert air_time({}) is None and air_time({"airdate": "soon"}) is None


def test_only_that_exact_episode_of_that_show_matches():
    ok = lambda name: matches(name, "The Big Show", "big-show", 4, 3)  # noqa: E731
    assert ok("The.Big.Show.S04E03.1080p.WEB.h264-GRP")
    assert ok("The Big Show 2021 S04E03 720p HDTV x264")
    assert not ok("The.Big.Show.S04E04.1080p.WEB.h264-GRP")       # another episode
    assert not ok("The.Big.Show.S04.1080p.WEB.h264-GRP")          # a season pack
    assert not ok("The.Big.Shot.Chronicles.S04E03.1080p.WEB")     # another show
    assert not ok("The.Big.Show.2021.1080p.BluRay")               # a movie


def test_follow_fetches_recent_episodes_after_the_last_one_you_have():
    f = Follows(None)
    episodes = {
        "4x1": {"airstamp": stamp(30)}, "4x2": {"airstamp": stamp(9)},     # you have these
        "4x3": {"airstamp": stamp(2)},                                      # aired, missing -> get
        "4x4": {"airstamp": stamp(-5)},                                     # next week -> wait
        "0x1": {"airstamp": stamp(1)},                                      # a special -> never
    }
    row = {"last": [4, 2], "tried": {}}
    assert f.wanted(row, episodes, {(4, 1), (4, 2)}, NOW) == [(4, 3)]
    assert f.upcoming(row, episodes, {(4, 1), (4, 2)}, NOW)["code"] == "S04E04"


def test_follow_never_downloads_a_backlog():
    # Three seasons behind: nothing older than two weeks is fetched.
    f = Follows(None)
    episodes = {f"{s}x{e}": {"airstamp": stamp(400 - s * 100 - e)} for s in (2, 3) for e in range(1, 11)}
    episodes["4x1"] = {"airstamp": stamp(3)}
    assert f.wanted({"last": [1, 10], "tried": {}}, episodes, set(), NOW) == [(4, 1)]


def test_an_episode_is_not_fetched_twice_or_hammered():
    f = Follows(None)
    episodes = {"4x3": {"airstamp": stamp(2)}}
    assert f.wanted({"last": [4, 2], "tried": {"4x3": {"hash": "abc", "at": NOW - 99999}}}, episodes, set(), NOW) == []
    assert f.wanted({"last": [4, 2], "tried": {"4x3": {"at": NOW - 600}}}, episodes, set(), NOW) == []      # 10 min ago
    assert f.wanted({"last": [4, 2], "tried": {"4x3": {"at": NOW - 4 * 3600}}}, episodes, set(), NOW) == [(4, 3)]
    assert f.wanted({"last": [4, 2], "tried": {}}, {"4x3": {"airstamp": stamp(0.01)}}, set(), NOW) == []   # aired minutes ago


class FakeCC:
    """Just enough of CouchCast for Follows to run a check."""

    def __init__(self, tmp_path, releases, episodes):
        self.db = DB(tmp_path / "db.sqlite")
        self.added, self.toasts = [], []
        self.cfg = SimpleNamespace(ready_bytes=40_000_000, search=SimpleNamespace(max_resolution=1080))
        self.library = SimpleNamespace(error=None, torrents={})
        show = {"id": "big-show", "title": "The Big Show", "meta_key": "show:big-show",
                "episodes": [{"season": 4, "episode": 1}, {"season": 4, "episode": 2}]}
        self.catalog = SimpleNamespace(build=lambda: {"shows": [show]})
        self.show = show

        async def refresh_show(key):
            data = {"source": "tvmaze", "id": 1, "episodes": episodes}
            self.db.save_meta(key, data)
            return data

        async def search(q):
            self.query = q
            return {"sections": [{"source": "Src", "titles": [{"id": "t1"}]}], "errors": []}

        async def title(tid):
            return {"releases": [dict(r) for r in releases]}

        self.metadata = SimpleNamespace(refresh_show=refresh_show)
        self.search = SimpleNamespace(sources=["x"], search=search, title=title)

    def connection_speed(self):
        return 5_000_000

    async def add(self, link, autoplay, files, hint):
        self.added.append(link)
        h = "h" + str(len(self.added))
        self.library.torrents[h] = object()     # it's in the download list now
        return h

    def toast(self, text, play=None):
        self.toasts.append(text)

    def kick(self):
        pass


def rel(name, seeders, size, link):
    return {"name": name, "link": link, "size": size, "seeders": seeders, "peers": 0,
            "resolution": 1080 if "1080" in name else 720, "kind": "episode", "videos": 1, "source": "Src"}


def test_a_followed_show_downloads_its_new_episode(tmp_path, monkeypatch):
    monkeypatch.setattr(time, "time", lambda: NOW)
    releases = [
        rel("The.Big.Show.S04E03.1080p.WEB.h264-GRP", 120, 2_000_000_000, "magnet:good"),
        rel("The.Big.Show.S04E03.CAM.x264", 500, 700_000_000, "magnet:cam"),            # cinema recording
        rel("The.Big.Show.S04E02.1080p.WEB.h264-GRP", 300, 2_000_000_000, "magnet:old"),  # wrong episode
        rel("The.Big.Show.S04.1080p.WEB.h264-GRP", 900, 20_000_000_000, "magnet:pack"),   # whole season
    ]
    cc = FakeCC(tmp_path, releases, {"4x3": {"airstamp": stamp(2), "name": "Three"},
                                      "4x4": {"airstamp": stamp(-5), "airdate": "2027-01-20", "name": "Four"}})
    f = Follows(cc)
    f.follow(cc.show)
    assert f.is_followed("big-show")
    asyncio.run(f.tick())
    assert cc.query == "The Big Show S04E03"
    assert cc.added == ["magnet:good"]
    assert "S04E03" in cc.toasts[0]
    row = f.all()["big-show"]
    assert row["tried"]["4x3"]["hash"] == "h1"
    asyncio.run(f.tick(force=True))             # looking again doesn't download it again
    assert cc.added == ["magnet:good"]
    snap = f.snapshot({"shows": [cc.show]})[0]
    assert snap["next"]["code"] == "S04E04" and snap["getting"] == ["S04E03"]


def test_nothing_suitable_yet_is_retried_later_not_forced(tmp_path, monkeypatch):
    monkeypatch.setattr(time, "time", lambda: NOW)
    cc = FakeCC(tmp_path, [rel("The.Big.Show.S04E03.CAM.x264", 500, 700_000_000, "magnet:cam")],
                {"4x3": {"airstamp": stamp(2)}})
    f = Follows(cc)
    f.follow(cc.show)
    asyncio.run(f.tick())
    assert cc.added == []
    assert "S04E03" in f.all()["big-show"]["status"]
    monkeypatch.setattr(time, "time", lambda: NOW + F.CHECK_EVERY + 60)
    cc.search.title = lambda tid: _title_with_good()
    asyncio.run(f.tick())
    assert cc.added == ["magnet:late"]


async def _title_with_good():
    return {"releases": [rel("The.Big.Show.S04E03.720p.WEB.h264-GRP", 80, 900_000_000, "magnet:late")]}


def test_unfollow_stops_it(tmp_path, monkeypatch):
    monkeypatch.setattr(time, "time", lambda: NOW)
    cc = FakeCC(tmp_path, [rel("The.Big.Show.S04E03.1080p.WEB.h264-GRP", 120, 2e9, "magnet:good")],
                {"4x3": {"airstamp": stamp(2)}})
    f = Follows(cc)
    f.follow(cc.show)
    f.unfollow("big-show")
    asyncio.run(f.tick(force=True))
    assert cc.added == [] and not f.is_followed("big-show")
