"""Tests for the decision logic in liked_splitter.planner."""

import random

import pytest

from liked_splitter import planner

P = planner.DEFAULT_PREFIX


class TestPlaylistNumber:
    """playlist_number decides which names belong to this tool."""

    @pytest.mark.parametrize("name", [
        "",
        "Liked-Tracks-",
        "Liked-Tracks-1a",
        "Liked-Tracks-1 ",
        " Liked-Tracks-1",
        "Liked-Tracks-1\n",
        "liked-tracks-1",
        "LIKED-TRACKS-1",
        "My Liked-Tracks-1",
        "Liked-Tracks--1",
        "Liked-Tracks-0",
        "Liked-Tracks-01",
        "Liked-Tracks-1.5",
        "Liked-Tracks-١",  # Arabic-Indic digit one: \d would accept it.
        "Liked Tracks 1",
        "Liked-Songs-1",
    ])
    def test_rejects_names_this_tool_did_not_make(self, name):
        assert planner.playlist_number(name, P) is None

    @pytest.mark.parametrize("name, number", [
        ("Liked-Tracks-1", 1),
        ("Liked-Tracks-9", 9),
        ("Liked-Tracks-10", 10),
        ("Liked-Tracks-123", 123),
    ])
    def test_accepts_names_this_tool_makes(self, name, number):
        assert planner.playlist_number(name, P) == number

    def test_name_and_number_round_trip(self):
        for number in (1, 7, 100, 1000):
            assert planner.playlist_number(planner.playlist_name(number, P), P) == number


class TestFindSplitPlaylists:
    """find_split_playlists picks the playlists that --force may delete."""

    def test_rejects_same_name_owned_by_someone_else(self):
        playlists = [{"id": "a", "name": "Liked-Tracks-1", "owner_id": "friend"}]
        assert planner.find_split_playlists(playlists, "me", P) == []

    def test_rejects_my_playlist_with_a_near_name(self):
        playlists = [
            {"id": "a", "name": "Liked-Tracks-1 old", "owner_id": "me"},
            {"id": "b", "name": "liked-tracks-2", "owner_id": "me"},
        ]
        assert planner.find_split_playlists(playlists, "me", P) == []

    def test_rejects_empty_input(self):
        assert planner.find_split_playlists([], "me", P) == []

    def test_accepts_my_playlists_with_our_names(self):
        mine = {"id": "a", "name": "Liked-Tracks-1", "owner_id": "me"}
        other = {"id": "b", "name": "Road Trip", "owner_id": "me"}
        assert planner.find_split_playlists([mine, other], "me", P) == [mine]


class TestPlaylistsNeeded:
    """playlists_needed computes ceil(count / 100)."""

    def test_rejects_negative_count(self):
        with pytest.raises(ValueError):
            planner.playlists_needed(-1)

    @pytest.mark.parametrize("count, expected", [
        (0, 0), (1, 1), (99, 1), (100, 1), (101, 2), (200, 2), (201, 3), (1000, 10),
    ])
    def test_counts(self, count, expected):
        assert planner.playlists_needed(count) == expected


class TestDealRoundRobin:
    """deal_round_robin shuffles, then deals one track at a time."""

    def test_empty_input_gives_no_playlists(self):
        assert planner.deal_round_robin([], random.Random(1)) == []

    @pytest.mark.parametrize("count", [1, 99, 100, 101, 199, 200, 201, 250, 999, 1000, 1001])
    def test_no_playlist_exceeds_the_limit_and_no_track_is_lost(self, count):
        tracks = [f"t{i}" for i in range(count)]
        groups = planner.deal_round_robin(tracks, random.Random(count))
        assert len(groups) == planner.playlists_needed(count)
        assert all(0 < len(g) <= planner.MAX_PER_PLAYLIST for g in groups)
        assert max(map(len, groups)) - min(map(len, groups)) <= 1
        dealt = [t for g in groups for t in g]
        assert sorted(dealt) == sorted(tracks)

    def test_101_tracks_split_51_and_50(self):
        groups = planner.deal_round_robin([f"t{i}" for i in range(101)], random.Random(0))
        assert [len(g) for g in groups] == [51, 50]

    def test_deals_one_at_a_time_in_shuffled_order(self):
        tracks = [f"t{i}" for i in range(250)]
        shuffled = list(tracks)
        random.Random(5).shuffle(shuffled)
        groups = planner.deal_round_robin(tracks, random.Random(5))
        assert groups[0][:2] == [shuffled[0], shuffled[3]]
        assert groups[1][:2] == [shuffled[1], shuffled[4]]
        assert groups[2][:2] == [shuffled[2], shuffled[5]]

    def test_same_seed_gives_same_split(self):
        tracks = [f"t{i}" for i in range(300)]
        first = planner.deal_round_robin(tracks, random.Random(42))
        second = planner.deal_round_robin(tracks, random.Random(42))
        assert first == second

    def test_shuffle_changes_the_order(self):
        tracks = [f"t{i}" for i in range(300)]
        groups = planner.deal_round_robin(tracks, random.Random(42))
        assert groups[0][:10] != tracks[0:30:3]

    def test_does_not_change_the_input_list(self):
        tracks = [f"t{i}" for i in range(10)]
        planner.deal_round_robin(tracks, random.Random(3))
        assert tracks == [f"t{i}" for i in range(10)]


class TestFindChanges:
    """find_changes compares Liked Songs with the state file."""

    def test_no_changes(self):
        changes = planner.find_changes(["b", "a"], {"a", "b"})
        assert changes.added == [] and changes.removed == []

    def test_empty_liked_songs_removes_everything(self):
        changes = planner.find_changes([], {"a", "b"})
        assert changes.added == [] and changes.removed == ["a", "b"]

    def test_added_comes_back_oldest_first(self):
        # Spotify returns newest first: c was liked last, x before it.
        changes = planner.find_changes(["c", "x", "a"], {"a"})
        assert changes.added == ["x", "c"]

    def test_repeated_ids_count_once(self):
        changes = planner.find_changes(["n", "n", "a"], {"a"})
        assert changes.added == ["n"]

    def test_removed_is_sorted(self):
        changes = planner.find_changes([], {"z", "m", "a"})
        assert changes.removed == ["a", "m", "z"]


class TestPlanAdditions:
    """plan_additions picks the lowest-numbered playlist with space."""

    def test_no_new_tracks_gives_empty_plan(self):
        plan = planner.plan_additions({1: 50}, [])
        assert plan.by_playlist == {} and plan.new_playlist_numbers == []

    def test_skips_a_full_playlist(self):
        plan = planner.plan_additions({1: 100, 2: 99}, ["x"])
        assert plan.by_playlist == {2: ["x"]}
        assert plan.new_playlist_numbers == []

    def test_lowest_number_with_space_wins(self):
        plan = planner.plan_additions({3: 10, 1: 10, 2: 10}, ["x"])
        assert plan.by_playlist == {1: ["x"]}

    def test_fills_one_playlist_to_the_limit_before_the_next(self):
        plan = planner.plan_additions({1: 98, 2: 0}, ["x", "y", "z"])
        assert plan.by_playlist == {1: ["x", "y"], 2: ["z"]}

    def test_all_full_creates_next_number(self):
        plan = planner.plan_additions({1: 100, 2: 100}, ["x"])
        assert plan.by_playlist == {3: ["x"]}
        assert plan.new_playlist_numbers == [3]

    def test_next_number_follows_the_highest_even_with_a_gap(self):
        plan = planner.plan_additions({1: 100, 4: 100}, ["x"])
        assert plan.new_playlist_numbers == [5]

    def test_no_playlists_creates_number_one(self):
        plan = planner.plan_additions({}, ["x"])
        assert plan.by_playlist == {1: ["x"]}
        assert plan.new_playlist_numbers == [1]

    def test_fills_a_new_playlist_before_it_makes_another(self):
        new = [f"t{i}" for i in range(150)]
        plan = planner.plan_additions({1: 100}, new)
        assert plan.new_playlist_numbers == [2, 3]
        assert plan.by_playlist[2] == new[:100]
        assert plan.by_playlist[3] == new[100:]

    def test_does_not_change_the_input_sizes(self):
        sizes = {1: 99}
        planner.plan_additions(sizes, ["x", "y"])
        assert sizes == {1: 99}


class TestPlanRemovals:
    """plan_removals groups removed tracks by their playlist."""

    def test_rejects_a_track_the_state_does_not_know(self):
        with pytest.raises(KeyError):
            planner.plan_removals({"a": 1}, ["zzz"])

    def test_empty_input(self):
        assert planner.plan_removals({"a": 1}, []) == {}

    def test_groups_by_playlist(self):
        owner_of = {"a": 1, "b": 2, "c": 1}
        assert planner.plan_removals(owner_of, ["a", "b", "c"]) == {1: ["a", "c"], 2: ["b"]}


def found(number, track_ids, pid=None):
    return {"id": pid or f"p{number}", "name": planner.playlist_name(number, P), "track_ids": track_ids}


