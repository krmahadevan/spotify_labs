"""Read and write the JSON file that records which track is in which playlist.

The file stores each playlist's track IDs. It also stores space_left for a
person to read. The loader ignores space_left and computes it again.
"""

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from liked_splitter.planner import DEFAULT_PREFIX, MAX_PER_PLAYLIST

FORMAT_VERSION = 1


class StateFileError(Exception):
    """The state file is missing, unreadable, or holds data that cannot be right."""


@dataclass
class PlaylistRecord:
    """One split playlist: its number, its Spotify ID, its name and its tracks."""

    number: int
    id: str
    name: str
    track_ids: list[str] = field(default_factory=list)


@dataclass
class SplitState:
    """Everything the state file holds."""

    playlist_prefix: str = DEFAULT_PREFIX
    max_per_playlist: int = MAX_PER_PLAYLIST
    playlists: list[PlaylistRecord] = field(default_factory=list)

    def by_number(self) -> dict[int, PlaylistRecord]:
        """Return the playlists keyed by playlist number."""
        return {p.number: p for p in self.playlists}

    def owner_of(self) -> dict[str, int]:
        """Return a map from each track ID to the number of the playlist that holds it."""
        return {t: p.number for p in self.playlists for t in p.track_ids}

    def sizes(self) -> dict[int, int]:
        """Return a map from each playlist number to its track count."""
        return {p.number: len(p.track_ids) for p in self.playlists}


def load(path: Path) -> SplitState:
    """Read the state file and check that its data is consistent."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise StateFileError(f"{path} does not exist. Run the create mode first.") from None
    except json.JSONDecodeError as error:
        raise StateFileError(f"{path} is not valid JSON: {error}") from None

    if not isinstance(raw, dict) or raw.get("version") != FORMAT_VERSION:
        raise StateFileError(f"{path} has an unknown format. Expected version {FORMAT_VERSION}.")

    try:
        playlist_prefix = _typed(raw["playlist_prefix"], str, "playlist_prefix")
        max_per_playlist = _typed(raw["max_per_playlist"], int, "max_per_playlist")
        playlists = [
            PlaylistRecord(
                number=_typed(p["number"], int, "number"),
                id=_typed(p["id"], str, "id"),
                name=_typed(p["name"], str, "name"),
                track_ids=[_typed(t, str, "track ID") for t in _typed(p["track_ids"], list, "track_ids")],
            )
            for p in _typed(raw["playlists"], list, "playlists")
        ]
    except (KeyError, TypeError) as error:
        raise StateFileError(f"{path} is missing a field or has a wrong type: {error}") from None

    state = SplitState(playlist_prefix=playlist_prefix, max_per_playlist=max_per_playlist,
                       playlists=playlists)
    _check(state, path)
    return state


def _typed(value, expected: type, what: str):
    """Return value if its type is exactly expected, so true never passes as the number 1."""
    if type(value) is not expected:
        raise TypeError(f"{what} must be {expected.__name__}, not {type(value).__name__}")
    return value


def _check(state: SplitState, path: Path) -> None:
    """Raise StateFileError if the state breaks a rule the tool depends on."""
    if not state.playlist_prefix.strip():
        raise StateFileError(f"{path}: playlist_prefix must not be empty.")
    if state.max_per_playlist < 1:
        raise StateFileError(f"{path}: max_per_playlist must be at least 1.")
    numbers = [p.number for p in state.playlists]
    if len(numbers) != len(set(numbers)):
        raise StateFileError(f"{path}: two playlists share one number.")
    if any(n < 1 for n in numbers):
        raise StateFileError(f"{path}: playlist numbers must be 1 or more.")
    ids = [p.id for p in state.playlists]
    if len(ids) != len(set(ids)):
        raise StateFileError(f"{path}: two playlists share one Spotify ID.")
    seen: set[str] = set()
    for playlist in state.playlists:
        if len(playlist.track_ids) > state.max_per_playlist:
            raise StateFileError(
                f"{path}: {playlist.name} holds {len(playlist.track_ids)} tracks. "
                f"The limit is {state.max_per_playlist}."
            )
        for track_id in playlist.track_ids:
            if track_id in seen:
                raise StateFileError(f"{path}: track {track_id} is in more than one playlist.")
            seen.add(track_id)


def save(path: Path, state: SplitState) -> None:
    """Write the state file in one step, so a crash cannot leave half a file."""
    _check(state, path)
    data = {
        "version": FORMAT_VERSION,
        "playlist_prefix": state.playlist_prefix,
        "max_per_playlist": state.max_per_playlist,
        "playlists": [
            {
                "number": p.number,
                "id": p.id,
                "name": p.name,
                "space_left": state.max_per_playlist - len(p.track_ids),
                "track_ids": p.track_ids,
            }
            for p in sorted(state.playlists, key=lambda p: p.number)
        ],
    }
    path = Path(path)
    handle, temp_name = tempfile.mkstemp(dir=path.parent or ".", prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as temp:
            json.dump(data, temp, indent=2)
            temp.write("\n")
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise
