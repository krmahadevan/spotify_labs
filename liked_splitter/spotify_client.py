"""A thin wrapper over spotipy that exposes only the calls this tool needs.

Every method here uses an endpoint that still works for Development Mode
apps after the Spotify Web API changes of February 2026:

    GET    /me                          user_id, CredentialChecker.saved_login
    POST   accounts.spotify.com/api/token  CredentialChecker.app_keys
    GET    /me/tracks                   liked_track_ids
    GET    /me/playlists                my_playlists
    GET    /playlists/{id}/items        playlist_track_ids
    POST   /me/playlists                create_playlist
    POST   /playlists/{id}/items        add_tracks
    DELETE /playlists/{id}/items        remove_tracks
    DELETE /playlists/{id}/followers    delete_playlist
"""

from dataclasses import dataclass, field
from pathlib import Path

import spotipy
from spotipy.cache_handler import CacheFileHandler, MemoryCacheHandler
from spotipy.exceptions import SpotifyException, SpotifyOauthError
from spotipy.oauth2 import SpotifyClientCredentials, SpotifyOAuth

from liked_splitter.settings import DEFAULT_ENV_FILE, DEFAULT_TOKEN_CACHE, Settings, load_settings

SCOPES = "user-library-read playlist-read-private playlist-modify-private"
DEFAULT_REDIRECT_URI = "http://127.0.0.1:8888/callback"
PAGE_SIZE = 50
WRITE_BATCH_SIZE = 100
PLAYLIST_DESCRIPTION = "Part of Liked Songs. Made by liked_splitter."


class SetupError(Exception):
    """The Client ID, Client Secret or redirect URI is missing."""


def entry_track_id(entry: dict) -> str | None:
    """Return the track ID in one Liked Songs or playlist entry, or None if it has no usable track.

    The entry holds the track under 'track'. The code also accepts 'item',
    because Spotify renamed that field for playlist items in February 2026.
    Local files, podcast episodes and tracks with no ID give None.
    """
    candidates = [entry.get("track"), entry.get("item")]
    track = next((c for c in candidates if isinstance(c, dict)), None)
    if track is None or track.get("is_local"):
        return None
    if track.get("type", "track") != "track":
        return None
    track_id = track.get("id")
    return track_id if isinstance(track_id, str) and track_id else None


class SpotifyClient:
    """The Spotify calls this tool makes, in the shapes the rest of the code uses."""

    def __init__(self, sp: spotipy.Spotify):
        self._sp = sp

    def user_id(self) -> str:
        """Return the Spotify user ID of the signed-in user."""
        return self._sp.me()["id"]

    def liked_track_ids(self) -> tuple[list[str], int]:
        """Return the Liked Songs track IDs, newest like first, and the count of skipped entries."""
        track_ids: list[str] = []
        skipped = 0
        page = self._sp.current_user_saved_tracks(limit=PAGE_SIZE)
        while page:
            for entry in page["items"]:
                track_id = entry_track_id(entry)
                if track_id is None:
                    skipped += 1
                else:
                    track_ids.append(track_id)
            page = self._sp.next(page) if page.get("next") else None
        return track_ids, skipped

    def my_playlists(self) -> list[dict]:
        """Return every playlist in the user's library as dicts with 'id', 'name' and 'owner_id'."""
        playlists: list[dict] = []
        page = self._sp.current_user_playlists(limit=PAGE_SIZE)
        while page:
            for item in page["items"]:
                if item:
                    playlists.append(
                        {"id": item["id"], "name": item["name"], "owner_id": item["owner"]["id"]}
                    )
            page = self._sp.next(page) if page.get("next") else None
        return playlists

    def playlist_track_ids(self, playlist_id: str) -> tuple[list[str], int]:
        """Return the track IDs in one of the user's playlists, in order, and the count of skipped entries."""
        track_ids: list[str] = []
        skipped = 0
        page = self._sp.playlist_items(playlist_id, limit=PAGE_SIZE, additional_types=("track",))
        while page:
            for entry in page["items"]:
                track_id = entry_track_id(entry) if entry else None
                if track_id is None:
                    skipped += 1
                else:
                    track_ids.append(track_id)
            page = self._sp.next(page) if page.get("next") else None
        return track_ids, skipped

    def create_playlist(self, name: str) -> str:
        """Create a private playlist for the signed-in user and return its ID."""
        created = self._sp.current_user_playlist_create(
            name, public=False, description=PLAYLIST_DESCRIPTION
        )
        return created["id"]

    def add_tracks(self, playlist_id: str, track_ids: list[str]) -> None:
        """Add the tracks to the end of the playlist, at most 100 per request."""
        for start in range(0, len(track_ids), WRITE_BATCH_SIZE):
            self._sp.playlist_add_items(playlist_id, track_ids[start:start + WRITE_BATCH_SIZE])

    def remove_tracks(self, playlist_id: str, track_ids: list[str]) -> None:
        """Remove every copy of the tracks from the playlist, at most 100 per request."""
        for start in range(0, len(track_ids), WRITE_BATCH_SIZE):
            self._sp.playlist_remove_all_occurrences_of_items(
                playlist_id, track_ids[start:start + WRITE_BATCH_SIZE]
            )

    def delete_playlist(self, playlist_id: str) -> None:
        """Remove the playlist from the user's library. Spotify has no other way to delete one."""
        self._sp.current_user_unfollow_playlist(playlist_id)


