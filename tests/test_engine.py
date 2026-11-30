"""CouchCast's own qBittorrent profile: settings, diagnosis, carrying downloads over."""

import configparser

from couchcast import engine


def _read(path):
    ini = configparser.RawConfigParser(strict=False)
    ini.optionxform = str
    ini.read(path, encoding="utf-8")
    return ini


def test_configure_sets_credentials_where_every_version_looks(tmp_path):
    # qBittorrent 4.6.1+ refuses to start its Web UI without credentials, and
    # 5.x reads them from [WebUI] where 4.x read [Preferences].
    path = tmp_path / "qBittorrent.ini"
    engine.configure(path, 18765, tmp_path / "videos")
    ini = _read(path)
    assert ini.get("LegalNotice", "Accepted") == "true"
    for section, prefix in (("WebUI", ""), ("Preferences", "WebUI\\")):
        assert ini.get(section, prefix + "Enabled") == "true"
        assert ini.get(section, prefix + "Port") == "18765"
        assert ini.get(section, prefix + "Address") == "127.0.0.1"
        assert ini.get(section, prefix + "Username")
        assert ini.get(section, prefix + "Password_PBKDF2").startswith('"@ByteArray(')
    assert "\\" not in ini.get("BitTorrent", "Session\\DefaultSavePath")
    assert engine.webui_ready(path)


def test_configure_keeps_what_is_already_there(tmp_path):
    path = tmp_path / "qBittorrent.ini"
    path.write_text("[Preferences]\nConnection\\PortRangeMin=1234\n"
                    "WebUI\\Username=me\nWebUI\\Password_PBKDF2=\"@ByteArray(a:b)\"\n", encoding="utf-8")
    engine.configure(path, 8080)
    first = path.read_text(encoding="utf-8")
    ini = _read(path)
    assert ini.get("Preferences", "Connection\\PortRangeMin") == "1234"
    assert ini.get("WebUI", "Username") == "me"
    assert ini.get("WebUI", "Password_PBKDF2") == '"@ByteArray(a:b)"'
    engine.configure(path, 8080)  # running it again changes nothing
    assert path.read_text(encoding="utf-8") == first


def test_webui_not_ready_without_credentials(tmp_path):
    path = tmp_path / "qBittorrent.ini"
    assert not engine.webui_ready(path)
    path.write_text("[Preferences]\nWebUI\\Enabled=true\n", encoding="utf-8")
    assert not engine.webui_ready(path)


def test_reads_the_reason_from_qbittorrents_log(tmp_path):
    log = tmp_path / "qbittorrent.log"
    log.write_text("(N) 2026-01-01T10:00:00 - qBittorrent v5.3.1 started. Process ID: 1\n"
                   "(N) 2026-01-01T10:00:01 - WebUI: Now listening on IP: 127.0.0.1, port: 8080\n"
                   "(N) 2026-01-02T10:00:00 - qBittorrent v5.3.1 started. Process ID: 2\n"
                   "(C) 2026-01-02T10:00:01 - WebUI: Credentials are not set\n", encoding="utf-8")
    assert engine.why_webui_is_down(log) == "its Web UI has no login set up"
    log.write_text("(N) 2026-01-02T10:00:00 - qBittorrent v5.3.1 started. Process ID: 2\n"
                   "(N) 2026-01-02T10:00:01 - WebUI: Now listening on IP: 127.0.0.1, port: 8080\n", encoding="utf-8")
    assert engine.why_webui_is_down(log) is None
    assert engine.why_webui_is_down(tmp_path / "missing.log") is None


def _resume(tags: list[str]) -> bytes:
    body = b"".join(b"%d:%s" % (len(t), t.encode()) for t in tags)
    return b"d8:qBt-name4:Test8:qBt-tagsl" + body + b"e9:save_path3:C:/e"


def test_only_couchcast_downloads_are_carried_over(tmp_path):
    old = tmp_path / "old"
    old.mkdir()
    for name, tags in (("a" * 40, ["couchcast"]), ("b" * 40, ["mine"]), ("c" * 40, []),
                       ("d" * 40, ["other", "couchcast"]), ("e" * 40, ["couchcasting"])):
        (old / f"{name}.fastresume").write_bytes(_resume(tags))
        (old / f"{name}.torrent").write_bytes(b"d4:infod4:name1:xee")
    profile = tmp_path / "profile"
    copied = engine.adopt_downloads(profile, old)
    assert sorted(copied) == ["a" * 40, "d" * 40]
    dest = engine.backup_dir(profile)
    assert sorted(p.name for p in dest.iterdir()) == sorted(
        f"{h}.{ext}" for h in ("a" * 40, "d" * 40) for ext in ("fastresume", "torrent"))
    # The originals are left exactly as they were, and it only ever runs once.
    assert len(list(old.iterdir())) == 10
    (old / ("f" * 40 + ".fastresume")).write_bytes(_resume(["couchcast"]))
    assert engine.adopt_downloads(profile, old) == []


def test_nothing_to_carry_over_is_fine(tmp_path):
    assert engine.adopt_downloads(tmp_path / "profile", tmp_path / "nowhere") == []
    assert (tmp_path / "profile" / ".adopted").exists()
