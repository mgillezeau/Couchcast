from pathlib import Path

import pytest

from couchcast.catalog import Catalog
from couchcast.db import DB
from couchcast.library import FileInfo, Library, TorrentState
from couchcast.media import key, parse
from couchcast.metadata import similar


@pytest.mark.parametrize("path,torrent,n,expected", [
    ("The.Twilight.Zone.1959.S02E03.Nick.of.Time.720p.mkv", "x", 1,
     {"show": "The Twilight Zone", "year": 1959, "season": 2, "episode": 3}),
    ("Breaking Bad Season 1/Breaking Bad - 1x02 - Cats in the Bag.avi", "Breaking Bad Season 1", 7,
     {"show": "Breaking Bad", "season": 1, "episode": 2}),
    ("Some Show (2019)/Season 2/03 - The Third One.mkv", "Some Show (2019)", 10,
     {"show": "Some Show", "year": 2019, "season": 2, "episode": 3}),
    ("Show.Name.S03.1080p.WEB/Episode 4.mkv", "Show.Name.S03.1080p.WEB", 8,
     {"show": "Show Name", "season": 3, "episode": 4}),
    ("[SubsPlease] Frieren - 05 (1080p) [ABCD1234].mkv", "[SubsPlease] Frieren", 28,
     {"show": "Frieren", "season": 1, "episode": 5}),
])
def test_parse_episodes(path, torrent, n, expected):
    got = parse(path, torrent, n)
    assert got["type"] == "episode"
    for k, v in expected.items():
        assert got[k] == v, (k, got)


@pytest.mark.parametrize("path,torrent,title,year", [
    ("Night.of.the.Living.Dead.1968.1080p.BluRay.x264.mkv", "Night.of.the.Living.Dead.1968.1080p.BluRay.x264.mkv",
     "Night of the Living Dead", 1968),
    ("Big Buck Bunny (2008)/movie.mp4", "Big Buck Bunny (2008)", "Big Buck Bunny", 2008),
    ("2001.A.Space.Odyssey.1968.REMASTERED.2160p.mkv", "x", "2001 A Space Odyssey", 1968),
])
def test_parse_movies(path, torrent, title, year):
    assert parse(path, torrent, 1) == {"type": "movie", "title": title, "year": year}


def test_show_key_ignores_year_and_leading_the():
    assert key("The Twilight Zone") == key("Twilight Zone")


@pytest.mark.parametrize("a,b,ok", [
    ("Test Show", "Best Shot", False),
    ("The Twilight Zone", "Twilight Zone", True),
    ("Marvels Agents of SHIELD", "Marvel's Agents of S.H.I.E.L.D.", True),
    ("House MD", "House", True),
    ("Dark", "Dark Matter", False),
])
def test_metadata_match_check(a, b, ok):
    assert similar(a, b) is ok


# --- catalog: grouping across torrents and "what's next" ------------------------

def _torrent(h, name, files):
    st = TorrentState(h, {"name": name, "progress": 1.0})
    st.piece_size = 16
    off = 0
    for i, fname in enumerate(files):
        st.files.append(FileInfo(i, fname, 100, 1.0, off, "video"))
        off += 100
    return st


@pytest.fixture
def cat(tmp_path: Path):
    db = DB(tmp_path / "t.db")
    lib = Library(qbit=None, db=db, download_dir=tmp_path, ready_bytes=10)
    pack = _torrent("a" * 40, "The.Twilight.Zone.S01", [
        "TZ/The.Twilight.Zone.S01E01.mkv", "TZ/The.Twilight.Zone.S01E02.mkv", "TZ/The.Twilight.Zone.S01E03.mkv"])
    single = _torrent("b" * 40, "The.Twilight.Zone.S02E01.mkv", ["The.Twilight.Zone.S02E01.mkv"])
    lib.torrents = {pack.hash: pack, single.hash: single}
    for h in lib.torrents:
        db.add_item(h, h, autoplay=False)
    return Catalog(lib), db


def _show(c):
    (show,) = c.build()["shows"]
    return show


def test_episodes_from_two_torrents_form_one_show(cat):
    c, _ = cat
    s = _show(c)
    assert s["seasons"] == [1, 2]
    assert [e["code"] for e in s["episodes"]] == ["S01E01", "S01E02", "S01E03", "S02E01"]
    assert s["next"]["code"] == "S01E01" and s["unwatched"] == 4