def make_client(env_file: Path = DEFAULT_ENV_FILE, cache_path: Path = DEFAULT_TOKEN_CACHE) -> SpotifyClient:
    """Build a signed-in client from CLIENT_ID, CLIENT_SECRET and REDIRECT_URI.

    The settings module explains where these values come from.
    The first run opens a browser so the user can grant access.
    Spotipy then keeps the token in cache_path for later runs.
    """
    found = load_settings(env_file)
    client_id = found.get("CLIENT_ID")
    client_secret = found.get("CLIENT_SECRET")
    if not client_id or not client_secret:
        raise SetupError(
            f"Set CLIENT_ID and CLIENT_SECRET in {env_file} or in the environment."
        )
    auth = SpotifyOAuth(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=found.get("REDIRECT_URI") or DEFAULT_REDIRECT_URI,
        scope=SCOPES,
        cache_handler=spotipy.cache_handler.CacheFileHandler(cache_path=str(cache_path)),
    )
    return SpotifyClient(spotipy.Spotify(auth_manager=auth))


def missing_scopes(granted: str | None) -> list[str]:
    """Return the scopes this tool needs that the granted scope string lacks, sorted."""
    return sorted(set(SCOPES.split()) - set((granted or "").split()))


@dataclass
class LoginCheck:
    """The result of testing the saved login token.

    status is 'missing' when no token is saved, 'ok' when Spotify accepts it,
    and 'failed' when it does not work. detail says why it failed.
    """

    status: str
    detail: str = ""
    user_id: str | None = None
    display_name: str | None = None
    missing_scopes: list[str] = field(default_factory=list)


class CredentialChecker:
    """Tests the app keys and the saved login token. It never opens a browser."""

    def __init__(self, found: Settings, cache_path: Path = DEFAULT_TOKEN_CACHE):
        self._found = found
        self._cache_path = cache_path

    def _keys(self) -> tuple[str, str]:
        client_id = self._found.get("CLIENT_ID")
        client_secret = self._found.get("CLIENT_SECRET")
        if not client_id or not client_secret:
            raise SetupError(f"Set CLIENT_ID and CLIENT_SECRET in {self._found.env_file}.")
        return client_id, client_secret

    def app_keys(self) -> None:
        """Ask Spotify for an app-only token. Raise SpotifyOauthError if Spotify rejects the keys.

        The token stays in memory, so this check writes no file.
        """
        client_id, client_secret = self._keys()
        SpotifyClientCredentials(
            client_id=client_id, client_secret=client_secret, cache_handler=MemoryCacheHandler()
        ).get_access_token(as_dict=False)

    def saved_login(self) -> LoginCheck:
        """Test the token that an earlier browser login saved, and name its user."""
        if not self._cache_path.exists():
            return LoginCheck(status="missing")
        handler = CacheFileHandler(cache_path=str(self._cache_path))
        token = handler.get_cached_token()
        if not isinstance(token, dict) or "access_token" not in token:
            return LoginCheck(status="failed", detail=f"{self._cache_path} is empty or broken.")
        lacking = missing_scopes(token.get("scope"))
        if lacking:
            return LoginCheck(status="failed", missing_scopes=lacking,
                              detail=f"The saved login lacks these permissions: {', '.join(lacking)}.")
        client_id, client_secret = self._keys()
        auth = SpotifyOAuth(
            client_id=client_id,
            client_secret=client_secret,
            redirect_uri=self._found.get("REDIRECT_URI") or DEFAULT_REDIRECT_URI,
            scope=SCOPES,
            cache_handler=handler,
            open_browser=False,
        )
        try:
            if auth.is_token_expired(token):
                if not token.get("refresh_token"):
                    return LoginCheck(status="failed", detail="The saved login has expired and cannot be renewed.")
                token = auth.refresh_access_token(token["refresh_token"])
            me = spotipy.Spotify(auth=token["access_token"]).me()
        except SpotifyOauthError as error:
            return LoginCheck(status="failed",
                              detail=f"Spotify refused to renew the login: {error.error}: {error.error_description}")
        except SpotifyException as error:
            return LoginCheck(status="failed", detail=f"Spotify returned {error.http_status}: {error.msg}")
        return LoginCheck(status="ok", user_id=me["id"], display_name=me.get("display_name"))
