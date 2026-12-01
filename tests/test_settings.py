"""Tests for reading settings and choosing the state file path."""

from pathlib import Path

import pytest

from liked_splitter import cli, settings
from liked_splitter.settings import STATE_FILE_NAME, load_settings, resolve_state_file


@pytest.fixture
def clean_env(monkeypatch):
    for key in ("STATE_FILE", "CLIENT_ID", "CLIENT_SECRET", "REDIRECT_URI"):
        monkeypatch.delenv(key, raising=False)


def env_file(folder, text):
    path = folder / ".env"
    path.write_text(text, encoding="utf-8")
    return path


class TestResolveStateFileRejects:
    """Values that must not move the state file."""

    def test_empty_setting_uses_the_default(self, tmp_path, clean_env):
        found = load_settings(env_file(tmp_path, "STATE_FILE =\n"))
        assert resolve_state_file(None, found) == settings.DEFAULT_STATE_FILE

    def test_missing_env_file_uses_the_default(self, tmp_path, clean_env):
        found = load_settings(tmp_path / "no.env")
        assert resolve_state_file(None, found) == settings.DEFAULT_STATE_FILE

    def test_shell_variable_loses_to_the_env_file(self, tmp_path, clean_env, monkeypatch):
        monkeypatch.setenv("STATE_FILE", str(tmp_path / "shell.json"))
        found = load_settings(env_file(tmp_path, f"STATE_FILE = {tmp_path / 'file.json'}\n"))
        assert resolve_state_file(None, found) == tmp_path / "file.json"

    def test_env_file_loses_to_the_flag(self, tmp_path, clean_env):
        found = load_settings(env_file(tmp_path, f"STATE_FILE = {tmp_path / 'file.json'}\n"))
        assert resolve_state_file(tmp_path / "flag.json", found) == tmp_path / "flag.json"

    def test_relative_setting_is_not_read_from_the_current_folder(self, tmp_path, clean_env, monkeypatch):
        project = tmp_path / "project"
        project.mkdir()
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        monkeypatch.chdir(elsewhere)
        found = load_settings(env_file(project, "STATE_FILE = data/state.json\n"))
        assert resolve_state_file(None, found) == project / "data" / "state.json"

    def test_empty_flag_is_an_error(self, capsys):
        with pytest.raises(SystemExit) as stopped:
            cli.build_parser().parse_args(["update", "--state-file", ""])
        assert stopped.value.code == 2
        assert "must not be empty" in capsys.readouterr().err


class TestResolveStateFileAccepts:
    def test_setting_with_a_full_path(self, tmp_path, clean_env):
        found = load_settings(env_file(tmp_path, f"STATE_FILE = {tmp_path / 'mine.json'}\n"))
        assert resolve_state_file(None, found) == tmp_path / "mine.json"

    def test_shell_variable_when_env_file_has_none(self, tmp_path, clean_env, monkeypatch):
        monkeypatch.setenv("STATE_FILE", str(tmp_path / "shell.json"))
        found = load_settings(env_file(tmp_path, "CLIENT_ID = x\n"))
        assert resolve_state_file(None, found) == tmp_path / "shell.json"

    def test_setting_with_a_folder_adds_the_file_name(self, tmp_path, clean_env):
        folder = tmp_path / "spotify"
        folder.mkdir()
        found = load_settings(env_file(tmp_path, f"STATE_FILE = {folder}\n"))
        assert resolve_state_file(None, found) == folder / STATE_FILE_NAME

    def test_flag_with_a_folder_adds_the_file_name(self, tmp_path, clean_env):
        found = load_settings(tmp_path / "no.env")
        assert resolve_state_file(tmp_path, found) == tmp_path / STATE_FILE_NAME

    def test_path_that_does_not_exist_is_a_file_path(self, tmp_path, clean_env):
        found = load_settings(env_file(tmp_path, f"STATE_FILE = {tmp_path / 'later'}\n"))
        assert resolve_state_file(None, found) == tmp_path / "later"

    def test_home_folder_is_expanded(self, tmp_path, clean_env, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        found = load_settings(env_file(tmp_path, "STATE_FILE = ~/state.json\n"))
        assert resolve_state_file(None, found) == tmp_path / "state.json"
        assert resolve_state_file(Path("~/flag.json"), found) == tmp_path / "flag.json"

    def test_relative_flag_stays_relative_to_the_current_folder(self, tmp_path, clean_env):
        found = load_settings(tmp_path / "no.env")
        assert resolve_state_file(Path("here.json"), found) == Path("here.json")


class TestMainUsesTheSetting:
    def test_update_reads_the_state_file_named_in_env(self, tmp_path, clean_env, capsys):
        target = tmp_path / "data" / "state.json"
        env = env_file(tmp_path, "STATE_FILE = data/state.json\n")
        status = cli.main(["update"], client_factory=lambda: None, env_file=env)
        assert status == 1
        assert str(target) in capsys.readouterr().err

    def test_each_run_prints_the_state_file_path(self, tmp_path, clean_env, capsys):
        env = env_file(tmp_path, "STATE_FILE = data/state.json\n")
        cli.main(["update"], client_factory=lambda: None, env_file=env)
        assert f"State file: {tmp_path / 'data' / 'state.json'}" in capsys.readouterr().out


class TestPlaylistSettings:
    """PLAYLIST_PREFIX and PLAYLIST_FOLDER come from .env, with defaults."""

    def test_missing_values_use_the_defaults(self, tmp_path, clean_env, monkeypatch):
        monkeypatch.delenv("PLAYLIST_PREFIX", raising=False)
        monkeypatch.delenv("PLAYLIST_FOLDER", raising=False)
        found = load_settings(env_file(tmp_path, "CLIENT_ID = x\n"))
        assert found.playlist_prefix() == "Liked-Tracks"
        assert found.playlist_folder() == "smartwatch"

    def test_empty_values_use_the_defaults(self, tmp_path, clean_env, monkeypatch):
        monkeypatch.delenv("PLAYLIST_PREFIX", raising=False)
        monkeypatch.delenv("PLAYLIST_FOLDER", raising=False)
        found = load_settings(env_file(tmp_path, "PLAYLIST_PREFIX =\nPLAYLIST_FOLDER =\n"))
        assert found.playlist_prefix() == "Liked-Tracks"
        assert found.playlist_folder() == "smartwatch"

    def test_env_file_wins_over_shell(self, tmp_path, clean_env, monkeypatch):
        monkeypatch.setenv("PLAYLIST_PREFIX", "FromShell")
        monkeypatch.setenv("PLAYLIST_FOLDER", "FromShell")
        found = load_settings(env_file(tmp_path, "PLAYLIST_PREFIX = Workout\nPLAYLIST_FOLDER = Gym\n"))
        assert found.playlist_prefix() == "Workout"
        assert found.playlist_folder() == "Gym"

    def test_spaces_inside_a_value_are_kept(self, tmp_path, clean_env, monkeypatch):
        monkeypatch.delenv("PLAYLIST_FOLDER", raising=False)
        found = load_settings(env_file(tmp_path, "PLAYLIST_FOLDER = My Watch\n"))
        assert found.playlist_folder() == "My Watch"
