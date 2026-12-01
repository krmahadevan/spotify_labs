"""Command line for splitting Liked Songs into <prefix>-<number> playlists.

create   builds the playlists from scratch and writes the state file.
update   applies new likes and removed likes to the existing playlists.
recover  rebuilds a lost state file from the existing playlists.
check-credentials  tests CLIENT_ID, CLIENT_SECRET and the saved login.
"""

import argparse
import random
import sys
from pathlib import Path
from typing import Callable

import requests
from spotipy.exceptions import SpotifyBaseException, SpotifyException, SpotifyOauthError

from liked_splitter import planner
from liked_splitter.settings import DEFAULT_ENV_FILE, DEFAULT_STATE_FILE, load_settings, resolve_state_file
from liked_splitter.spotify_client import CredentialChecker, SetupError, make_client
from liked_splitter.state_file import PlaylistRecord, SplitState, StateFileError, load, save

Output = Callable[[str], None]


def folder_reminder(names: list[str], folder: str) -> str:
    """Return the message that asks the user to move new playlists into the folder by hand."""
    return (f"Spotify's Web API cannot put playlists in folders. In the Spotify desktop app, "
            f"move these playlists into the folder '{folder}': {', '.join(names)}")


def _recorded_playlist_ids(state_path: Path) -> set[str]:
    """Return the playlist IDs in the state file, or none if the file is missing or broken."""
    try:
        return {p.id for p in load(state_path).playlists}
    except StateFileError:
        return set()


def run_create(client, state_path: Path, *, prefix: str, folder: str, force: bool,
               dry_run: bool, rng: random.Random, out: Output = print) -> int:
    """Split Liked Songs into new playlists and write the state file. Return the exit status."""
    user_id = client.user_id()
    library = client.my_playlists()
    existing = planner.find_split_playlists(library, user_id, prefix)
    # Playlists the state file records may use an older prefix. --force deletes those too.
    recorded = _recorded_playlist_ids(state_path)
    existing += [p for p in library
                 if p["owner_id"] == user_id and p["id"] in recorded and p not in existing]
    state_exists = state_path.exists()
    if (existing or state_exists) and not force:
        out("Create mode stopped. Earlier output exists:")
        for playlist in existing:
            out(f"  playlist {playlist['name']}")
        if state_exists:
            out(f"  state file {state_path}")
        out("Run 'update' to keep them, or run 'create --force' to delete them and start again.")
        return 1

    liked, skipped = client.liked_track_ids()
    liked = planner.unique_in_order(liked)
    if existing and not liked:
        out("Create mode stopped. Spotify returned no Liked Songs.")
        out(f"This would delete every {prefix}-<number> playlist. Check that the right account is signed in.")
        return 1

    groups = planner.deal_round_robin(liked, rng)
    out(f"Liked Songs: {len(liked)} tracks. Skipped {skipped} entries with no track ID.")
    out(f"Playlists to create: {len(groups)}. Sizes: {[len(g) for g in groups]}.")
    if existing:
        out(f"Playlists to delete first: {[p['name'] for p in existing]}.")
    if dry_run:
        out("Dry run. Nothing changed.")
        return 0

    # Write the empty state first. If the path is not writable, this fails
    # before any playlist is deleted.
    state = SplitState(playlist_prefix=prefix)
    save(state_path, state)
    for playlist in existing:
        client.delete_playlist(playlist["id"])
        out(f"Deleted {playlist['name']}.")

    for number, group in enumerate(groups, start=1):
        name = planner.playlist_name(number, prefix)
        playlist_id = client.create_playlist(name)
        client.add_tracks(playlist_id, group)
        state.playlists.append(PlaylistRecord(number=number, id=playlist_id, name=name, track_ids=group))
        save(state_path, state)
        out(f"Created {name} with {len(group)} tracks.")
    out(f"Saved {state_path}.")
    if groups:
        out(folder_reminder([p.name for p in state.playlists], folder))
    return 0


