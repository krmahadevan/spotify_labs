"""Tests for reading and writing the state file."""

import json

import pytest

from liked_splitter.state_file import (
    PlaylistRecord, SplitState, StateFileError, load, save,
)


def write_json(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


def valid_data():
    return {
        "version": 1,
        "playlist_prefix": "Liked-Tracks",
        "max_per_playlist": 100,
        "playlists": [
            {"number": 1, "id": "p1", "name": "Liked-Tracks-1", "space_left": 98, "track_ids": ["a", "b"]},
            {"number": 2, "id": "p2", "name": "Liked-Tracks-2", "space_left": 99, "track_ids": ["c"]},
        ],
    }


class TestLoadRejects:
    """load must refuse any file the tool cannot trust."""

    def test_missing_file(self, tmp_path):
        with pytest.raises(StateFileError, match="does not exist"):
            load(tmp_path / "nope.json")

    def test_empty_file(self, tmp_path):
        path = tmp_path / "s.json"
        path.write_text("", encoding="utf-8")
        with pytest.raises(StateFileError, match="not valid JSON"):
            load(path)

    def test_json_that_is_not_an_object(self, tmp_path):
        path = tmp_path / "s.json"
        write_json(path, [1, 2])
        with pytest.raises(StateFileError, match="unknown format"):
            load(path)

    def test_wrong_version(self, tmp_path):
        data = valid_data()
        data["version"] = 2
        path = tmp_path / "s.json"
        write_json(path, data)
        with pytest.raises(StateFileError, match="unknown format"):
            load(path)

    def test_missing_track_ids(self, tmp_path):
        data = valid_data()
        del data["playlists"][0]["track_ids"]
        path = tmp_path / "s.json"
        write_json(path, data)
        with pytest.raises(StateFileError, match="missing a field"):
            load(path)

    def test_same_track_in_two_playlists(self, tmp_path):
        data = valid_data()
        data["playlists"][1]["track_ids"].append("a")
        path = tmp_path / "s.json"
        write_json(path, data)
        with pytest.raises(StateFileError, match="more than one playlist"):
            load(path)

    def test_same_track_twice_in_one_playlist(self, tmp_path):
        data = valid_data()
        data["playlists"][0]["track_ids"].append("a")
        path = tmp_path / "s.json"
        write_json(path, data)
        with pytest.raises(StateFileError, match="more than one playlist"):
            load(path)

    def test_playlist_over_the_limit(self, tmp_path):
        data = valid_data()
        data["playlists"][0]["track_ids"] = [f"t{i}" for i in range(101)]
        path = tmp_path / "s.json"
        write_json(path, data)
        with pytest.raises(StateFileError, match="limit is 100"):
            load(path)

    def test_two_playlists_with_one_number(self, tmp_path):
        data = valid_data()
        data["playlists"][1]["number"] = 1
        path = tmp_path / "s.json"
        write_json(path, data)
        with pytest.raises(StateFileError, match="share one number"):
            load(path)

    def test_two_playlists_with_one_spotify_id(self, tmp_path):
        data = valid_data()
        data["playlists"][1]["id"] = "p1"
        path = tmp_path / "s.json"
        write_json(path, data)
        with pytest.raises(StateFileError, match="share one Spotify ID"):
            load(path)

    def test_playlist_number_zero(self, tmp_path):
        data = valid_data()
        data["playlists"][0]["number"] = 0
        path = tmp_path / "s.json"
        write_json(path, data)
        with pytest.raises(StateFileError, match="1 or more"):
            load(path)

    def test_limit_of_zero(self, tmp_path):
        data = valid_data()
        data["max_per_playlist"] = 0
        data["playlists"] = []
        path = tmp_path / "s.json"
        write_json(path, data)
        with pytest.raises(StateFileError, match="at least 1"):
            load(path)


class TestLoadAccepts:
    def test_reads_a_valid_file(self, tmp_path):
        path = tmp_path / "s.json"
        write_json(path, valid_data())
        state = load(path)
        assert state.owner_of() == {"a": 1, "b": 1, "c": 2}
        assert state.sizes() == {1: 2, 2: 1}

    def test_ignores_a_wrong_space_left(self, tmp_path):
        data = valid_data()
        data["playlists"][0]["space_left"] = 0
        path = tmp_path / "s.json"
        write_json(path, data)
        assert load(path).sizes()[1] == 2


class TestSave:
    def test_round_trip_and_space_left(self, tmp_path):
        path = tmp_path / "s.json"
        state = SplitState(playlists=[
            PlaylistRecord(2, "p2", "Liked-Tracks-2", ["c"]),
            PlaylistRecord(1, "p1", "Liked-Tracks-1", ["a", "b"]),
        ])
        save(path, state)
        written = json.loads(path.read_text(encoding="utf-8"))
        assert [p["number"] for p in written["playlists"]] == [1, 2]
        assert [p["space_left"] for p in written["playlists"]] == [98, 99]
        assert load(path).owner_of() == state.owner_of()

    def test_refuses_bad_state_and_keeps_the_old_file(self, tmp_path):
        path = tmp_path / "s.json"
        write_json(path, valid_data())
        before = path.read_text(encoding="utf-8")
        bad = SplitState(playlists=[
            PlaylistRecord(1, "p1", "Liked-Tracks-1", ["a"]),
            PlaylistRecord(2, "p2", "Liked-Tracks-2", ["a"]),
        ])
        with pytest.raises(StateFileError):
            save(path, bad)
        assert path.read_text(encoding="utf-8") == before

    def test_leaves_no_temporary_file(self, tmp_path):
        save(tmp_path / "s.json", SplitState())
        assert [p.name for p in tmp_path.iterdir()] == ["s.json"]


class TestLoadRejectsWrongTypes:
    """Cases from the code review. Each one failed before its fix."""

    @pytest.mark.parametrize("field, value", [
        ("track_ids", "4uLU6hMC"),
        ("track_ids", [1, 2]),
        ("number", 1.9),
        ("number", "1"),
        ("number", True),
        ("id", 5),
        ("name", None),
    ])
    def test_rejects_wrong_playlist_field_type(self, tmp_path, field, value):
        data = valid_data()
        data["playlists"][0][field] = value
        path = tmp_path / "s.json"
        write_json(path, data)
        with pytest.raises(StateFileError, match="wrong type"):
            load(path)

    @pytest.mark.parametrize("value", [True, 100.0, "100"])
    def test_rejects_wrong_limit_type(self, tmp_path, value):
        data = valid_data()
        data["max_per_playlist"] = value
        path = tmp_path / "s.json"
        write_json(path, data)
        with pytest.raises(StateFileError, match="wrong type"):
            load(path)

    def test_rejects_playlists_that_is_not_a_list(self, tmp_path):
        data = valid_data()
        data["playlists"] = {"1": "x"}
        path = tmp_path / "s.json"
        write_json(path, data)
        with pytest.raises(StateFileError, match="wrong type"):
            load(path)


class TestPlaylistPrefixField:
    """The state file records the prefix that named its playlists."""

    @pytest.mark.parametrize("value", [None, 5, ""])
    def test_rejects_a_bad_prefix(self, tmp_path, value):
        data = valid_data()
        data["playlist_prefix"] = value
        path = tmp_path / "s.json"
        write_json(path, data)
        with pytest.raises(StateFileError):
            load(path)

    def test_rejects_a_missing_prefix(self, tmp_path):
        data = valid_data()
        del data["playlist_prefix"]
        path = tmp_path / "s.json"
        write_json(path, data)
        with pytest.raises(StateFileError, match="missing a field"):
            load(path)

    def test_round_trip_keeps_the_prefix(self, tmp_path):
        path = tmp_path / "s.json"
        save(path, SplitState(playlist_prefix="Workout"))
        assert load(path).playlist_prefix == "Workout"
