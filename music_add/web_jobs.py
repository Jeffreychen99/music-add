"""Background jobs shared by the localhost HTTP API; no terminal prompts."""

import math
import os
import re
import shutil
import threading
import time
import uuid
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import storage
from .audio import encode, scan_boundaries, trim_audio, validate_fades
from .core import run
from .library import library_genres, playlist_suggestions
from .metadata import tag_suggestions, video_tags
from .music import scan_library
from .recommendations import build_recommendations
from .workflow import finish_music_import, is_duplicate, retain_source
from .youtube import acquire, acquire_with_info, search, source, youtube_url


def library_artists(lib, limit=1500):
    names = {}
    for track in reversed(lib.get("tracks", [])):
        name = (track.get("artist") or "").strip()
        if name:
            names.setdefault(name.casefold(), name)
        if len(names) >= limit:
            break
    return sorted(names.values(), key=str.casefold)


def waveform(path, work, bins=1400):
    """Bounded-memory amplitude envelope, never ship full decoded PCM to the page."""
    pcm = work / "waveform.wav"
    run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-y",
            "-i",
            path,
            "-map",
            "0:a:0",
            "-ac",
            "1",
            "-ar",
            "2000",
            "-c:a",
            "pcm_u8",
            pcm,
        ],
        timeout=600,
    )
    peaks = []
    with wave.open(str(pcm), "rb") as audio:
        frames = max(1, math.ceil(audio.getnframes() / bins))
        while True:
            samples = audio.readframes(frames)
            if not samples:
                break
            peaks.append(max(abs(min(samples) - 128), abs(max(samples) - 128)) / 128)
    pcm.unlink()
    return peaks


def validate_edits(data, duration):
    values = [
        float(data.get(name, default))
        for name, default in [
            ("start", 0),
            ("end", duration),
            ("fade_in", 0),
            ("fade_out", 0),
        ]
    ]
    start, end, fade_in, fade_out = values
    if (
        not all(math.isfinite(value) for value in values)
        or not 0 <= start < end <= duration + 0.001
    ):
        raise ValueError("Choose start/end points inside the original audio.")
    end = min(end, duration)
    validate_fades(fade_in, fade_out, end - start)
    return start, end, fade_in, fade_out