def run_update(client, state_path: Path, *, prefix: str, folder: str, dry_run: bool,
               out: Output = print) -> int:
    """Apply new and removed likes to the playlists in the state file. Return the exit status."""
    state = load(state_path)
    if state.playlist_prefix != prefix:
        out(f"Update mode stopped. The state file uses the prefix '{state.playlist_prefix}', "
            f"but PLAYLIST_PREFIX is '{prefix}'.")
        out(f"Set PLAYLIST_PREFIX back to '{state.playlist_prefix}', "
            "or run 'create --force' to rebuild with the new prefix.")
        return 1
    liked, skipped = client.liked_track_ids()
    if not liked and state.owner_of():
        out("Update mode stopped. Spotify returned no Liked Songs, but the state file has tracks.")
        out("This would remove every track. Check that the right account is signed in.")
        return 1

    # A playlist the user deleted in Spotify is no longer in the library.
    # Drop it from the state. Its tracks then count as new likes and go elsewhere.
    library = client.my_playlists()
    library_ids = {p["id"] for p in library}
    missing = [p for p in state.playlists if p.id not in library_ids]
    for playlist in missing:
        out(f"{playlist.name} is not in your library. Its {len(playlist.track_ids)} tracks will be placed again.")
    state.playlists = [p for p in state.playlists if p.id in library_ids]

    # A split playlist the state does not know comes from a run that stopped
    # before it saved. Reuse it instead of making a second one with that name.
    known_ids = {p.id for p in state.playlists}
    orphans = {p["name"]: p["id"] for p in planner.find_split_playlists(library, client.user_id(), prefix)
               if p["id"] not in known_ids}

    owner_of = state.owner_of()
    changes = planner.find_changes(liked, set(owner_of))
    removals = planner.plan_removals(owner_of, changes.removed)
    sizes_after_removal = {
        number: size - len(removals.get(number, []))
        for number, size in state.sizes().items()
    }
    additions = planner.plan_additions(sizes_after_removal, changes.added, state.max_per_playlist)

    out(f"Liked Songs: {len(planner.unique_in_order(liked))} tracks. "
        f"Skipped {skipped} entries with no track ID.")
    out(f"New likes: {len(changes.added)}. Removed likes: {len(changes.removed)}.")
    for number in sorted(removals):
        out(f"  remove {len(removals[number])} from {planner.playlist_name(number, prefix)}")
    for number in sorted(additions.by_playlist):
        new = " (new playlist)" if number in additions.new_playlist_numbers else ""
        out(f"  add {len(additions.by_playlist[number])} to {planner.playlist_name(number, prefix)}{new}")
    if dry_run:
        out("Dry run. Nothing changed.")
        return 0

    if missing:
        save(state_path, state)

    records = state.by_number()
    new_names: list[str] = []
    for number in sorted(removals):
        record = records[number]
        gone = set(removals[number])
        client.remove_tracks(record.id, removals[number])
        record.track_ids = [t for t in record.track_ids if t not in gone]
        save(state_path, state)

    for number in sorted(additions.by_playlist):
        if number not in records:
            name = planner.playlist_name(number, prefix)
            new_names.append(name)
            if name in orphans:
                playlist_id = orphans[name]
                out(f"Reused {name} from a run that did not finish.")
            else:
                playlist_id = client.create_playlist(name)
                out(f"Created {name}.")
            record = PlaylistRecord(number=number, id=playlist_id, name=name)
            state.playlists.append(record)
            records[number] = record
            save(state_path, state)
        record = records[number]
        tracks = additions.by_playlist[number]
        # Remove first, so a run that stopped after adding but before saving
        # does not leave two copies of a track.
        client.remove_tracks(record.id, tracks)
        client.add_tracks(record.id, tracks)
        record.track_ids.extend(tracks)
        save(state_path, state)

    out(f"Saved {state_path}.")
    if new_names:
        out(folder_reminder(new_names, folder))
    return 0


def _non_empty_path(value: str) -> Path:
    """Turn a command-line value into a Path, refusing an empty value."""
    if not value.strip():
        raise argparse.ArgumentTypeError("must not be empty")
    return Path(value)


def run_recover(client, state_path: Path, *, prefix: str, force: bool, dry_run: bool,
                out: Output = print) -> int:
    """Rebuild a lost state file from the real <prefix>-<number> playlists. Return the exit status.

    This mode only reads from Spotify. It writes nothing but the state file.
    """
    if state_path.exists() and not force:
        out(f"Recover mode stopped. {state_path} already exists.")
        out("Run 'update' to use it, or run 'recover --force' to replace it.")
        return 1

    found = planner.find_split_playlists(client.my_playlists(), client.user_id(), prefix)
    contents = []
    skipped = 0
    for playlist in found:
        track_ids, skipped_here = client.playlist_track_ids(playlist["id"])
        skipped += skipped_here
        contents.append({"id": playlist["id"], "name": playlist["name"], "track_ids": track_ids})
    try:
        recovery = planner.rebuild_from_playlists(contents, prefix)
    except planner.RecoveryError as error:
        out(f"Recover mode stopped. {error}")
        return 1

    for warning in recovery.warnings:
        out(f"Warning: {warning}")
    out(f"Skipped {skipped} playlist entries with no track ID.")
    for playlist in recovery.playlists:
        out(f"  {playlist['name']}: {len(playlist['track_ids'])} tracks")
    if dry_run:
        out("Dry run. Nothing changed.")
        return 0

    save(state_path, SplitState(playlist_prefix=prefix,
                                playlists=[PlaylistRecord(**p) for p in recovery.playlists]))
    out(f"Saved {state_path}. Run 'update' next to apply likes made since the file was lost.")
    return 0


