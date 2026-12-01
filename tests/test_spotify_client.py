"""Tests for the spotipy wrapper. A fake spotipy object stands in for the network."""

from pathlib import Path

import pytest

from liked_splitter import spotify_client
from liked_splitter.spotify_client import SetupError, SpotifyClient, make_client, entry_track_id


def track(track_id="t1", **extra):
    return {"id": track_id, "type": "track", "is_local": False, **extra}


class TestSavedTrackIdRejects:
    """entry_track_id must give None for every entry that is not a usable track."""

    def test_empty_entry(self):
        assert entry_track_id({}) is None

    def test_track_is_none(self):
        assert entry_track_id({"track": None}) is None

    def test_local_file(self):
        assert entry_track_id({"track": track("t1", is_local=True)}) is None

    def test_episode(self):
        assert entry_track_id({"track": track("e1", type="episode")}) is None

    def test_id_is_none(self):
        assert entry_track_id({"track": track(None)}) is None

    def test_id_is_empty(self):
        assert entry_track_id({"track": track("")}) is None

    def test_id_is_not_a_string(self):
        assert entry_track_id({"track": track(123)}) is None

    def test_track_is_a_boolean_with_no_item(self):
        assert entry_track_id({"track": True}) is None


class TestSavedTrackIdAccepts:
    def test_track_field(self):
        assert entry_track_id({"track": track("t1")}) == "t1"

    def test_item_field(self):
        assert entry_track_id({"item": track("t2")}) == "t2"

    def test_boolean_track_field_next_to_item(self):
        assert entry_track_id({"track": True, "item": track("t3")}) == "t3"

    def test_missing_type_counts_as_track(self):
        assert entry_track_id({"track": {"id": "t4"}}) == "t4"


class FakeSpotipy:
    """Records calls and serves pages the way spotipy does."""

    def __init__(self, liked_pages=None, playlist_pages=None):
        self.liked_pages = liked_pages or []
        self.playlist_pages = playlist_pages or []
        self.calls = []

    def _paged(self, pages, index):
        page = dict(pages[index])
        page["next"] = index + 1 if index + 1 < len(pages) else None
        page["_pages"] = pages
        return page

    def current_user_saved_tracks(self, limit):
        return self._paged(self.liked_pages, 0)

    def current_user_playlists(self, limit):
        return self._paged(self.playlist_pages, 0)

    def next(self, page):
        return self._paged(page["_pages"], page["next"])

    def playlist_add_items(self, playlist_id, items):
        self.calls.append(("add", playlist_id, list(items)))

    def playlist_remove_all_occurrences_of_items(self, playlist_id, items):
        self.calls.append(("remove", playlist_id, list(items)))


class TestSpotifyClient:
    def test_liked_track_ids_reads_every_page_and_counts_skips(self):
        fake = FakeSpotipy(liked_pages=[
            {"items": [{"track": track("a")}, {"track": track("x", is_local=True)}]},
            {"items": [{"track": track("b")}]},
        ])
        assert SpotifyClient(fake).liked_track_ids() == (["a", "b"], 1)

    def test_my_playlists_reads_every_page_and_skips_null_entries(self):
        fake = FakeSpotipy(playlist_pages=[
            {"items": [{"id": "p1", "name": "One", "owner": {"id": "me"}}, None]},
            {"items": [{"id": "p2", "name": "Two", "owner": {"id": "friend"}}]},
        ])
        assert SpotifyClient(fake).my_playlists() == [
            {"id": "p1", "name": "One", "owner_id": "me"},
            {"id": "p2", "name": "Two", "owner_id": "friend"},
        ]

    def test_add_tracks_sends_at_most_100_per_request(self):
        fake = FakeSpotipy()
        tracks = [f"t{i}" for i in range(250)]
        SpotifyClient(fake).add_tracks("p", tracks)
        assert [len(c[2]) for c in fake.calls] == [100, 100, 50]
        assert [t for c in fake.calls for t in c[2]] == tracks

    def test_remove_tracks_sends_at_most_100_per_request(self):
        fake = FakeSpotipy()
        SpotifyClient(fake).remove_tracks("p", [f"t{i}" for i in range(101)])
        assert [len(c[2]) for c in fake.calls] == [100, 1]

    def test_add_no_tracks_sends_nothing(self):
        fake = FakeSpotipy()
        SpotifyClient(fake).add_tracks("p", [])
        assert fake.calls == []


