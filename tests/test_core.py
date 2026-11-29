import base64

from couchcast.library import FileInfo, TorrentState, _layout, pretty_title
from couchcast.qbit import infohash_from_magnet

HEX = "e0245aa970f68e86f3348c017a8250bccd987296"


def test_infohash_hex_and_base32():
    assert infohash_from_magnet(f"magnet:?xt=urn:btih:{HEX.upper()}&dn=x") == HEX
    b32 = base64.b32encode(bytes.fromhex(HEX)).decode()
    assert infohash_from_magnet(f"magnet:?dn=x&xt=urn:btih:{b32}") == HEX
    assert infohash_from_magnet("https://example.com/a.torrent") is None


def test_pretty_title():
    assert pretty_title("Big.Buck.Bunny.2008.1080p.BluRay.x264.mkv") == "Big Buck Bunny (2008)"
    assert pretty_title("Some.Show.S02E05.720p.WEB.h264-GRP.mkv") == "Some Show · S02E05"
    assert pretty_title("[Group] Night of the Living Dead (1968) [1080p].mp4") == "Night of the Living Dead (1968)"


def test_layout_without_pad_files():
    files = [
        {"index": 0, "name": "a.mkv", "size": 1000, "piece_range": [0, 7]},
        {"index": 1, "name": "a.srt", "size": 50, "piece_range": [7, 8]},
        {"index": 2, "name": "b.mkv", "size": 500, "piece_range": [8, 12]},
    ]
    out = _layout(files, 128)
    assert [f.offset for f in out] == [0, 1000, 1050]
    assert [f.kind for f in out] == ["video", "sub", "video"]


def test_layout_snaps_to_piece_boundary_when_pads_hidden():
    # A 1000-byte file ends mid-piece 7; a hidden pad file pushes the next
    # file to start at piece 8 (byte 1024).
    files = [
        {"index": 0, "name": "a.mkv", "size": 1000, "piece_range": [0, 7]},
        {"index": 1, "name": "b.mkv", "size": 500, "piece_range": [8, 11]},
    ]
    assert [f.offset for f in _layout(files, 128)] == [0, 1024]


def _state(pieces, piece_size=100, progress=0.5):
    st = TorrentState("h", {"progress": progress})
    st.piece_size = piece_size
    st.pieces = pieces
    return st


def test_has_range_and_buffered():
    f = FileInfo(0, "a.mkv", 450, 0.5, offset=50, kind="video")
    st = _state([2, 2, 2, 0, 2])  # piece 3 missing
    assert st.has_range(f, 0, 249)  # bytes 50..299 -> pieces 0..2
    assert not st.has_range(f, 0, 250)  # byte 300 is in piece 3
    assert st.has_range(f, 400, 449)  # pieces 4
    assert st.buffered(f) == 250  # contiguous up to end of piece 2 (byte 300) minus offset


def test_complete_torrent_has_everything():
    f = FileInfo(0, "a.mkv", 450, 1.0, offset=0, kind="video")
    st = _state([], progress=1.0)
    assert st.has_range(f, 0, 449)
    assert st.buffered(f) == 450


def test_trusted_pieces_keep_neighbours_complete():
    # File b (pieces 3-5) was deleted; piece 3 is shared with file a and was
    # verified before deletion, so a must still count as complete.
    a = FileInfo(0, "a.mkv", 350, 0.99, offset=0, kind="video")
    st = _state([2, 2, 2, 0, 0, 0], piece_size=100, progress=0.6)
    assert not st.has_range(a, 0, 349)
    st.trusted = {3}
    assert st.has_range(a, 0, 349)
    assert st.buffered(a) == 350


def test_website_source_reads_table_rows():
    from couchcast.websource import magnets_in
    page = """<table><tr><th>Name</th><th></th><th>Size</th><th>Seeders</th></tr>
      <tr><td><a href="/t/1">Some.Film.2001.1080p</a></td><td><a href="magnet:?xt=urn:btih:abc&amp;dn=Some.Film.2001.1080p">m</a></td>
      <td>2.1 GB</td><td>340</td></tr></table>"""
    (r,) = magnets_in(page)
    assert r["name"] == "Some.Film.2001.1080p" and r["seeders"] == 340 and 2.0e9 < r["size"] < 2.4e9
    assert r["link"].startswith("magnet:?xt=urn:btih:abc&dn=")
