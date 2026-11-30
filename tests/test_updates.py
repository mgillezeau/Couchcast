"""Version checks and the decision to update by itself."""

import json

from couchcast.db import DB
from couchcast.updates import Updates, current_version, install_home, parse_version


def test_versions_compare_as_numbers_not_text():
    assert parse_version("v1.10.0") > parse_version("1.9.3")
    assert parse_version("1.0.0") == parse_version("v1.0.0")
    assert parse_version("2.0") > parse_version("1.99.99")
    assert parse_version("1.2.0-beta") == parse_version("1.2.0")
    assert parse_version(None) < parse_version("0.0.1")
    assert parse_version("nonsense") < parse_version("0.0.1")


def test_the_repo_has_a_version():
    assert parse_version(current_version()) > (0,)


def _updates(tmp_path, current="1.0.0", latest=None, installed=True):
    root = tmp_path / "CouchCast" / "app"
    root.mkdir(parents=True)
    (root / "VERSION").write_text(current + "\n", encoding="utf-8")
    u = Updates(DB(tmp_path / "db.sqlite"), root=root)
    u.home = root.parent if installed else None
    if latest:
        u.db.set_setting("update_latest", {"version": latest, "at": 0})
    return u


def test_a_developer_checkout_never_updates_itself(tmp_path):
    assert install_home(tmp_path) is None
    u = _updates(tmp_path, latest="2.0.0", installed=False)
    assert u.available() and not u.can_apply()
    assert not u.should_auto_apply(idle_seconds=10 ** 6)


def test_updates_itself_only_when_idle_and_newer(tmp_path):
    u = _updates(tmp_path, latest="1.1.0")
    assert u.available()
    assert not u.should_auto_apply(idle_seconds=60)          # something was on a minute ago
    assert u.should_auto_apply(idle_seconds=3600)
    u.auto = False
    assert not u.should_auto_apply(idle_seconds=3600)


def test_same_or_older_release_is_not_an_update(tmp_path):
    assert not _updates(tmp_path / "a", current="1.1.0", latest="1.1.0").available()
    assert not _updates(tmp_path / "b", current="1.2.0", latest="1.1.9").available()
    assert not _updates(tmp_path / "c").available()          # never checked


def test_a_release_that_was_rolled_back_is_not_retried(tmp_path):
    u = _updates(tmp_path, latest="1.1.0")
    (u.home / "update-status.json").write_text(json.dumps(
        {"ok": False, "rolled_back": True, "failed": "1.1.0", "version": "1.0.0"}), encoding="utf-8")
    assert not u.should_auto_apply(idle_seconds=3600)
    assert u.state()["rolled_back"] == "1.1.0"
    assert u.problem()["id"] == "update"
    u.db.set_setting("update_latest", {"version": "1.1.1", "at": 0})   # a fixed release comes out
    assert u.should_auto_apply(idle_seconds=3600)


def test_a_good_update_leaves_nothing_to_report(tmp_path):
    u = _updates(tmp_path, current="1.1.0", latest="1.1.0")
    (u.home / "update-status.json").write_text(json.dumps({"ok": True, "version": "1.1.0"}), encoding="utf-8")
    assert u.problem() is None and u.state()["rolled_back"] is None