class TestMakeClient:
    def test_rejects_missing_secret(self, tmp_path, monkeypatch):
        monkeypatch.delenv("CLIENT_ID", raising=False)
        monkeypatch.delenv("CLIENT_SECRET", raising=False)
        env = tmp_path / ".env"
        env.write_text("CLIENT_ID = abc\n", encoding="utf-8")
        with pytest.raises(SetupError):
            make_client(env_file=env, cache_path=tmp_path / "cache")

    def test_rejects_missing_env_file(self, tmp_path, monkeypatch):
        monkeypatch.delenv("CLIENT_ID", raising=False)
        monkeypatch.delenv("CLIENT_SECRET", raising=False)
        with pytest.raises(SetupError):
            make_client(env_file=tmp_path / "none", cache_path=tmp_path / "cache")

    def test_reads_keys_with_spaces_around_equals(self, tmp_path, monkeypatch):
        monkeypatch.delenv("CLIENT_ID", raising=False)
        monkeypatch.delenv("CLIENT_SECRET", raising=False)
        monkeypatch.delenv("REDIRECT_URI", raising=False)
        seen = {}

        class RecordingOAuth:
            def __init__(self, **kwargs):
                seen.update(kwargs)

        monkeypatch.setattr(spotify_client, "SpotifyOAuth", RecordingOAuth)
        monkeypatch.setattr(spotify_client.spotipy, "Spotify", lambda auth_manager: object())
        env = tmp_path / ".env"
        env.write_text("CLIENT_ID = abc\nCLIENT_SECRET = xyz\n", encoding="utf-8")
        make_client(env_file=env, cache_path=tmp_path / "cache")
        assert seen["client_id"] == "abc"
        assert seen["client_secret"] == "xyz"
        assert seen["redirect_uri"] == spotify_client.DEFAULT_REDIRECT_URI
        assert seen["scope"] == spotify_client.SCOPES


class TestMakeClientReviewFindings:
    """Cases from the code review. Each one failed before its fix."""

    def test_env_file_wins_over_shell_variables(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CLIENT_ID", "from-shell")
        monkeypatch.setenv("CLIENT_SECRET", "from-shell")
        seen = {}

        class RecordingOAuth:
            def __init__(self, **kwargs):
                seen.update(kwargs)

        monkeypatch.setattr(spotify_client, "SpotifyOAuth", RecordingOAuth)
        monkeypatch.setattr(spotify_client.spotipy, "Spotify", lambda auth_manager: object())
        env = tmp_path / ".env"
        env.write_text("CLIENT_ID = abc\nCLIENT_SECRET = xyz\n", encoding="utf-8")
        make_client(env_file=env, cache_path=tmp_path / "cache")
        assert seen["client_id"] == "abc"
        assert seen["client_secret"] == "xyz"

    def test_default_paths_do_not_depend_on_the_current_folder(self, tmp_path, monkeypatch):
        from liked_splitter import cli
        monkeypatch.chdir(tmp_path)
        project = Path(spotify_client.__file__).resolve().parent.parent
        from liked_splitter import settings
        assert spotify_client.DEFAULT_ENV_FILE == project / ".env"
        assert spotify_client.DEFAULT_TOKEN_CACHE == project / ".spotify_token_cache"
        assert settings.DEFAULT_STATE_FILE == project / "liked_tracks_state.json"


class FakeSpotipyWithPlaylists(FakeSpotipy):
    def __init__(self, item_pages):
        super().__init__()
        self.item_pages = item_pages
        self.asked = []

    def playlist_items(self, playlist_id, limit, additional_types):
        self.asked.append(playlist_id)
        return self._paged(self.item_pages[playlist_id], 0)


class TestPlaylistTrackIds:
    def test_reads_every_page_and_skips_unusable_entries(self):
        fake = FakeSpotipyWithPlaylists({"p1": [
            {"items": [{"track": True, "item": track("a")}, {"item": track("e", type="episode")}]},
            {"items": [{"item": track("b")}, {"item": None}, None]},
        ]})
        assert SpotifyClient(fake).playlist_track_ids("p1") == (["a", "b"], 3)
        assert fake.asked == ["p1"]
