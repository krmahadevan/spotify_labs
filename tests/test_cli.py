"""End-to-end tests of create and update mode against an in-memory Spotify account."""

import json
import random

import pytest

from liked_splitter import cli
from liked_splitter.planner import DEFAULT_PREFIX, playlist_number
from liked_splitter.state_file import load


class FakeAccount:
    """An in-memory Spotify account with the same methods as SpotifyClient."""

    def __init__(self, liked_newest_first, user="me", prefix=DEFAULT_PREFIX):
        self.user = user
        self.prefix = prefix
        self.liked = list(liked_newest_first)
        self.playlists = {}  # id -> {"name", "owner_id", "tracks"}
        self.next_id = 1
        self.write_calls = 0

    def user_id(self):
        return self.user

    def liked_track_ids(self):
        return list(self.liked), 0

    def my_playlists(self):
        return [{"id": pid, "name": p["name"], "owner_id": p["owner_id"]}
                for pid, p in self.playlists.items()]

    def add_foreign_playlist(self, name, owner_id, tracks=()):
        pid = f"p{self.next_id}"
        self.next_id += 1
        self.playlists[pid] = {"name": name, "owner_id": owner_id, "tracks": list(tracks)}
        return pid

    def create_playlist(self, name):
        self.write_calls += 1
        return self.add_foreign_playlist(name, self.user)

    def add_tracks(self, playlist_id, track_ids):
        self.write_calls += 1
        self.playlists[playlist_id]["tracks"].extend(track_ids)

    def remove_tracks(self, playlist_id, track_ids):
        self.write_calls += 1
        gone = set(track_ids)
        tracks = self.playlists[playlist_id]["tracks"]
        tracks[:] = [t for t in tracks if t not in gone]

    def delete_playlist(self, playlist_id):
        self.write_calls += 1
        del self.playlists[playlist_id]

    def split_playlists(self):
        """Return {name: tracks} for the playlists this tool made."""
        return {p["name"]: p["tracks"] for p in self.playlists.values()
                if p["owner_id"] == self.user and playlist_number(p["name"], self.prefix) is not None}


def ids(count, prefix="t"):
    return [f"{prefix}{i}" for i in range(count)]


def sink(lines):
    return lines.append if lines is not None else (lambda line: None)


def create(account, path, force=False, dry_run=False, seed=1, lines=None):
    return cli.run_create(account, path, prefix=account.prefix, folder="smartwatch", force=force,
                          dry_run=dry_run, rng=random.Random(seed), out=sink(lines))


def update(account, path, dry_run=False, lines=None):
    return cli.run_update(account, path, prefix=account.prefix, folder="smartwatch",
                          dry_run=dry_run, out=sink(lines))


def assert_state_matches_account(account, path):
    """The state file and the real playlists must hold the same tracks."""
    state = load(path)
    real = account.split_playlists()
    assert {p.name: sorted(p.track_ids) for p in state.playlists} == \
        {name: sorted(tracks) for name, tracks in real.items()}
    assert sorted(state.owner_of()) == sorted(set(account.liked))


@pytest.fixture
def state_path(tmp_path):
    return tmp_path / "state.json"


class TestCreateRefuses:
    def test_existing_split_playlist_without_force(self, state_path):
        account = FakeAccount(ids(5))
        account.add_foreign_playlist("Liked-Tracks-1", "me")
        assert create(account, state_path) == 1
        assert account.write_calls == 0
        assert not state_path.exists()

    def test_existing_state_file_without_force(self, state_path):
        account = FakeAccount(ids(5))
        state_path.write_text("{}", encoding="utf-8")
        assert create(account, state_path) == 1
        assert account.write_calls == 0
        assert state_path.read_text(encoding="utf-8") == "{}"

    def test_dry_run_changes_nothing(self, state_path):
        account = FakeAccount(ids(250))
        assert create(account, state_path, dry_run=True) == 0
        assert account.write_calls == 0
        assert not state_path.exists()

    def test_force_with_dry_run_deletes_nothing(self, state_path):
        account = FakeAccount(ids(5))
        account.add_foreign_playlist("Liked-Tracks-1", "me")
        assert create(account, state_path, force=True, dry_run=True) == 0
        assert account.write_calls == 0


