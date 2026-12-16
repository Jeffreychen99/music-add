# music-add

A local Mac web app that finds song audio, suggests **title, artist, and genre**, lets you visually trim/fade it, normalizes loudness, and imports an MP3 into Music. No LLMs, API keys, or hosted service. The application uses Python's standard library; FFmpeg/ffprobe and yt-dlp are external tools.

## Run

```sh
cd path/to/music-add
./music-add doctor
./music-add
```

Requires Python 3.8+ and `ffmpeg`, `ffprobe`, and `yt-dlp` on PATH. The launcher prefers this project's `.venv` when available, including its updated downloader. Install missing audio tools with `brew install ffmpeg yt-dlp`. Update yt-dlp through its original installer when YouTube changes; some YouTube formats also require the JavaScript runtime described in yt-dlp's documentation.

Running `./music-add` starts the web app at **http://127.0.0.1:8765** and opens your browser. Keep the terminal running; Ctrl+C stops the app. Use `./music-add serve --port 8766 --no-browser` to change the port or open the browser yourself. The server binds only to this Mac’s loopback address.

To install a command usable from anywhere, run `python3 -m pip install -e .`. The package also runs with `python3 -m music_add` from this directory.

## Web flow

The interface has two focused screens:

1. **Load a video:** paste a YouTube video URL to open that exact video in the editor, or open a local audio file.
2. **Edit and save:** drag the waveform handles or enter exact start/end times. Zoom in for fine adjustments. Use the suggested silence trim or keep the original boundaries. Set optional fades and press the play button to preview your edit—including fades. Compare with the original when needed.

Song details and playlist selection sit beside the waveform. **Add to Music** processes and imports the song; **Save MP3 only** skips import. Duplicate confirmation appears only when needed. Downloading, analysis, previews and saving run in the background with progress/errors shown in the page.

Apple catalog and MusicBrainz suggestions follow your saved library naming/genre conventions where possible. They are suggestions, not proof of identity. A pasted YouTube link always stays a single video, ignoring radio/playlist parameters. Artist/genre overlap prefills the recommended playlist; it does not analyze musical style.

Local files are uploaded only to the server running on your Mac (maximum 150 MB). Your originals stay in `Sources/`. Waveform/preview sessions are temporary and end when the server stops; finished files/history are retained. Reloading an open editor restores its audio but resets unsaved edits.

## Optional terminal commands

```sh
./music-add add "Artist Song"
./music-add add "https://www.youtube.com/watch?v=VIDEO_ID"
./music-add add "/path/to/song.m4a" --title "Song" --artist "Artist" --genre "Jazz"
./music-add add "Artist Song" --no-import
./music-add analyze "/path/to/song.mp3" "/path/to/reference.mp3"
./music-add library scan
./music-add library summary
./music-add history
```

The previous terminal workflow remains available with `add`; arguments prefill its prompts. `--playlist` selects an exact existing playlist name. `--no-import` saves an MP3 without changing Music. `--offline` skips external metadata catalogs; remote YouTube sources still need internet. Local-file processing needs no network. The Music index refreshes when the web app opens or searches; a separate `library scan` is available too.

## Audio processing

Default loudness is **−16 LUFS integrated**, with a **−1.5 dBTP** peak ceiling. One uniform gain preserves relative quiet/loud passages. If peaks prevent the target, the track stays quieter instead of being compressed. The encoded MP3 is measured again and gain reduced if necessary. Use `--target -18 --peak -2` to change targets. Existing Music Sound Check and track-volume settings can affect playback independently.

Boundary detection finds silence below −50 dB lasting at least 0.8 seconds. Suggested trims leave 150 ms before detected audio and 250 ms after. Near-edge pauses and differences from a known recording duration are flagged for listening. This does **not** identify speech, applause, effects, or artistic intent.

The editor shows a suggested edge-silence trim, or recommends keeping the full audio if no silence is found. Use the suggestion button to move the handles, or set boundaries yourself. No cut or fade changes the original. Fade durations default to zero and must fit within the kept segment.

The play button previews the selected region and renders fades when needed. **Original** plays the unedited source for comparison. Exact times accept seconds, M:SS, or H:MM:SS. **Reset edits** restores the full track with no fades.

Processing order is **trim → fade → loudness normalization → MP3 encoding**. Effects mixed into music generally require finding a cleaner source.

## Files and recovery

Data lives in `~/Music/Music Add/`, configurable with `MUSIC_ADD_HOME`:

- `Tracks/`: finished MP3s. Keep these in place so Music can reference them.
- `Sources/`: retained downloaded/uploaded originals, including after review cancellation. Local originals are never changed.
- `library.json`: local track/playlist snapshot.
- `history.json`: saved paths, source identities, trim/fade settings, loudness measurements, and Music import status.

