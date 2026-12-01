"""Decision logic for splitting Liked Songs into playlists of at most 100 tracks.

Nothing in this module talks to Spotify. Every function takes plain data
and returns plain data, so the tests can check each decision directly.
"""

import math
import random
import re
from dataclasses import dataclass

MAX_PER_PLAYLIST = 100
DEFAULT_PREFIX = "Liked-Tracks"


def playlist_name(number: int, prefix: str) -> str:
    """Return the playlist name for the given number, for example 'Liked-Tracks-7'."""
    return f"{prefix}-{number}"


def playlist_number(name: str, prefix: str) -> int | None:
    """Return the number in a name like '<prefix>-7', or None if the name is not one of ours.

    The prefix must match exactly, character for character. The number has no
    leading zero. [0-9] is used because \\d also matches non-ASCII digits.
    """
    match = re.fullmatch(re.escape(prefix) + r"-([1-9][0-9]*)", name)
    return int(match.group(1)) if match else None


def find_split_playlists(playlists: list[dict], user_id: str, prefix: str) -> list[dict]:
    """Return the playlists that this user owns and that carry a split-playlist name.

    Each playlist is a dict with the keys 'id', 'name' and 'owner_id'.
    """
    return [
        p for p in playlists
        if p["owner_id"] == user_id and playlist_number(p["name"], prefix) is not None
    ]


def unique_in_order(track_ids: list[str]) -> list[str]:
    """Return the track IDs with repeats removed, keeping the first copy of each."""
    return list(dict.fromkeys(track_ids))


def playlists_needed(track_count: int, max_per_playlist: int = MAX_PER_PLAYLIST) -> int:
    """Return how many playlists hold track_count tracks with at most max_per_playlist each."""
    if track_count < 0:
        raise ValueError("track_count must not be negative")
    return math.ceil(track_count / max_per_playlist)


def deal_round_robin(
    track_ids: list[str],
    rng: random.Random,
    max_per_playlist: int = MAX_PER_PLAYLIST,
) -> list[list[str]]:
    """Shuffle the tracks, then deal them one at a time across the fewest playlists that fit.

    Track i of the shuffled order goes to playlist i % n. With n = ceil(count / max),
    no playlist gets more than max tracks, and sizes differ by at most one.
    """
    shuffled = list(track_ids)
    rng.shuffle(shuffled)
    count = playlists_needed(len(shuffled), max_per_playlist)
    groups: list[list[str]] = [[] for _ in range(count)]
    for index, track_id in enumerate(shuffled):
        groups[index % count].append(track_id)
    return groups


@dataclass
class TrackChanges:
    """The difference between Liked Songs and the state file."""

    added: list[str]
    removed: list[str]


def find_changes(liked_newest_first: list[str], known_track_ids: set[str]) -> TrackChanges:
    """Compare Liked Songs with the tracks the state file knows about.

    liked_newest_first is in the order Spotify returns it: newest like first.
    The added list comes back oldest first, so older likes fill playlists first.
    The removed list is sorted so the output is the same on every run.
    """
    liked = unique_in_order(liked_newest_first)
    liked_set = set(liked)
    added = [t for t in reversed(liked) if t not in known_track_ids]
    removed = sorted(known_track_ids - liked_set)
    return TrackChanges(added=added, removed=removed)


@dataclass
class AdditionPlan:
    """Where each new track goes, and which new playlists to create first."""

    by_playlist: dict[int, list[str]]
    new_playlist_numbers: list[int]


