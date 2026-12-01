"""Read the tool's settings from the .env file and the environment, and choose the state file path.

Settings:
    CLIENT_ID, CLIENT_SECRET  the Spotify app keys
    REDIRECT_URI              the login redirect URI
    STATE_FILE                the JSON state file, or a folder to hold it
    PLAYLIST_PREFIX           the start of each playlist name (default Liked-Tracks)
    PLAYLIST_FOLDER           the desktop-app folder to move new playlists into (default smartwatch)

A value in the .env file wins over an environment variable with the same name.
These names are common, so a shell variable from another tool must not replace them.
"""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

from liked_splitter.planner import DEFAULT_PREFIX

# Default files live in the project folder, so the tool works from any current folder.
PROJECT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_ENV_FILE = PROJECT_DIR / ".env"
DEFAULT_TOKEN_CACHE = PROJECT_DIR / ".spotify_token_cache"
STATE_FILE_NAME = "liked_tracks_state.json"
DEFAULT_STATE_FILE = PROJECT_DIR / STATE_FILE_NAME
DEFAULT_FOLDER = "smartwatch"


@dataclass
class Settings:
    """The values read from one .env file, with the environment as a fallback."""

    env_file: Path
    file_values: dict[str, str | None]

    def get(self, key: str) -> str | None:
        """Return the value for key from the .env file, else the environment. Empty counts as unset."""
        value = self.file_values.get(key) or os.environ.get(key)
        return value or None

    def playlist_prefix(self) -> str:
        """Return PLAYLIST_PREFIX, or Liked-Tracks when it is not set."""
        return self.get("PLAYLIST_PREFIX") or DEFAULT_PREFIX

    def playlist_folder(self) -> str:
        """Return PLAYLIST_FOLDER, or smartwatch when it is not set.

        The Spotify Web API cannot put a playlist in a folder. The tool only
        uses this name to tell the user where to move new playlists by hand.
        """
        return self.get("PLAYLIST_FOLDER") or DEFAULT_FOLDER


def load_settings(env_file: Path = DEFAULT_ENV_FILE) -> Settings:
    """Read env_file if it exists. A missing file gives settings from the environment only."""
    values = dotenv_values(env_file) if env_file.exists() else {}
    return Settings(env_file=env_file, file_values=dict(values))


def resolve_state_file(flag_value: Path | None, found: Settings) -> Path:
    """Return the state file path to use.

    The --state-file flag wins. A relative flag path is relative to the current folder.
    Next comes STATE_FILE. A relative STATE_FILE is relative to the folder of the .env file.
    Last comes the default in the project folder.
    A path to an existing folder means the default file name inside that folder.
    """
    if flag_value is not None:
        path = flag_value.expanduser()
    elif found.get("STATE_FILE"):
        path = Path(found.get("STATE_FILE")).expanduser()
        if not path.is_absolute():
            path = found.env_file.parent / path
    else:
        path = DEFAULT_STATE_FILE
    return path / STATE_FILE_NAME if path.is_dir() else path