def test_next_resumes_unfinished_episode_even_if_barely_started(cat):
    c, db = cat
    db.save_progress("a" * 40, 0, 1500, 1500, watched=True)
    db.save_progress("a" * 40, 1, 8, 1500)  # stopped after 8 seconds
    assert _show(c)["next"]["code"] == "S01E02"


def test_next_moves_on_after_finishing_and_crosses_torrents(cat):
    c, db = cat
    for i in range(3):
        db.save_progress("a" * 40, i, 1500, 1500, watched=True)
    s = _show(c)
    assert s["next"]["code"] == "S02E01" and s["unwatched"] == 1
    assert c.locate("a" * 40, 2)["next"] == ("b" * 40, 0)  # autoplay continues into the other torrent


def test_everything_watched_means_no_next(cat):
    c, db = cat
    for h, n in (("a" * 40, 3), ("b" * 40, 1)):
        for i in range(n):
            db.save_progress(h, i, 1500, 1500, watched=True)
    assert _show(c)["next"] is None


# --- direct downloads & ranking ---------------------------------------------------

from couchcast.httpdl import Ranges  # noqa: E402
from couchcast.ranking import rank  # noqa: E402
from couchcast.search import classify  # noqa: E402
from couchcast.torrentfile import infohash_v1  # noqa: E402


def test_ranges_merge_and_gaps():
    r = Ranges()
    r.add(0, 100)
    r.add(200, 300)
    r.add(90, 210)
    assert r.spans == [[0, 300]]
    r.add(500, 600)
    assert r.first_gap(0, 1000) == (300, 500)
    assert r.first_gap(550, 1000) == (600, 1000)
    assert r.covers(10, 290) and not r.covers(250, 550)
    assert r.contiguous_from(0) == 300


def test_infohash_of_minimal_torrent():
    import hashlib
    info = b"d6:lengthi5e4:name1:a12:piece lengthi16384e6:pieces20:" + b"x" * 20 + b"e"
    data = b"d8:announce3:foo4:info" + info + b"e"
    assert infohash_v1(data) == hashlib.sha1(info).hexdigest()


def test_release_names_group_into_titles():
    assert classify("Severance.S01.1080p.WEB-DL") == ("episode", "Severance · Season 1", None, True)
    assert classify("Severance.S01E03.1080p.WEB")[1] == "Severance · S01E03"
    assert classify("Big.Buck.Bunny.2008.2160p.x265")[:3] == ("movie", "Big Buck Bunny", 2008)


def _rel(name, res, size_gb, seeds, dur=6000):
    return {"name": name, "resolution": res, "size": int(size_gb * 1e9), "seeders": seeds,
            "duration": dur, "kind": "movie"}


def test_recommendation_balances_quality_size_and_seeds():
    rels = [
        _rel("Film.2160p.REMUX", 2160, 60, 40),
        _rel("Film.1080p.x264", 1080, 9, 300),
        _rel("Film.1080p.x265", 1080, 3, 200),
        _rel("Film.720p.x264", 720, 1.2, 900),
        _rel("Film.1080p.x264.dead", 1080, 4, 0),
        _rel("Film.HDCAM", 1080, 2, 2000),
    ]
    out = {r["name"]: r for r in rank(rels, speed=5e6, ready_bytes=40_000_000)["releases"]}
    assert out["Film.1080p.x265"].get("tag") == "recommended"  # same quality as the 9 GB one, a third the size
    assert out["Film.2160p.REMUX"].get("tag") == "best" and not out["Film.2160p.REMUX"]["smooth"]
    assert "tag" not in out["Film.HDCAM"] and out["Film.HDCAM"]["junk"]
    assert out["Film.1080p.x264.dead"]["why"] == "Nobody is sharing this right now"


def test_clips_are_not_recommended():
    rels = [_rel("Full film", 480, 0.6, None, 5500), _rel("Trailer", 720, 0.02, None, 120)]
    for r in rels:
        r["webseed"] = True
    out = {r["name"]: r for r in rank(rels, speed=5e6, ready_bytes=40_000_000)["releases"]}
    assert out["Full film"]["tag"] == "recommended" and out["Trailer"]["junk"]