class TestCreate:
    def test_250_tracks_make_three_playlists(self, state_path):
        account = FakeAccount(ids(250))
        assert create(account, state_path) == 0
        real = account.split_playlists()
        assert sorted(real) == ["Liked-Tracks-1", "Liked-Tracks-2", "Liked-Tracks-3"]
        assert sorted(len(t) for t in real.values()) == [83, 83, 84]
        assert_state_matches_account(account, state_path)

    def test_same_name_owned_by_someone_else_does_not_block(self, state_path):
        account = FakeAccount(ids(3))
        foreign = account.add_foreign_playlist("Liked-Tracks-1", "friend", ["f1"])
        assert create(account, state_path) == 0
        assert account.playlists[foreign]["tracks"] == ["f1"]

    def test_no_liked_songs_makes_no_playlists(self, state_path):
        account = FakeAccount([])
        assert create(account, state_path) == 0
        assert account.split_playlists() == {}
        assert load(state_path).playlists == []

    def test_force_deletes_only_our_playlists_and_rebuilds(self, state_path):
        account = FakeAccount(ids(150))
        create(account, state_path)
        keep = account.add_foreign_playlist("Liked-Tracks-1 backup", "me", ["k"])
        account.liked = ids(30)
        assert create(account, state_path, force=True) == 0
        assert sorted(account.split_playlists()) == ["Liked-Tracks-1"]
        assert account.playlists[keep]["tracks"] == ["k"]
        assert_state_matches_account(account, state_path)


class TestUpdateRefuses:
    def test_missing_state_file(self, state_path, capsys):
        account = FakeAccount(ids(3))
        status = cli.main(["update", "--state-file", str(state_path)], client_factory=lambda: account)
        assert status == 1
        assert "does not exist" in capsys.readouterr().err
        assert account.write_calls == 0

    def test_empty_liked_songs_when_state_has_tracks(self, state_path):
        account = FakeAccount(ids(10))
        create(account, state_path)
        before = state_path.read_text(encoding="utf-8")
        account.liked = []
        calls = account.write_calls
        assert update(account, state_path) == 1
        assert account.write_calls == calls
        assert state_path.read_text(encoding="utf-8") == before

    def test_dry_run_changes_nothing(self, state_path):
        account = FakeAccount(ids(10))
        create(account, state_path)
        before = state_path.read_text(encoding="utf-8")
        account.liked = ["new"] + ids(5)
        calls = account.write_calls
        assert update(account, state_path, dry_run=True) == 0
        assert account.write_calls == calls
        assert state_path.read_text(encoding="utf-8") == before


class TestUpdate:
    def test_no_changes_makes_no_calls(self, state_path):
        account = FakeAccount(ids(120))
        create(account, state_path)
        calls = account.write_calls
        assert update(account, state_path) == 0
        assert account.write_calls == calls

    def test_removed_like_leaves_the_right_playlist(self, state_path):
        account = FakeAccount(ids(150))
        create(account, state_path)
        owner = load(state_path).owner_of()["t7"]
        account.liked.remove("t7")
        assert update(account, state_path) == 0
        assert "t7" not in account.split_playlists()[f"Liked-Tracks-{owner}"]
        assert_state_matches_account(account, state_path)

    def test_new_like_goes_to_lowest_playlist_with_space(self, state_path):
        account = FakeAccount(ids(150))  # 75 and 75
        create(account, state_path)
        account.liked.insert(0, "new")
        assert update(account, state_path) == 0
        assert "new" in account.split_playlists()["Liked-Tracks-1"]
        assert_state_matches_account(account, state_path)

    def test_all_full_creates_the_next_playlist(self, state_path):
        account = FakeAccount(ids(200))  # 100 and 100
        create(account, state_path)
        account.liked[:0] = ["n2", "n1"]  # n1 liked first, n2 last
        assert update(account, state_path) == 0
        real = account.split_playlists()
        assert real["Liked-Tracks-3"] == ["n1", "n2"]
        saved = json.loads(state_path.read_text(encoding="utf-8"))
        assert saved["playlists"][2]["space_left"] == 98
        assert_state_matches_account(account, state_path)

    def test_removal_frees_space_in_the_same_run(self, state_path):
        account = FakeAccount(ids(200))  # 100 and 100
        create(account, state_path)
        gone = load(state_path).playlists[0].track_ids[0]
        account.liked.remove(gone)
        account.liked.insert(0, "new")
        assert update(account, state_path) == 0
        real = account.split_playlists()
        assert "Liked-Tracks-3" not in real
        assert "new" in real["Liked-Tracks-1"]
        assert_state_matches_account(account, state_path)

    def test_many_new_likes_fill_new_playlists_in_turn(self, state_path):
        account = FakeAccount(ids(100))
        create(account, state_path)
        account.liked[:0] = ids(150, prefix="n")
        assert update(account, state_path) == 0
        real = account.split_playlists()
        assert len(real["Liked-Tracks-2"]) == 100
        assert len(real["Liked-Tracks-3"]) == 50
        assert_state_matches_account(account, state_path)

    def test_running_twice_changes_nothing_the_second_time(self, state_path):
        account = FakeAccount(ids(120))
        create(account, state_path)
        account.liked.insert(0, "new")
        account.liked.remove("t3")
        update(account, state_path)
        calls = account.write_calls
        assert update(account, state_path) == 0
        assert account.write_calls == calls

    def test_emptied_playlist_is_kept_and_refilled(self, state_path):
        account = FakeAccount(ids(101))  # 51 and 50
        create(account, state_path)
        second = set(load(state_path).playlists[1].track_ids)
        account.liked = [t for t in account.liked if t not in second]
        update(account, state_path)
        assert account.split_playlists()["Liked-Tracks-2"] == []
        account.liked[:0] = ids(60, prefix="n")
        update(account, state_path)
        real = account.split_playlists()
        assert len(real["Liked-Tracks-1"]) == 100
        assert len(real["Liked-Tracks-2"]) == 11
        assert_state_matches_account(account, state_path)