A finished file and pending history record are saved **before** calling Music. If automation fails or is interrupted, check `history` and Music before retrying: the import may have partially succeeded. The saved MP3 can be imported manually. No automatic retry adds a potentially duplicate track.

Imports run under an exclusive file lock. Duplicate checks compare artist/title and source identity against the library snapshot and tool history. JSON saves are atomic. macOS may request Music automation permission on the first scan/import; the tool never edits Music's database directly.

Search terms/video identifiers go to YouTube, Apple's catalog, and MusicBrainz as needed. Your library index stays local. Download only material you are authorized to download.

## Development

```sh
python3 -m pip install -e '.[dev]'
python3 -m unittest discover -s tests -v
ruff check music_add tests
ruff format --check music_add tests
```

Code is organized by responsibility:

- `web.py`, `web_jobs.py`, `static/`: localhost HTTP interface, background jobs, and browser editor.
- `cli.py`: launch/command dispatch; `workflow.py`: terminal import coordination.
- `metadata.py`, `youtube.py`: catalog suggestions and video discovery/download.
- `library.py`: library naming/genre conventions and playlist selection.
- `music.py`, `music.applescript`: macOS Music integration.
- `audio.py`, `review.py`: audio operations and interactive boundary review.
- `menu.py`: terminal interaction; `storage.py`: atomic persistence and import locking.
- `core.py`: shared process/text helpers.

Tests use synthetic audio, mocked network/Music operations, and real pseudo-terminals. They cover tags, loudness, trims/fades, menus, HTTP authentication/range playback, browser-job processing, cancellation, import failure recovery, locking, and atomic writes without downloading tracks or changing Music.

The reserved video `Cr8K88UcO0s` remains untouched. Live downloading/processing/Music import was previously verified with `O2vkAvYboZk` (Potholderz by MF DOOM); cleanup validation uses offline fixtures.


## Music discovery

An optional ignored `preferences.local.json` in the project root can set
`spotify_playlist_id` and a `roles` object mapping `never_suggest`, `japanese_music`
and `immersion` to arrays of playlist names. Immersion imports skip shuffle.
Without configuration the app uses ordinary playlists and skips the default Spotify feed.


The home page offers three small sections: **Similar** (unowned songs from recently added artists), **For you** (different artists from Apple charts in your recent genres), and **From Spotify** (the configured public Spotify playlist). Each pick explains its source and has a Listen link plus Find on YouTube, where you can choose a video and paste its URL. Picks refresh around the song being converted and after saving; the panel collapses during editing. Finish or leave the current edit before starting another recommendation.

Recommendations use actual Music date-added values and local import history. Existing tracks and the current conversion are excluded. This is deterministic catalog discovery, without an LLM, API key, or Spotify login. Spotify exposes up to 100 tracks through its public embed; this may be only part of the playlist. Public feeds are cached locally (Spotify for six hours; artist/chart feeds for a day), and saved suggestions remain available during network failures. More picks rotates the cached pool; it does not force another download. Discovery has its own background queue so it cannot delay conversions. Audio/immersion tracks do not seed music recommendations.

If the preferred web port is occupied, Music Add automatically reserves another available localhost port and prints/opens its actual URL. This also applies to `serve --port`.


## Inline YouTube search (November 25, 2026)

On the Add screen, choose **YouTube search**, enter a song or artist, and search. Up to 12 results appear in a keyboard-scrollable list with thumbnails, titles, channels, and durations. **Use audio** passes the selected video into the existing metadata lookup and trim/review workflow; it does not import into Music automatically. Live streams are shown but cannot be selected for this finite-audio editor. **Video URL** and local audio upload remain available; pasting an HTTP(S) URL also uses the original URL flow.

Search uses metadata-only yt-dlp extraction through the app's existing environment. No library scan, media download, or import is initiated by the search job. Thumbnail images load only from i.ytimg.com; titles and channel names render as text. The authenticated, same-origin `/api/lookup` route accepts `mode: "youtube"`, while omitted mode preserves existing URL lookup.

Verified with backend regression/security tests, mocked selection/rendering checks, and live YouTube searches in the Homehub-mounted UI. No tracks were imported for verification.

## Before committing

Run `sh .githooks/install` once per clone. Install Gitleaks before committing.
The hooks scan staged files and outgoing history. New files are ignored by
default. Review them before adding an exact !/path entry to .gitignore,
including !/parent/ entries for any new directories. Review the staged diff for
private data and locally generated assets before publishing.