def run_check_credentials(checker, out: Output = print) -> int:
    """Test the app keys, then the saved login. Return 0 if nothing is wrong, else 1."""
    try:
        checker.app_keys()
    except SetupError as error:
        out(f"FAIL: {error}")
        return 1
    except SpotifyOauthError as error:
        out(f"FAIL: Spotify rejected CLIENT_ID or CLIENT_SECRET: {error.error}: {error.error_description}")
        return 1
    except requests.RequestException as error:
        out(f"FAIL: could not reach Spotify: {error}")
        return 1
    out("OK: Spotify accepted CLIENT_ID and CLIENT_SECRET.")
    out("This check does not test REDIRECT_URI. Spotify tests it only during the browser login.")

    try:
        login = checker.saved_login()
    except requests.RequestException as error:
        out(f"FAIL: could not reach Spotify: {error}")
        return 1
    if login.status == "missing":
        out("No saved login. The first create, update or recover run opens a browser to sign in.")
        return 0
    if login.status == "ok":
        out(f"OK: the saved login works for Spotify user {login.display_name} ({login.user_id}).")
        return 0
    out(f"FAIL: the saved login does not work. {login.detail}")
    out("Delete .spotify_token_cache, then run create, update or recover to sign in again.")
    return 1


def build_parser() -> argparse.ArgumentParser:
    """Return the argument parser for both modes."""
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--state-file", type=_non_empty_path, default=None,
                        help="JSON file that maps tracks to playlists, or a folder to hold it "
                             "(default: STATE_FILE in .env, else "
                             f"{DEFAULT_STATE_FILE})")
    common.add_argument("--dry-run", action="store_true",
                        help="print the planned changes and change nothing")

    parser = argparse.ArgumentParser(
        prog="liked-splitter",
        description="Split Liked Songs into playlists of at most 100 tracks.",
    )
    modes = parser.add_subparsers(dest="mode", required=True)
    create = modes.add_parser("create", parents=[common],
                              help="build the playlists from scratch")
    create.add_argument("--force", action="store_true",
                        help="delete existing <prefix>-<number> playlists and the state file first")
    create.add_argument("--seed", type=int,
                        help="seed for the shuffle, to get the same split twice")
    modes.add_parser("update", parents=[common],
                     help="apply new and removed likes to the existing playlists")
    recover = modes.add_parser("recover", parents=[common],
                               help="rebuild a lost state file from the existing playlists")
    recover.add_argument("--force", action="store_true",
                         help="replace the state file if it exists")
    modes.add_parser("check-credentials",
                     help="test CLIENT_ID, CLIENT_SECRET and the saved login, without a browser")
    return parser


def main(argv: list[str] | None = None, client_factory=make_client,
         env_file: Path = DEFAULT_ENV_FILE, checker_factory=CredentialChecker) -> int:
    """Parse the arguments, run the chosen mode, and return the exit status."""
    args = build_parser().parse_args(argv)
    found = load_settings(env_file)
    if args.mode == "check-credentials":
        return run_check_credentials(checker_factory(found))
    state_path = resolve_state_file(args.state_file, found)
    prefix = found.playlist_prefix()
    folder = found.playlist_folder()
    print(f"State file: {state_path}", flush=True)
    print(f"Playlist names: {prefix}-<number>. Folder: {folder}.", flush=True)
    try:
        client = client_factory()
        if args.mode == "create":
            return run_create(client, state_path, prefix=prefix, folder=folder, force=args.force,
                              dry_run=args.dry_run, rng=random.Random(args.seed))
        if args.mode == "recover":
            return run_recover(client, state_path, prefix=prefix, force=args.force,
                               dry_run=args.dry_run)
        return run_update(client, state_path, prefix=prefix, folder=folder, dry_run=args.dry_run)
    except (SetupError, StateFileError) as error:
        print(f"Error: {error}", file=sys.stderr)
    except SpotifyException as error:
        print(f"Error: Spotify returned {error.http_status}: {error.msg}", file=sys.stderr)
    except SpotifyBaseException as error:
        print(f"Error: Spotify login failed: {error}", file=sys.stderr)
    except OSError as error:
        print(f"Error: {error}", file=sys.stderr)
    return 1
