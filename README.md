# liked_splitter

liked_splitter copies your Spotify Liked Songs into private playlists.
Each playlist holds a maximum of 100 tracks.
The playlist names are `Liked-Tracks-1`, `Liked-Tracks-2`, and so on.
You can change the first part of the name. Refer to "Settings".

The tool keeps a JSON file that is named the state file.
The state file records which track is in which playlist.
The tool uses the state file to keep the playlists the same as Liked Songs.

## Why this tool exists

The Spotify app on the Apple Watch has a limit of 100 songs for each playlist.
For Liked Songs, the watch shows only 100 songs.
To play the other songs in Liked Songs, the watch must stream them.
Streaming needs a cellular or a Wi-Fi connection.
Thus you cannot play all your Liked Songs on the watch without a connection.

This tool copies Liked Songs into playlists of 100 songs or fewer.
Each playlist is in the limit of the watch.
Thus the watch can show all the songs in each playlist.

You can sync each playlist to the watch, one playlist at a time.
After the sync, the watch plays the songs without a connection.
Sync all the playlists to put all your Liked Songs on the watch.

The default folder name `smartwatch` comes from this purpose.

## Requirements

- Python 3.10 or a later version.
- uv, the Python package and project tool. Refer to https://docs.astral.sh/uv/.
- A Spotify app in the Spotify developer dashboard. Refer to "Prepare a Spotify app".
- An active Spotify Premium plan on the account that owns the Spotify app.
  Spotify requires this plan for apps in Development Mode.

## Prepare a Spotify app

The tool needs a Spotify app. The app gives the tool a Client ID and a Client Secret.

The Spotify developer dashboard shows your apps: https://developer.spotify.com/dashboard

Open the dashboard and log in with your Spotify account.
If the dashboard shows an app that you want to use, do "Use an existing app".
If the dashboard shows no app, do "Make a new app".

### Make a new app

1. In the dashboard, click **Create app**.
2. In **App name**, type a name. For example, type `liked-splitter`.
   Spotify shows this name when you log in to the tool.
3. In **App description**, type a description. For example, type `Splits my Liked Songs into playlists`.
4. In **Redirect URIs**, type `http://127.0.0.1:8888/callback`.
5. Click **Add**.
6. If the form asks which APIs the app uses, select **Web API**.
7. Select the **Developer Terms of Service** checkbox.
8. Click **Save**.

Spotify then shows the overview page of the new app.
Do the procedure "Copy the Client ID and the Client Secret".

### Use an existing app

1. In the dashboard, click the name of the app.
2. Click **Settings**.
3. Find the **Redirect URIs** list.
4. If the list contains `http://127.0.0.1:8888/callback`, go to "Copy the Client ID and the Client Secret".
5. Click **Edit**.
6. In **Redirect URIs**, type `http://127.0.0.1:8888/callback`.
7. Click **Add**.
8. Go to the bottom of the page, then click **Save**.

CAUTION: If you do not click **Save**, Spotify does not keep the redirect URI.
The login then fails with the message `redirect_uri: Not matching configuration`.

### Copy the Client ID and the Client Secret

1. In the dashboard, click the name of the app.
2. Click **Settings**.
3. Copy the value of **Client ID**.
4. Click **View client secret**.
5. Copy the value of **Client Secret**.

CAUTION: Do not show the Client Secret to other persons.
If another person sees the Client Secret, open the app overview page, then click **Rotate**.
Spotify then makes a new Client Secret. Write the new value in the `.env` file.

### Rules for the redirect URI

- The redirect URI in the dashboard must be the same as the redirect URI of the tool.
  Each character must agree.
- Use `127.0.0.1`. Spotify does not accept `localhost`.
- Use `http`. Spotify accepts `http` only for local addresses, for example `127.0.0.1`.
- Do not add a slash at the end. The tool does not send a slash at the end.

The tool uses `http://127.0.0.1:8888/callback`.
To use a different redirect URI, write it in the `.env` file as `REDIRECT_URI`.

### Limits

- One developer account can have a maximum of 25 apps.
- A new app is in Development Mode. Development Mode limits the number of users.
  You own the app, so you can log in.

## Install the tool

1. Do the procedure "Prepare a Spotify app".
2. In the project folder, make a file with the name `.env`.
3. Write your Client ID and your Client Secret in the `.env` file:

   ```
   CLIENT_ID = <your client id>
   CLIENT_SECRET = <your client secret>
   ```

4. Install the tool and the packages that it uses:

   ```bash
   uv sync
   ```

5. Make sure that Spotify accepts your keys:

   ```bash
   uv run liked-splitter check-credentials
   ```

Step 4 makes the `.venv` folder and installs the exact package versions from `uv.lock`.
Run the commands in this README from the project folder.

To run the tool from a different folder, give the project folder to uv:

```bash
uv run --project /path/to/spotify_labs liked-splitter update
```

## Settings

The tool reads its settings from the `.env` file in the project folder.

| Setting | Default | Purpose |
|---|---|---|
| `CLIENT_ID` | None. You must set it. | The Client ID of your Spotify app. |
| `CLIENT_SECRET` | None. You must set it. | The Client Secret of your Spotify app. |
| `REDIRECT_URI` | `http://127.0.0.1:8888/callback` | The address that Spotify returns to after you log in. |
| `STATE_FILE` | `liked_tracks_state.json` in the project folder | The path of the state file. Refer to "The state file". |
| `PLAYLIST_PREFIX` | `Liked-Tracks` | The first part of each playlist name. |
| `PLAYLIST_FOLDER` | `smartwatch` | The folder for the playlists. Refer to "Put the playlists in a folder". |

A value in the `.env` file has priority over an environment variable with the same name.
An empty value in the `.env` file has the same result as no value.

`REDIRECT_URI` must be the same as the redirect URI in the Spotify developer dashboard.

## Log in to Spotify

The first `create`, `update`, or `recover` command opens a browser.
Log in to Spotify in the browser, then accept the access request.
The tool asks for permission to:

- Read your Liked Songs.
- Read your private playlists.
- Change your private playlists.

The tool keeps the login in the file `.spotify_token_cache` in the project folder.
The next commands use this file and do not open a browser.

## Commands

| Command | What it does | Changes Spotify |
|---|---|---|
| `check-credentials` | Tests the keys and the saved login. | No |
| `create` | Makes the playlists from the start. | Yes |
| `update` | Adds new likes and removes old likes. | Yes |
| `recover` | Makes a new state file from the playlists. | No |

Each command except `check-credentials` accepts these options:

- `--dry-run` shows the changes, but does not make them.
- `--state-file <path>` sets the path of the state file.

Each command except `check-credentials` shows its settings first:

```
State file: /Users/you/spotify/liked_tracks_state.json
Playlist names: Liked-Tracks-<number>. Folder: smartwatch.
```

## Check the credentials

```bash
uv run liked-splitter check-credentials
```

This command does these checks:

1. It asks Spotify for an app token with `CLIENT_ID` and `CLIENT_SECRET`.
2. If a saved login exists, it tests the saved login. It also shows the name of the Spotify user.

This command does not open a browser.
If the saved login is expired, Spotify gives a new login. The tool saves it in `.spotify_token_cache`.
The command writes no other file.
It does not test `REDIRECT_URI`. Spotify tests the redirect URI only when you log in.

| Message | Meaning | Action |
|---|---|---|
| `OK: Spotify accepted CLIENT_ID and CLIENT_SECRET.` | The keys are correct. | None. |
| `FAIL: Spotify rejected CLIENT_ID or CLIENT_SECRET` | A key is not correct. | Copy the keys again from the dashboard. |
| `No saved login.` | You did not log in yet. | None. The next command opens a browser. |
| `OK: the saved login works` | The saved login is correct. | None. |
| `FAIL: the saved login does not work.` | The saved login is expired, revoked, or incomplete. | Delete `.spotify_token_cache`. The next command opens a browser. |

The command stops with exit status 1 if a check fails. Otherwise the exit status is 0.

## Create the playlists

1. Show the changes before you make them:

   ```bash
   uv run liked-splitter create --dry-run
   ```

2. Make the playlists:

   ```bash
   uv run liked-splitter create
   ```

The `create` command does these steps:

1. It reads all the tracks in Liked Songs.
   It ignores local files and podcast episodes.
2. It divides the number of tracks by 100, then rounds up. The result is the number of playlists.
3. It puts the tracks in a random order.
4. It gives one track to each playlist in turn, until no tracks remain.
5. It makes each private playlist, adds its tracks, and saves the state file.

The `create` command stops if a playlist with the prefix already exists.
It also stops if the state file already exists.

CAUTION: The `--force` option deletes playlists. Do a dry run first.

To start again, use the `--force` option:

```bash
uv run liked-splitter create --force
```

The `--force` option deletes only playlists that you own and that agree with one of these conditions:

- The name is the prefix, then a dash, then a number.
- The state file records the playlist.

The second condition removes old playlists after you change the prefix.

The `--force` option stops if Spotify returns no Liked Songs.
This prevents the deletion of all playlists by a wrong account.

Use `--seed <number>` to get the same random order each time.

## Update the playlists

1. Show the changes before you make them:

   ```bash
   uv run liked-splitter update --dry-run
   ```

2. Make the changes:

   ```bash
   uv run liked-splitter update
   ```

The `update` command does these steps:

1. It compares Liked Songs with the state file.
2. It removes each track that you no longer like from its playlist.
3. It adds each new track to the playlist with the lowest number that has space.
   It adds the oldest like first.