class Jobs:
    """Serialize conversions; discovery runs separately so it cannot block audio."""

    def __init__(self, root=None):
        self.root = (root or storage.ROOT / "WebSessions") / uuid.uuid4().hex
        self.jobs = {}
        self.search_cache = {}
        self.lock = threading.RLock()
        self.executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="music-add"
        )

        self.discovery_executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="music-discovery"
        )

    def recommendations(self, focus=None, rotation=0, spotify=()):
        if focus is not None:
            focus = {
                field: str(focus.get(field, ""))[:300]
                for field in ("title", "artist", "genre")
            }
        rotation = max(0, min(int(rotation), 10000))
        return self.submit(
            "recommendations",
            lambda _: build_recommendations(
                storage.library(), storage.load("history.json", []), focus, rotation, spotify=spotify
            ),
        )

    def submit(self, kind, operation, parent_id=None):
        job_id = uuid.uuid4().hex
        with self.lock:
            self.jobs[job_id] = {
                "id": job_id,
                "kind": kind,
                "state": "queued",
                "message": "Waiting…",
                "result": None,
                "error": None,
                "_parent_id": parent_id,
            }
        (
            self.discovery_executor if kind == "recommendations" else self.executor
        ).submit(self._run, job_id, operation)
        return self.snapshot(job_id)

    def _run(self, job_id, operation):
        self.update(job_id, state="working")
        try:
            result = operation(job_id)
            self.update(job_id, state="done", result=result, message="Ready")
        except Exception as error:
            with self.lock:
                job = self.jobs[job_id]
                if (
                    job["kind"] == "save"
                    and not job.get("_final")
                    and job.get("_parent_id")
                ):
                    self.jobs[job["_parent_id"]]["_saved"] = False
            self.update(
                job_id, state="error", error=str(error), message="Could not finish"
            )

    def update(self, job_id, **changes):
        with self.lock:
            self.jobs[job_id].update(changes)

    def snapshot(self, job_id):
        with self.lock:
            job = self.jobs[job_id]
            return {key: value for key, value in job.items() if not key.startswith("_")}

    def workdir(self, job_id):
        path = self.root / job_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def search_youtube(self, query):
        query = query.strip()
        if not query or len(query) > 300:
            raise ValueError("Enter a song or artist (up to 300 characters).")

        def operation(job_id):
            self.update(job_id, message="Searching YouTube…")
            videos = []
            seen = set()
            cache_key = " ".join(query.casefold().split())
            if (cached := self.search_cache.get(cache_key)) and time.monotonic() - cached[0] < 300:
                return {"query": query, "videos": cached[1]}
            for item in search(query, limit=12):
                video_id = item.get("id", "")
                if not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id) or video_id in seen:
                    continue
                seen.add(video_id)
                duration = item.get("duration")
                if not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration < 0:
                    duration = None
                videos.append({
                    "id": video_id,
                    "title": str(item.get("title") or "Untitled video")[:500],
                    "channel": str(item.get("channel") or item.get("uploader") or "")[:200],
                    "duration": duration,
                    "live": bool(item.get("is_live") or item.get("live_status") == "is_live"),
                    "url": "https://www.youtube.com/watch?v=" + video_id,
                    "thumbnail": "https://i.ytimg.com/vi/" + video_id + "/mqdefault.jpg",
                })
            if videos:
                if len(self.search_cache) >= 32:
                    self.search_cache.pop(next(iter(self.search_cache)))
                self.search_cache[cache_key] = (time.monotonic(), videos)
            return {"query": query, "videos": videos}

        return self.submit("youtube_search", operation)

    def lookup(self, query):
        query = query.strip()
        if not query or len(query) > 1000:
            raise ValueError("Paste a YouTube video URL.")

        url = youtube_url(query)

        def operation(job_id):
            self.update(job_id, message="Reading your library…")
            warning = None
            try:
                lib = scan_library()
            except (OSError, RuntimeError) as error:
                lib = storage.library()
                warning = "Using the saved library. Refresh failed: " + str(error)
            self.update(job_id, message="Reading video details…")
            video = source(url)
            term = " ".join(
                filter(
                    None,
                    [video.get("artist"), video.get("track") or video.get("title")],
                )
            )
            tags = tag_suggestions(term, video, lib)
            for suggestion in tags:
                suggestion["playlists"] = [
                    name for name, _ in playlist_suggestions(suggestion["tags"], lib)
                ]
            return {
                "suggestions": tags,
                "videos": [{"id": video["id"]}],
                "playlists": lib["playlists"],
                "genres": library_genres(lib),
                "warning": warning,
            }

        return self.submit("lookup", operation)

    def prepare(self, lookup_id, video_id):
        if not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
            raise ValueError("Choose a single YouTube video.")
        lookup = self.snapshot(lookup_id) if lookup_id is not None else None
        if lookup is None or lookup["kind"] == "youtube_search":
            if lookup and (lookup["state"] != "done" or not any(
                item["id"] == video_id and not item["live"] for item in lookup["result"]["videos"]
            )):
                raise ValueError("Choose a recorded video from the search results.")

            def prepare_selected(job_id):
                self.update(job_id, message="Downloading audio…")
                work = self.workdir(job_id)
                downloaded, video = acquire_with_info(video_id, work)
                original = retain_source(downloaded, video)
                self.update(job_id, _original=original)
                result = self._analyze(job_id, original, work)
                lib = storage.library()
                term = " ".join(filter(None, [video.get("artist"), video.get("track") or video.get("title")]))
                suggestion = next(iter(tag_suggestions(term, video, lib, offline=True)), {})
                tags = suggestion.get("tags", video_tags(video))
                result.update(
                    tags=tags,
                    recommended_playlists=[name for name, _ in playlist_suggestions(tags, lib)],
                    title=video.get("track") or video.get("title", ""),
                    source_name=video.get("title", ""),
                    source_id="youtube:" + video_id,
                )
                return result

            return self.submit("prepare", prepare_selected)
        if lookup["state"] != "done" or lookup["kind"] != "lookup":
            raise ValueError("Finish searching first.")
        if not any(video["id"] == video_id for video in lookup["result"]["videos"]):
            raise ValueError("Select one of the displayed audio sources.")

        def operation(job_id):
            self.update(job_id, message="Downloading original audio…")
            video = source("https://www.youtube.com/watch?v=" + video_id)
            work = self.workdir(job_id)
            downloaded = acquire(video, work)
            original = retain_source(downloaded, video)
            result = self._analyze(job_id, original, work)
            suggestion = next(iter(lookup["result"]["suggestions"]), {})
            result.update(
                tags=suggestion.get("tags", {}),
                recommended_playlists=suggestion.get("playlists", []),
                title=video.get("track") or video.get("title", ""),
                source_name=video.get("title", ""),
                source_id="youtube:" + video_id,
            )
            self.update(job_id, _original=original, _lookup_id=lookup_id)
            return result

        return self.submit("prepare", operation)

    def upload(self, filename, content):
        if not content:
            raise ValueError("Choose an audio file.")
        suffix = Path(filename).suffix.lower()
        if suffix not in (
            ".mp3",
            ".m4a",
            ".wav",
            ".aiff",
            ".aif",
            ".flac",
            ".ogg",
            ".opus",
            ".webm",
            ".mp4",
        ):
            raise ValueError(
                "Choose an MP3, M4A, WAV, FLAC, Ogg, or other supported audio file."
            )

        def operation(job_id):
            work = self.workdir(job_id)
            originals = storage.ROOT / "Sources"
            originals.mkdir(parents=True, exist_ok=True)
            original = originals / ("upload-" + job_id + suffix)
            original.write_bytes(content)
            result = self._analyze(job_id, original, work)
            result.update(
                title=Path(filename).stem,
                source_name=filename,
                source_id="upload:" + job_id,
            )
            self.update(job_id, _original=original)
            return result

        return self.submit("prepare", operation)

    def _analyze(self, job_id, original, work):
        self.update(job_id, message="Scanning audio and building the waveform…")
        scan = scan_boundaries(original)
        peaks = waveform(original, work)
        run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-y",
                "-i",
                original,
                "-map",
                "0:a:0",
                "-vn",
                "-c:a",
                "libmp3lame",
                "-q:a",
                "5",
                work / "preview.mp3",
            ],
            timeout=600,
        )
        lib = storage.library()
        return {
            "scan": scan,
            "waveform": peaks,
            "playlists": lib["playlists"],
            "genres": library_genres(lib),
            "artists": library_artists(lib),
        }

    def render(self, prepare_id, data):
        prepared = self.snapshot(prepare_id)
        if prepared["kind"] != "prepare" or prepared["state"] != "done":
            raise ValueError("Load audio before previewing or saving.")
        edits = validate_edits(data, prepared["result"]["scan"]["duration"])
        preview = data.get("preview", False)
        tags = {
            field: str(data.get(field, "")).strip()
            for field in ("title", "artist", "genre")
        }
        playlist = data.get("playlist") or None
        if not preview:
            if not all(tags.values()):
                raise ValueError("Fill in title, artist, and genre.")
            if playlist and playlist not in storage.library()["playlists"]:
                raise ValueError("Choose an existing playlist or None.")
            if any(
                is_duplicate(track, tags, prepared["result"]["source_id"])
                for track in storage.library()["tracks"]
                + storage.load("history.json", [])
            ) and not data.get("allow_duplicate"):
                raise ValueError(
                    "This song may already be in your library. Check “Allow another copy” to continue."
                )
            with self.lock:
                if self.jobs[prepare_id].get("_saved"):
                    raise ValueError(
                        "This audio has already been saved. Start a new song to add another copy."
                    )
                self.jobs[prepare_id]["_saved"] = True

        def operation(job_id):
            start, end, fade_in, fade_out = edits
            self.update(job_id, message="Rendering your trim and fades…")
            original = self.jobs[prepare_id]["_original"]
            work = self.workdir(job_id)
            edited = work / "edited.wav"
            trim_audio(original, edited, start, end, fade_in, fade_out)
            if preview:
                run(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-nostdin",
                        "-y",
                        "-i",
                        edited,
                        "-c:a",
                        "libmp3lame",
                        "-q:a",
                        "5",
                        work / "preview.mp3",
                    ],
                    timeout=600,
                )
                return {"duration": end - start}
            with storage.import_lock():
                if not data.get("allow_duplicate") and any(
                    is_duplicate(track, tags, prepared["result"]["source_id"])
                    for track in storage.load("history.json", [])
                ):
                    raise ValueError(
                        "This song was just saved. Check your library before adding another copy."
                    )
                self.update(job_id, message="Matching loudness and saving MP3…")
                loudness = encode(edited, work / "final.mp3", tags)
                folder = storage.ROOT / "Tracks"
                folder.mkdir(exist_ok=True)
                destination = folder / "{} - {} [{}].mp3".format(
                    storage.safe_name(tags["artist"]),
                    storage.safe_name(tags["title"]),
                    job_id[:8],
                )
                os.replace(work / "final.mp3", destination)
                entry = dict(
                    tags,
                    original_path=str(original),
                    source_id=prepared["result"]["source_id"],
                    path=str(destination),
                    loudness=loudness,
                    trim=dict(
                        prepared["result"]["scan"],
                        kept_start=start,
                        kept_end=end,
                        trimmed=start > 0
                        or end < prepared["result"]["scan"]["duration"],
                        fade_in_seconds=fade_in,
                        fade_out_seconds=fade_out,
                    ),
                    playlist=playlist,
                    imported=False,
                    created_at=time.time(),
                )
                history = storage.load("history.json", [])
                history.append(entry)
                self.update(job_id, _final=destination, result=entry)
                storage.save("history.json", history)
                if data.get("import_music", True):
                    self.update(job_id, message="Adding to Music…")
                    finish_music_import(entry, history)
                return entry

        return self.submit(
            "preview" if preview else "save", operation, parent_id=prepare_id
        )

    def media(self, job_id, filename):
        with self.lock:
            job = self.jobs[job_id]
            if filename == "preview.mp3" and job["state"] == "done":
                path = self.root / job_id / filename
            elif filename == "final.mp3" and job.get("_final"):
                path = job["_final"]
            else:
                raise KeyError("Audio not ready")
        if not path.is_file():
            raise KeyError("Audio not found")
        return path

    def close(self):
        self.executor.shutdown(wait=True)
        self.discovery_executor.shutdown(wait=True)
        if self.root.exists():
            shutil.rmtree(self.root)