class TestReviewFindings:
    """Cases from the code review. Each one failed before its fix."""

    def test_login_error_gives_a_message_not_a_traceback(self, state_path, capsys):
        from spotipy.exceptions import SpotifyOauthError

        def broken_login():
            raise SpotifyOauthError("invalid_client", error="invalid_client")

        status = cli.main(["update", "--state-file", str(state_path)], client_factory=broken_login)
        assert status == 1
        assert "invalid_client" in capsys.readouterr().err

    def test_spotify_error_gives_a_message(self, state_path, capsys):
        from spotipy.exceptions import SpotifyException

        class FailingAccount(FakeAccount):
            def my_playlists(self):
                raise SpotifyException(403, -1, "Forbidden")

        status = cli.main(["create", "--state-file", str(state_path)],
                          client_factory=lambda: FailingAccount(ids(3)))
        assert status == 1
        assert "403" in capsys.readouterr().err

    def test_hand_deleted_playlist_is_rebuilt_from_its_tracks(self, state_path):
        account = FakeAccount(ids(200))  # 100 and 100
        create(account, state_path)
        second = load(state_path).playlists[1]
        account.delete_playlist(second.id)
        assert update(account, state_path) == 0
        real = account.split_playlists()
        assert sorted(real["Liked-Tracks-2"]) == sorted(second.track_ids)
        assert real["Liked-Tracks-2"] != [] and second.id not in account.playlists
        assert_state_matches_account(account, state_path)

    def test_orphan_playlist_from_a_crash_is_reused_not_doubled(self, state_path):
        account = FakeAccount(ids(100))
        create(account, state_path)
        # A crashed run created Liked-Tracks-2 and added n0, but never saved.
        orphan = account.create_playlist("Liked-Tracks-2")
        account.add_tracks(orphan, ["n0"])
        account.liked.insert(0, "n0")
        assert update(account, state_path) == 0
        names = [p["name"] for p in account.playlists.values()]
        assert names.count("Liked-Tracks-2") == 1
        assert account.playlists[orphan]["tracks"] == ["n0"]
        assert_state_matches_account(account, state_path)

    def test_force_refuses_when_liked_songs_is_empty(self, state_path):
        account = FakeAccount(ids(10))
        create(account, state_path)
        account.liked = []
        calls = account.write_calls
        assert create(account, state_path, force=True) == 1
        assert account.write_calls == calls

    def test_bad_state_folder_fails_before_any_delete(self, tmp_path, capsys):
        account = FakeAccount(ids(10))
        create(account, tmp_path / "state.json")
        calls = account.write_calls
        bad = tmp_path / "missing_dir" / "state.json"
        status = cli.main(["create", "--force", "--state-file", str(bad)],
                          client_factory=lambda: account)
        assert status == 1
        assert account.write_calls == calls
        assert "Error" in capsys.readouterr().err