class TestRebuildFromPlaylistsRejects:
    """rebuild_from_playlists must stop when it cannot build a state it can trust."""

    def test_no_playlists(self):
        with pytest.raises(planner.RecoveryError, match="no playlists named Liked-Tracks-<number>"):
            planner.rebuild_from_playlists([], P)

    def test_two_playlists_with_one_name(self):
        with pytest.raises(planner.RecoveryError, match="pA.*pB"):
            planner.rebuild_from_playlists([found(1, ["a"], "pA"), found(1, ["b"], "pB")], P)

    def test_playlist_over_the_limit(self):
        with pytest.raises(planner.RecoveryError, match="Liked-Tracks-2 holds 101"):
            planner.rebuild_from_playlists([found(1, ["a"]), found(2, [f"t{i}" for i in range(101)])], P)

    def test_name_that_is_not_ours(self):
        with pytest.raises(ValueError):
            planner.rebuild_from_playlists([{"id": "x", "name": "Liked-Tracks-1 old", "track_ids": []}], P)


class TestRebuildFromPlaylistsAccepts:
    def test_sorts_by_number_and_keeps_gaps(self):
        result = planner.rebuild_from_playlists([found(3, ["c"]), found(1, ["a"])], P)
        assert [(p["number"], p["track_ids"]) for p in result.playlists] == [(1, ["a"]), (3, ["c"])]
        assert result.warnings == []

    def test_exactly_100_tracks(self):
        result = planner.rebuild_from_playlists([found(1, [f"t{i}" for i in range(100)])], P)
        assert len(result.playlists[0]["track_ids"]) == 100

    def test_101_entries_with_one_repeat_fit(self):
        tracks = [f"t{i}" for i in range(100)] + ["t5"]
        result = planner.rebuild_from_playlists([found(1, tracks)], P)
        assert len(result.playlists[0]["track_ids"]) == 100

    def test_track_twice_in_one_playlist_is_kept_once_with_a_warning(self):
        result = planner.rebuild_from_playlists([found(1, ["a", "b", "a"])], P)
        assert result.playlists[0]["track_ids"] == ["a", "b"]
        assert any("a" in w and "Liked-Tracks-1" in w for w in result.warnings)

    def test_track_in_two_playlists_stays_in_the_lower_number(self):
        result = planner.rebuild_from_playlists([found(2, ["x", "b"]), found(1, ["a", "x"])], P)
        assert result.playlists[0]["track_ids"] == ["a", "x"]
        assert result.playlists[1]["track_ids"] == ["b"]
        assert any("Liked-Tracks-1" in w and "Liked-Tracks-2" in w for w in result.warnings)

    def test_empty_playlist_is_kept(self):
        result = planner.rebuild_from_playlists([found(1, [])], P)
        assert result.playlists == [{"number": 1, "id": "p1", "name": "Liked-Tracks-1", "track_ids": []}]


class TestCustomPrefixRejects:
    """A custom prefix must match only its own names."""

    @pytest.mark.parametrize("prefix, name", [
        ("Mix.Tape", "MixXTape-1"),          # . must be a plain dot, not any character
        ("Mix+", "Mixx-1"),                  # + must be a plain plus
        ("Liked-Tracks", "Liked-Tracks-Old-1"),
        ("Liked", "Liked-Tracks-1"),          # a shorter prefix must not match a longer name
        ("Liked-Tracks-Extra", "Liked-Tracks-1"),
        ("Workout", "Liked-Tracks-1"),
        (P, "Workout-1"),
        ("Workout", "workout-1"),
    ])
    def test_rejects(self, prefix, name):
        assert planner.playlist_number(name, prefix) is None

    def test_find_split_playlists_uses_the_prefix(self):
        playlists = [
            {"id": "a", "name": "Liked-Tracks-1", "owner_id": "me"},
            {"id": "b", "name": "Workout-1", "owner_id": "me"},
        ]
        assert [p["id"] for p in planner.find_split_playlists(playlists, "me", "Workout")] == ["b"]


class TestCustomPrefixAccepts:
    @pytest.mark.parametrize("prefix, name, number", [
        ("Mix.Tape", "Mix.Tape-1", 1),
        ("Mix+", "Mix+-12", 12),
        ("My Mix", "My Mix-3", 3),
        ("Workout", "Workout-40", 40),
    ])
    def test_accepts(self, prefix, name, number):
        assert planner.playlist_number(name, prefix) == number

    def test_name_uses_the_prefix(self):
        assert planner.playlist_name(3, "Workout") == "Workout-3"

    def test_rebuild_uses_the_prefix(self):
        result = planner.rebuild_from_playlists(
            [{"id": "p1", "name": "Workout-1", "track_ids": ["a"]}], "Workout")
        assert result.playlists[0]["name"] == "Workout-1"

    def test_no_playlists_message_names_the_prefix(self):
        with pytest.raises(planner.RecoveryError, match="Workout-<number>"):
            planner.rebuild_from_playlists([], "Workout")
