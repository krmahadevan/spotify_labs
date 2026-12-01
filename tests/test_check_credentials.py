"""Tests for the check-credentials mode."""

import json
import time

import pytest
import requests
from spotipy.cache_handler import MemoryCacheHandler
from spotipy.exceptions import SpotifyException, SpotifyOauthError

from liked_splitter import cli, spotify_client
from liked_splitter.settings import load_settings
from liked_splitter.spotify_client import (
    SCOPES, CredentialChecker, LoginCheck, SetupError, missing_scopes,
)


class TestMissingScopesRejects:
    """missing_scopes must report every scope the token lacks."""

    def test_no_scope_field(self):
        assert missing_scopes(None) == sorted(SCOPES.split())

    def test_empty_scope(self):
        assert missing_scopes("") == sorted(SCOPES.split())

    def test_longer_name_does_not_count(self):
        granted = "user-library-read-extra playlist-read-private playlist-modify-private"
        assert missing_scopes(granted) == ["user-library-read"]

    def test_one_missing(self):
        assert missing_scopes("user-library-read playlist-read-private") == ["playlist-modify-private"]


class TestMissingScopesAccepts:
    def test_exact_scopes(self):
        assert missing_scopes(SCOPES) == []

    def test_extra_scopes_and_other_order(self):
        granted = "playlist-modify-private user-read-email user-library-read playlist-read-private"
        assert missing_scopes(granted) == []


class FakeChecker:
    """Stands in for CredentialChecker. Raises or returns what the test sets."""

    def __init__(self, keys_error=None, login=None, login_error=None):
        self.keys_error = keys_error
        self.login = login or LoginCheck(status="missing")
        self.login_error = login_error
        self.login_checked = False

    def app_keys(self):
        if self.keys_error:
            raise self.keys_error

    def saved_login(self):
        self.login_checked = True
        if self.login_error:
            raise self.login_error
        return self.login


def run(checker):
    lines = []
    status = cli.run_check_credentials(checker, out=lines.append)
    return status, lines


class TestRunCheckCredentialsFails:
    def test_rejected_keys(self):
        checker = FakeChecker(keys_error=SpotifyOauthError(
            "x", error="invalid_client", error_description="Invalid client secret"))
        status, lines = run(checker)
        assert status == 1
        assert any("rejected" in line and "Invalid client secret" in line for line in lines)
        assert not checker.login_checked

    def test_missing_keys(self):
        status, lines = run(FakeChecker(keys_error=SetupError("Set CLIENT_ID and CLIENT_SECRET in .env")))
        assert status == 1
        assert any("CLIENT_ID" in line for line in lines)

    def test_no_network_while_checking_keys(self):
        status, lines = run(FakeChecker(keys_error=requests.ConnectionError("no route")))
        assert status == 1
        assert any("could not reach Spotify" in line for line in lines)

    def test_no_network_while_checking_login(self):
        status, lines = run(FakeChecker(login_error=requests.ConnectionError("no route")))
        assert status == 1
        assert any("could not reach Spotify" in line for line in lines)

    def test_broken_saved_login(self):
        status, lines = run(FakeChecker(login=LoginCheck(status="failed", detail="Spotify refused the token.")))
        assert status == 1
        assert any("Spotify refused the token." in line for line in lines)
        assert any(".spotify_token_cache" in line for line in lines)


class TestRunCheckCredentialsPasses:
    def test_keys_ok_and_no_saved_login(self):
        status, lines = run(FakeChecker())
        assert status == 0
        assert any("accepted" in line for line in lines)
        assert any("opens a browser" in line for line in lines)

    def test_keys_ok_and_saved_login_ok(self):
        login = LoginCheck(status="ok", user_id="u123", display_name="Sam")
        status, lines = run(FakeChecker(login=login))
        assert status == 0
        assert any("Sam" in line and "u123" in line for line in lines)

    def test_says_the_redirect_uri_is_not_checked(self):
        _, lines = run(FakeChecker())
        assert any("REDIRECT_URI" in line for line in lines)


def checker_for(tmp_path, monkeypatch, env_text="CLIENT_ID = abc\nCLIENT_SECRET = xyz\n"):
    for key in ("CLIENT_ID", "CLIENT_SECRET", "REDIRECT_URI"):
        monkeypatch.delenv(key, raising=False)
    env = tmp_path / ".env"
    env.write_text(env_text, encoding="utf-8")
    return CredentialChecker(load_settings(env), cache_path=tmp_path / "token_cache")


def write_token(tmp_path, **token):
    (tmp_path / "token_cache").write_text(json.dumps(token), encoding="utf-8")


class FakeSpotify:
    """Records the access token and answers GET /me."""

    me_result = {"id": "u123", "display_name": "Sam"}
    me_error = None

    def __init__(self, auth=None, auth_manager=None):
        FakeSpotify.used_token = auth

    def me(self):
        if FakeSpotify.me_error:
            raise FakeSpotify.me_error
        return FakeSpotify.me_result