def recover(account, path, force=False, dry_run=False, lines=None):
    return cli.run_recover(account, path, prefix=account.prefix, force=force,
                           dry_run=dry_run, out=sink(lines))


class RecoverableAccount(FakeAccount):
    def playlist_track_ids(self, playlist_id):
        return list(self.playlists[playlist_id]["tracks"]), 0


class TestRecoverRefuses:
    def test_existing_state_file_without_force(self, state_path):
        account = RecoverableAccount(ids(10))
        create(account, state_path)
        before = state_path.read_text(encoding="utf-8")
        assert recover(account, state_path) == 1
        assert state_path.read_text(encoding="utf-8") == before

    def test_no_split_playlists(self, state_path):
        account = RecoverableAccount(ids(10))
        account.add_foreign_playlist("Liked-Tracks-1", "friend", ["f"])
        account.add_foreign_playlist("Liked-Tracks-1 old", "me", ["o"])
        assert recover(account, state_path) == 1
        assert not state_path.exists()

    def test_two_playlists_with_one_name(self, state_path):
        account = RecoverableAccount(ids(10))
        account.create_playlist("Liked-Tracks-1")
        account.create_playlist("Liked-Tracks-1")
        lines = []
        assert recover(account, state_path, lines=lines) == 1
        assert not state_path.exists()
        assert any("p1" in line and "p2" in line for line in lines)

    def test_dry_run_writes_nothing(self, state_path):
        account = RecoverableAccount(ids(10))
        create(account, state_path)
        state_path.unlink()
        assert recover(account, state_path, dry_run=True) == 0
        assert not state_path.exists()


class TestRecover:
    def test_rebuilds_the_lost_file_without_touching_spotify(self, state_path):
        account = RecoverableAccount(ids(250))
        create(account, state_path)
        original = state_path.read_text(encoding="utf-8")
        state_path.unlink()
        calls = account.write_calls
        assert recover(account, state_path) == 0
        assert account.write_calls == calls
        assert json.loads(state_path.read_text(encoding="utf-8")) == json.loads(original)

    def test_update_works_after_recover(self, state_path):
        account = RecoverableAccount(ids(200))  # 100 and 100
        create(account, state_path)
        state_path.unlink()
        recover(account, state_path)
        account.liked.insert(0, "new")
        account.liked.remove("t9")
        assert update(account, state_path) == 0
        assert "new" in account.split_playlists()["Liked-Tracks-1"] + account.split_playlists()["Liked-Tracks-2"]
        assert_state_matches_account(account, state_path)

    def test_force_overwrites_the_state_file(self, state_path):
        account = RecoverableAccount(ids(10))
        create(account, state_path)
        state_path.write_text('{"version": 1, "playlist_prefix": "Liked-Tracks", "max_per_playlist": 100, "playlists": []}', encoding="utf-8")
        assert recover(account, state_path, force=True) == 0
        assert_state_matches_account(account, state_path)

    def test_track_in_two_playlists_is_recorded_once(self, state_path):
        account = RecoverableAccount(["a", "b"])
        first = account.create_playlist("Liked-Tracks-1")
        second = account.create_playlist("Liked-Tracks-2")
        account.add_tracks(first, ["a"])
        account.add_tracks(second, ["a", "b"])
        assert recover(account, state_path) == 0
        assert load(state_path).owner_of() == {"a": 1, "b": 2}
        assert account.playlists[second]["tracks"] == ["a", "b"]

    def test_runs_from_the_command_line(self, tmp_path, capsys):
        account = RecoverableAccount(ids(5))
        create(account, tmp_path / "state.json")
        (tmp_path / "state.json").unlink()
        status = cli.main(["recover", "--state-file", str(tmp_path)], client_factory=lambda: account,
                          env_file=tmp_path / "no.env")
        assert status == 0
        assert load(tmp_path / "liked_tracks_state.json").owner_of().keys() == set(ids(5))