4. If all playlists are full, it makes the next playlist and fills it.

An empty playlist stays. New likes fill it again.

The `update` command does not read the tracks in the playlists.
If you add or remove tracks in a playlist by hand, the tool does not know.

The `update` command reads the list of your playlists:

- If you delete a playlist, the tool removes it from the state file.
  Its tracks go to other playlists that have space.
- If an earlier command stopped after it made a playlist, the tool uses that playlist again.
  It does not make a second playlist with the same name.

Before the tool adds a track to a playlist, it removes that track from the playlist.
Thus an earlier command that stopped does not cause a track to show two times.

The `update` command stops in these conditions:

- Spotify returns no Liked Songs, but the state file has tracks.
  Make sure that you use the correct Spotify account.
- `PLAYLIST_PREFIX` is not the same as the prefix in the state file.
  Set `PLAYLIST_PREFIX` back to the old prefix.
  Or, run `create --force` to make new playlists with the new prefix.

## Recover a lost state file

Use the `recover` command if the state file is lost or deleted.
The `recover` command makes a new state file from your playlists.
It does not make, change, or delete playlists.

1. Show the result before you write the file:

   ```bash
   uv run liked-splitter recover --dry-run
   ```

2. Write the state file:

   ```bash
   uv run liked-splitter recover
   ```

3. Add the likes and remove the old likes since the state file was lost:

   ```bash
   uv run liked-splitter update
   ```

The `recover` command finds the playlists that you own with the prefix from `PLAYLIST_PREFIX`.
Then it reads the tracks in each playlist.

The `recover` command stops, and does not write a file, in these conditions:

| Condition | Action |
|---|---|
| The state file exists. | Use `--force` to replace the state file. |
| You own no playlists with the prefix. | Make sure that `PLAYLIST_PREFIX` is correct, or run `create`. |
| Two playlists have the same name. | The tool shows the two IDs. Delete one playlist in Spotify, then run `recover` again. |
| A playlist has more than 100 different tracks. | Remove tracks from the playlist in Spotify, then run `recover` again. |

The `recover` command shows a warning, and records the track one time, in these conditions:

- A track is in one playlist two or more times.
- A track is in two playlists.
  The tool records the track in the playlist with the lower number.
  The other copy stays in Spotify.

## Put the playlists in a folder

The Spotify Web API cannot make folders. It cannot move playlists into folders.
The Spotify desktop app can do this, because it uses private Spotify servers.

Thus the tool makes the playlists in your main list of playlists.
Each time the tool makes playlists, it shows which playlists to move:

```
Spotify's Web API cannot put playlists in folders. In the Spotify desktop app, move these playlists into the folder 'smartwatch': Liked-Tracks-1, Liked-Tracks-2
```

1. In the Spotify desktop app, make a folder with the name from `PLAYLIST_FOLDER`.
2. Move each playlist from the message into the folder.

## Change the prefix

`PLAYLIST_PREFIX` sets the first part of each playlist name.
The tool adds a dash and a number.
For example, the prefix `Workout` gives `Workout-1`, `Workout-2`, and so on.

The state file records the prefix.
If you change the prefix after `create`, the `update` command stops.

To use a new prefix with existing playlists:

1. Write the new prefix in the `.env` file.
2. Run this command:

   ```bash
   uv run liked-splitter create --force
   ```

## The state file

The tool finds the path of the state file in this order:

1. The `--state-file <path>` option. A relative path starts from the current folder.
2. `STATE_FILE` in the `.env` file. A relative path starts from the project folder.
3. A `STATE_FILE` environment variable, if the `.env` file does not set it.
4. `liked_tracks_state.json` in the project folder.

If the path is an existing folder, the tool uses `liked_tracks_state.json` in that folder.
The tool changes `~` to your home folder.
The folder must exist before you run `create`.

The `.env` file and `.spotify_token_cache` are always in the project folder.

This is an example of a state file:

```json
{
  "version": 1,
  "playlist_prefix": "Liked-Tracks",
  "max_per_playlist": 100,
  "playlists": [
    {
      "number": 1,
      "id": "<spotify playlist id>",
      "name": "Liked-Tracks-1",
      "space_left": 16,
      "track_ids": ["<spotify track id>"]
    }
  ]
}
```

The tool uses only the `track_ids` lists to know the contents of a playlist.
The tool writes `space_left` for you to read. It calculates `space_left` again each time.

The tool saves the state file after each change to a playlist.
It writes a temporary file first, then gives it the correct name.
Thus a stop during a save does not damage the state file.

## Spotify API limits

Spotify changed its Web API for Development Mode apps in February 2026.
The tool uses only endpoints that operate after this change.
The list of endpoints is at the top of `liked_splitter/spotify_client.py`.

## Run the tests

```bash
uv run pytest
```

The tests use a copy of Spotify that is in memory. They do not connect to Spotify.