@pytest.fixture
def fake_spotify(monkeypatch):
    FakeSpotify.me_error = None
    FakeSpotify.used_token = None
    monkeypatch.setattr(spotify_client.spotipy, "Spotify", FakeSpotify)
    return FakeSpotify


class TestAppKeys:
    def test_rejects_missing_secret(self, tmp_path, monkeypatch):
        checker = checker_for(tmp_path, monkeypatch, "CLIENT_ID = abc\n")
        with pytest.raises(SetupError):
            checker.app_keys()

    def test_uses_a_memory_cache_and_the_keys(self, tmp_path, monkeypatch):
        seen = {}

        class RecordingCredentials:
            def __init__(self, client_id, client_secret, cache_handler):
                seen.update(client_id=client_id, client_secret=client_secret, cache_handler=cache_handler)

            def get_access_token(self, as_dict):
                return "token"

        monkeypatch.setattr(spotify_client, "SpotifyClientCredentials", RecordingCredentials)
        checker_for(tmp_path, monkeypatch).app_keys()
        assert seen["client_id"] == "abc" and seen["client_secret"] == "xyz"
        assert isinstance(seen["cache_handler"], MemoryCacheHandler)


class TestSavedLogin:
    def test_no_cache_file(self, tmp_path, monkeypatch, fake_spotify):
        assert checker_for(tmp_path, monkeypatch).saved_login().status == "missing"

    def test_broken_cache_file(self, tmp_path, monkeypatch, fake_spotify):
        (tmp_path / "token_cache").write_text("not json", encoding="utf-8")
        result = checker_for(tmp_path, monkeypatch).saved_login()
        assert result.status == "failed"

    def test_token_without_a_needed_scope(self, tmp_path, monkeypatch, fake_spotify):
        write_token(tmp_path, access_token="a", refresh_token="r", scope="user-library-read",
                    expires_at=int(time.time()) + 3600)
        result = checker_for(tmp_path, monkeypatch).saved_login()
        assert result.status == "failed"
        assert result.missing_scopes == ["playlist-modify-private", "playlist-read-private"]
        assert fake_spotify.used_token is None

    def test_expired_token_without_refresh_token(self, tmp_path, monkeypatch, fake_spotify):
        write_token(tmp_path, access_token="a", scope=SCOPES, expires_at=0)
        result = checker_for(tmp_path, monkeypatch).saved_login()
        assert result.status == "failed"

    def test_refresh_refused(self, tmp_path, monkeypatch, fake_spotify):
        write_token(tmp_path, access_token="a", refresh_token="r", scope=SCOPES, expires_at=0)

        def refuse(self, refresh_token):
            raise SpotifyOauthError("x", error="invalid_grant", error_description="Refresh token revoked")

        monkeypatch.setattr(spotify_client.SpotifyOAuth, "refresh_access_token", refuse)
        result = checker_for(tmp_path, monkeypatch).saved_login()
        assert result.status == "failed"
        assert "Refresh token revoked" in result.detail

    def test_me_refused(self, tmp_path, monkeypatch, fake_spotify):
        write_token(tmp_path, access_token="a", refresh_token="r", scope=SCOPES,
                    expires_at=int(time.time()) + 3600)
        fake_spotify.me_error = SpotifyException(403, -1, "User not registered in the Developer Dashboard")
        result = checker_for(tmp_path, monkeypatch).saved_login()
        assert result.status == "failed"
        assert "403" in result.detail and "Developer Dashboard" in result.detail

    def test_expired_token_is_refreshed_then_used(self, tmp_path, monkeypatch, fake_spotify):
        write_token(tmp_path, access_token="old", refresh_token="r", scope=SCOPES, expires_at=0)

        def refresh(self, refresh_token):
            assert refresh_token == "r"
            return {"access_token": "new", "refresh_token": "r", "scope": SCOPES,
                    "expires_at": int(time.time()) + 3600}

        monkeypatch.setattr(spotify_client.SpotifyOAuth, "refresh_access_token", refresh)
        result = checker_for(tmp_path, monkeypatch).saved_login()
        assert result.status == "ok"
        assert fake_spotify.used_token == "new"

    def test_valid_token(self, tmp_path, monkeypatch, fake_spotify):
        write_token(tmp_path, access_token="a", refresh_token="r", scope=SCOPES,
                    expires_at=int(time.time()) + 3600)
        result = checker_for(tmp_path, monkeypatch).saved_login()
        assert (result.status, result.user_id, result.display_name) == ("ok", "u123", "Sam")
        assert fake_spotify.used_token == "a"


class TestMain:
    def test_check_credentials_prints_no_state_file_lines(self, tmp_path, capsys):
        status = cli.main(["check-credentials"], checker_factory=lambda found: FakeChecker(),
                          env_file=tmp_path / "none.env")
        out = capsys.readouterr().out
        assert status == 0
        assert "State file" not in out and "accepted" in out

    def test_check_credentials_returns_failure(self, tmp_path):
        checker = FakeChecker(keys_error=SpotifyOauthError("x", error="invalid_client"))
        status = cli.main(["check-credentials"], checker_factory=lambda found: checker,
                          env_file=tmp_path / "none.env")
        assert status == 1