class TestPrefixAndFolderRefuses:
    def test_update_stops_when_the_prefix_changed(self, state_path):
        account = FakeAccount(ids(10))
        create(account, state_path)
        before = state_path.read_text(encoding="utf-8")
        account.prefix = "Workout"
        account.liked.insert(0, "new")
        calls = account.write_calls
        lines = []
        assert update(account, state_path, lines=lines) == 1
        assert account.write_calls == calls
        assert state_path.read_text(encoding="utf-8") == before
        assert any("Liked-Tracks" in line and "Workout" in line for line in lines)

    def test_recover_with_a_wrong_prefix_finds_nothing(self, state_path):
        account = RecoverableAccount(ids(10))
        create(account, state_path)
        state_path.unlink()
        account.prefix = "Workout"
        lines = []
        assert recover(account, state_path, lines=lines) == 1
        assert not state_path.exists()
        assert any("Workout-<number>" in line for line in lines)

    def test_update_without_a_new_playlist_prints_no_folder_reminder(self, state_path):
        account = FakeAccount(ids(10))
        create(account, state_path)
        account.liked.insert(0, "new")
        lines = []
        update(account, state_path, lines=lines)
        assert not any("smartwatch" in line for line in lines)

    def test_create_dry_run_prints_no_folder_reminder(self, state_path):
        account = FakeAccount(ids(10))
        lines = []
        create(account, state_path, dry_run=True, lines=lines)
        assert not any("smartwatch" in line for line in lines)


class TestPrefixAndFolder:
    def test_create_uses_the_prefix_and_records_it(self, state_path):
        account = FakeAccount(ids(150), prefix="Workout")
        assert create(account, state_path) == 0
        assert sorted(account.split_playlists()) == ["Workout-1", "Workout-2"]
        assert load(state_path).playlist_prefix == "Workout"

    def test_create_prints_the_folder_reminder(self, state_path):
        account = FakeAccount(ids(150))
        lines = []
        create(account, state_path, lines=lines)
        reminder = [line for line in lines if "smartwatch" in line]
        assert reminder and "Liked-Tracks-1" in reminder[0] and "Liked-Tracks-2" in reminder[0]

    def test_update_prints_the_reminder_for_a_new_playlist(self, state_path):
        account = FakeAccount(ids(100))
        create(account, state_path)
        account.liked.insert(0, "new")
        lines = []
        update(account, state_path, lines=lines)
        assert any("smartwatch" in line and "Liked-Tracks-2" in line for line in lines)

    def test_recover_with_a_custom_prefix(self, state_path):
        account = RecoverableAccount(ids(150), prefix="Workout")
        create(account, state_path)
        state_path.unlink()
        assert recover(account, state_path) == 0
        assert load(state_path).playlist_prefix == "Workout"
        assert_state_matches_account(account, state_path)

    def test_force_after_a_prefix_change_deletes_the_old_playlists(self, state_path):
        account = FakeAccount(ids(150))
        create(account, state_path)
        keep = account.add_foreign_playlist("Road Trip", "me", ["k"])
        account.prefix = "Workout"
        assert create(account, state_path, force=True) == 0
        names = sorted(p["name"] for p in account.playlists.values())
        assert names == ["Road Trip", "Workout-1", "Workout-2"]
        assert account.playlists[keep]["tracks"] == ["k"]

    def test_force_with_a_broken_state_file_still_works(self, state_path):
        account = FakeAccount(ids(10))
        create(account, state_path)
        state_path.write_text("not json", encoding="utf-8")
        assert create(account, state_path, force=True) == 0
        assert sorted(account.split_playlists()) == ["Liked-Tracks-1"]

    def test_main_reads_prefix_and_folder_from_env(self, tmp_path, capsys):
        account = FakeAccount(ids(5), prefix="Workout")
        env = tmp_path / ".env"
        env.write_text("PLAYLIST_PREFIX = Workout\nPLAYLIST_FOLDER = Gym\n", encoding="utf-8")
        status = cli.main(["create", "--state-file", str(tmp_path / "s.json")],
                          client_factory=lambda: account, env_file=env)
        assert status == 0
        assert sorted(account.split_playlists()) == ["Workout-1"]
        assert "Gym" in capsys.readouterr().out

    def test_update_names_a_new_playlist_with_the_prefix(self, state_path):
        account = FakeAccount(ids(100), prefix="Workout")
        create(account, state_path)
        account.liked.insert(0, "new")
        assert update(account, state_path) == 0
        assert account.split_playlists()["Workout-2"] == ["new"]
        assert_state_matches_account(account, state_path)
