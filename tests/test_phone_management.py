"""Things you can now do from the phone instead of the PC: playback
preferences, and managing Jackett's sites.

The Jackett tests run against a stand-in written from Jackett's dashboard
API as documented; they check CouchCast's side of the conversation, not
Jackett itself."""

import asyncio
import json

import httpx
import pytest

from couchcast.jackett import Jackett, JackettError
from couchcast.player import DEFAULT_PREFS, Player, clean_prefs, lang_codes, wanted_subtitle


# ------------------------------------------------------------------ playback preferences
def test_unknown_preferences_fall_back_to_defaults():
    assert clean_prefs(None) == DEFAULT_PREFS
    assert clean_prefs({"audio": "xx", "sub_mode": "sometimes", "sub_size": "large", "junk": 1}) == \
        {**DEFAULT_PREFS, "sub_size": "large"}


def test_player_starts_with_the_chosen_languages_and_size():
    args = Player("mpv", prefs={"audio": "ja", "subs": "fr", "sub_size": "large"})._args()
    assert "--alang=ja,jpn" in args and "--slang=fr,fre,fra" in args and "--sub-scale=1.3" in args
    assert "--alang=en,eng" in Player("mpv")._args()      # unchanged for people who never open Settings


TRACKS = [
    {"id": 1, "type": "audio", "lang": "jpn", "selected": True},
    {"id": 2, "type": "audio", "lang": "eng"},
    {"id": 1, "type": "sub", "lang": "spa"},
    {"id": 2, "type": "sub", "lang": "eng"},
]


def test_subtitle_modes():
    p = dict(DEFAULT_PREFS)
    assert wanted_subtitle(TRACKS, {**p, "sub_mode": "on"}) is True          # mpv picks by language, as before
    assert wanted_subtitle(TRACKS, {**p, "sub_mode": "off"}) is None
    # Foreign audio: subtitles in your language come on...
    assert wanted_subtitle(TRACKS, {**p, "sub_mode": "foreign"}) == 2
    # ...but not when the audio is already in your language, or isn't labelled.
    english = [{**t, "selected": t["id"] == 2} if t["type"] == "audio" else t for t in TRACKS]
    assert wanted_subtitle(english, {**p, "sub_mode": "foreign"}) is None
    unlabelled = [{"id": 1, "type": "audio", "selected": True}, {"id": 1, "type": "sub", "lang": "eng"}]
    assert wanted_subtitle(unlabelled, {**p, "sub_mode": "foreign"}) is None
    assert "eng" in lang_codes("en") and "deu" in lang_codes("de")


# ------------------------------------------------------------------ Jackett's sites
class FakeJackett:
    """Enough of Jackett's dashboard API: sign-in by visiting the login page
    (unless a password is set), list, read config, add, remove."""

    def __init__(self, password=False):
        self.password = password
        self.signed_in = False
        self.sites = {
            "alpha": {"name": "Alpha", "description": "General public site", "type": "public", "language": "en-US",
                      "configured": True, "config": [{"id": "sitelink", "value": "https://alpha.example/"}]},
            "beta": {"name": "Beta Movies", "description": "Movies, public", "type": "public", "language": "en-US",
                     "configured": False, "config": [{"id": "sitelink", "value": "https://beta.example/"}]},
            "gamma": {"name": "Gamma Private", "description": "Private movies tracker", "type": "private",
                      "language": "en-US", "configured": False,
                      "config": [{"id": "username", "name": "Username", "value": ""},
                                 {"id": "password", "name": "Password", "value": ""}]},
            "delta": {"name": "Delta", "description": "Site that is down", "type": "public", "language": "fr-FR",
                      "configured": False, "config": [{"id": "sitelink", "value": "https://delta.example/"}]},
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/UI/Login":
            self.signed_in = not self.password
            return httpx.Response(200, html="<html>login</html>")
        if not self.signed_in:
            return httpx.Response(200, html="<html>login</html>")     # what a redirect to the login page ends as
        if path == "/api/v2.0/indexers" and request.method == "GET":
            want = request.url.params.get("configured")
            rows = [{"id": k, **{f: v[f] for f in ("name", "description", "type", "language", "configured")}}
                    for k, v in self.sites.items()
                    if want is None or str(v["configured"]).lower() == want]
            return httpx.Response(200, json=rows)
        parts = path.split("/")
        site = self.sites.get(parts[4]) if len(parts) > 4 else None
        if site is None:
            return httpx.Response(404)
        if path.endswith("/config") and request.method == "GET":
            return httpx.Response(200, json=site["config"])
        if path.endswith("/config") and request.method == "POST":
            assert json.loads(request.content) == site["config"]
            if parts[4] == "delta":
                return httpx.Response(400, json={"error": "Connection to the site timed out"})
            site["configured"] = True
            return httpx.Response(204)
        if request.method == "DELETE":
            site["configured"] = False
            return httpx.Response(204)
        return httpx.Response(405)


def jackett(fake):
    return Jackett("http://jackett.test", transport=httpx.MockTransport(fake))


def test_lists_sites_and_what_could_be_added():
    j = jackett(FakeJackett())
    assert [s["name"] for s in asyncio.run(j.sites())] == ["Alpha"]
    names = [s["name"] for s in asyncio.run(j.catalog())]
    assert names == ["Beta Movies", "Delta", "Gamma Private"]              # needs-an-account ones last
    assert [s["name"] for s in asyncio.run(j.catalog("movies"))] == ["Beta Movies", "Gamma Private"]


def test_add_and_remove_a_public_site():
    fake = FakeJackett()
    j = jackett(fake)
    asyncio.run(j.add("beta"))
    assert [s["name"] for s in asyncio.run(j.sites())] == ["Alpha", "Beta Movies"]
    asyncio.run(j.remove("alpha"))
    assert [s["name"] for s in asyncio.run(j.sites())] == ["Beta Movies"]


def test_sites_needing_an_account_are_not_added_from_the_phone():
    fake = FakeJackett()
    with pytest.raises(JackettError, match="needs an account"):
        asyncio.run(jackett(fake).add("gamma"))
    assert not fake.sites["gamma"]["configured"]


def test_jacketts_own_reason_is_passed_on_when_a_site_fails():
    with pytest.raises(JackettError, match="timed out"):
        asyncio.run(jackett(FakeJackett()).add("delta"))
    with pytest.raises(JackettError, match="doesn't know"):
        asyncio.run(jackett(FakeJackett()).add("nope"))


def test_a_password_protected_jackett_is_explained_not_guessed_at():
    with pytest.raises(JackettError, match="password"):
        asyncio.run(jackett(FakeJackett(password=True)).sites())


def test_no_jackett_installed():
    j = Jackett()
    j.base_url = lambda: None
    with pytest.raises(JackettError, match="isn't installed"):
        asyncio.run(j.sites())