def plan_additions(
    sizes: dict[int, int],
    new_track_ids: list[str],
    max_per_playlist: int = MAX_PER_PLAYLIST,
) -> AdditionPlan:
    """Assign each new track to the lowest-numbered playlist that still has space.

    sizes maps each existing playlist number to its current track count.
    When every playlist is full, the plan adds a playlist numbered one above
    the highest number, and fills it before it adds another.
    """
    current = dict(sizes)
    by_playlist: dict[int, list[str]] = {}
    new_numbers: list[int] = []
    for track_id in new_track_ids:
        open_numbers = [n for n in sorted(current) if current[n] < max_per_playlist]
        if open_numbers:
            target = open_numbers[0]
        else:
            target = max(current, default=0) + 1
            current[target] = 0
            new_numbers.append(target)
        current[target] += 1
        by_playlist.setdefault(target, []).append(track_id)
    return AdditionPlan(by_playlist=by_playlist, new_playlist_numbers=new_numbers)


def plan_removals(owner_of: dict[str, int], removed_track_ids: list[str]) -> dict[int, list[str]]:
    """Group the removed tracks by the playlist number that holds each one.

    owner_of maps each known track ID to its playlist number.
    A track that owner_of does not know is an error, because the caller
    computed removed_track_ids from the same data.
    """
    by_playlist: dict[int, list[str]] = {}
    for track_id in removed_track_ids:
        if track_id not in owner_of:
            raise KeyError(f"track {track_id} is not in any playlist in the state file")
        by_playlist.setdefault(owner_of[track_id], []).append(track_id)
    return by_playlist


class RecoveryError(Exception):
    """The real playlists cannot be turned into a state file the tool can trust."""


@dataclass
class Recovery:
    """A state rebuilt from the real playlists, and the problems found on the way."""

    playlists: list[dict]
    warnings: list[str]


def rebuild_from_playlists(
    playlists: list[dict],
    prefix: str,
    max_per_playlist: int = MAX_PER_PLAYLIST,
) -> Recovery:
    """Build state data from the tracks found in the real <prefix>-<number> playlists.

    Each input dict has 'id', 'name' and 'track_ids'. Every name must be one
    this tool makes. The result holds dicts with 'number', 'id', 'name' and
    'track_ids', sorted by number.

    A track listed twice in one playlist is kept once. A track found in two
    playlists stays with the lower number. Both cases add a warning.
    """
    if not playlists:
        raise RecoveryError(
            f"You own no playlists named {prefix}-<number>. "
            "Check PLAYLIST_PREFIX in .env, or run 'create' instead."
        )

    by_number: dict[int, list[dict]] = {}
    for playlist in playlists:
        number = playlist_number(playlist["name"], prefix)
        if number is None:
            raise ValueError(f"{playlist['name']!r} is not a split playlist name")
        by_number.setdefault(number, []).append(playlist)

    for number, same in sorted(by_number.items()):
        if len(same) > 1:
            listed = ", ".join(p["id"] for p in same)
            raise RecoveryError(
                f"More than one playlist is named {playlist_name(number, prefix)}: {listed}. "
                "Delete the extra ones in Spotify, then run 'recover' again."
            )

    result: list[dict] = []
    warnings: list[str] = []
    owner: dict[str, int] = {}
    for number, (playlist,) in sorted(by_number.items()):
        name = playlist_name(number, prefix)
        unique = unique_in_order(playlist["track_ids"])
        if len(unique) < len(playlist["track_ids"]):
            repeated = sorted({t for t in unique if playlist["track_ids"].count(t) > 1})
            warnings.append(f"{name} lists these tracks more than once. Recorded once: {repeated}")
        if len(unique) > max_per_playlist:
            raise RecoveryError(
                f"{name} holds {len(unique)} tracks. The limit is {max_per_playlist}. "
                "Remove tracks from it in Spotify, then run 'recover' again."
            )
        kept = []
        for track_id in unique:
            if track_id in owner:
                warnings.append(
                    f"Track {track_id} is in {playlist_name(owner[track_id], prefix)} and {name}. "
                    f"Recorded in {playlist_name(owner[track_id], prefix)} only."
                )
            else:
                owner[track_id] = number
                kept.append(track_id)
        result.append({"number": number, "id": playlist["id"], "name": name, "track_ids": kept})
    return Recovery(playlists=result, warnings=warnings)
