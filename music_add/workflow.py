"""Coordinate selection, review, persistence, and a single Music import."""

import hashlib
import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import storage
from .audio import encode
from .core import key
from .library import apply_library_conventions, pick_playlist
from .menu import ask, choose, confirm
from .metadata import suggestion_label, tag_suggestions, video_tags
from .music import music_call
from .review import review_audio
from .storage import library, load, safe_name, save
from .youtube import acquire, rank, search, source

TAG_FIELDS = ("title", "artist", "genre")


@dataclass
class SelectedInput:
    tags: dict
    identity: str
    path: Optional[Path] = None
    video: Optional[dict] = None
    manual_tags: bool = True
    expected_duration: Optional[float] = None


def file_identity(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return "file:" + digest.hexdigest()


def source_label(video, expected):
    reasons = ", ".join(rank(video, expected)[1]) or "unverified source"
    channel = video.get("channel") or video.get("uploader", "")
    return "{} | {} | {}s | {}".format(
        video.get("title"), channel, video.get("duration", "?"), reasons
    )


def select_input(args, lib):
    local = Path(args.input).expanduser()
    if local.is_file():
        path = local.resolve()
        return SelectedInput(
            tags={
                "title": args.title or path.stem,
                "artist": args.artist or "",
                "genre": args.genre or "",
            },
            identity=file_identity(path),
            path=path,
        )

    is_url = args.input.startswith(("https://", "http://"))
    video = source(args.input) if is_url else None
    query = args.input
    if video:
        print("YouTube video: " + video.get("title", ""))
        print("Suggestions below infer all three tags; choose one or enter your own.")
        query = "{} {}".format(
            video.get("artist") or "", video.get("track") or video.get("title", "")
        ).strip()
    print("Inferring title, artist and genre…")
    candidates = tag_suggestions(query, video, lib, args.offline)
    if not candidates:
        print("No complete song suggestions found. Enter your own details below.")
    selected = choose(
        candidates + [None], suggestion_label, "Choose title | artist | genre"
    )
    tags = selected["tags"] if selected else None
    expected = selected.get("duration") if selected else None
    if video and rank(video)[0] < 0:
        print(
            "Source warning: this video may contain effects or be a different version."
        )
    if not video:
        search_query = "{} {}".format(tags["artist"], tags["title"]) if tags else query
        videos = sorted(
            search(search_query + " audio"),
            key=lambda v: rank(v, expected)[0],
            reverse=True,
        )
        if not videos:
            raise RuntimeError("No YouTube results found.")
        video = choose(videos, lambda v: source_label(v, expected), "Audio source")
        video = source("https://www.youtube.com/watch?v=" + video["id"])
    return SelectedInput(
        tags=tags or video_tags(video),
        identity="youtube:" + video["id"],
        video=video,
        manual_tags=selected is None,
        expected_duration=expected,
    )


def review_tags(args, selected, lib):
    initial = dict(selected.tags)
    for field in TAG_FIELDS:
        if getattr(args, field):
            initial[field] = getattr(args, field)
    initial = apply_library_conventions(
        initial, lib, keep_genre=not selected.manual_tags
    )
    print(
        "Enter song details — Enter keeps a value shown in brackets."
        if selected.manual_tags
        else "Song details — fill in missing fields."
    )
    tags = {}
    for field in TAG_FIELDS:
        value = initial[field]
        if selected.manual_tags or not value:
            value = ask(field.title(), value)
            while not value:
                print(field.title() + " is required.")
                value = ask(field.title())
        tags[field] = value
    return tags


def is_duplicate(track, tags, identity):
    return track.get("source_id") == identity or all(
        key(track.get(field, "")) == key(tags[field]) for field in ("title", "artist")
    )


def select_playlist(args, tags, lib):
    if args.playlist and args.playlist not in lib.get("playlists", []):
        raise RuntimeError(
            "Unknown playlist. Run music-add library scan first and use an existing name."
        )
    if args.playlist or args.no_import:
        return args.playlist
    return pick_playlist(tags, lib)


def confirm_import(args, tags, playlist):
    destination = (
        "save MP3 only"
        if args.no_import
        else "add to Music" + (" / " + playlist if playlist else "")
    )
    print(
        "\n{} — {} · {}\nTarget {:.1f} LUFS, peak ≤ {:.1f} dBTP · {}".format(
            tags["artist"],
            tags["title"],
            tags["genre"],
            args.target,
            args.peak,
            destination,
        )
    )
    labels = {
        "save": "Save MP3" if args.no_import else "Download and add to Music",
        "cancel": "Cancel",
    }
    return choose(list(labels), labels.__getitem__, "Ready?") == "save"


def retain_source(src, video):
    if not video:
        return src
    sources = storage.ROOT / "Sources"
    sources.mkdir(exist_ok=True)
    original = sources / (video["id"] + src.suffix)
    if not original.exists():
        shutil.copy2(src, original)
    print("Original retained: " + str(original))
    return original


def finish_music_import(entry, history):
    playlist = entry["playlist"]
    response = music_call(
        "import",
        entry["path"],
        *([playlist] if playlist else []),
    ).strip()
    music_id, _, warning = response.partition("\n")
    if not re.fullmatch(r"[A-Fa-f0-9]{16}", music_id):
        raise RuntimeError(
            "Music returned no valid track ID. Check Music before retrying; saved file retained."
        )
    entry["music_id"] = music_id
    entry["imported"] = True
    if warning:
        entry["import_warning"] = warning
    save("history.json", history)
    print("Added to Music. ID: " + music_id)
    if warning:
        print(warning)


def save_import(args, selected, tags, playlist, history):
    with storage.import_lock():
        latest = load("history.json", [])
        if any(is_duplicate(t, tags, selected.identity) for t in latest) and not any(
            is_duplicate(t, tags, selected.identity) for t in history
        ):
            raise RuntimeError(
                "Another process just added this song. Run again to review the duplicate."
            )
        with tempfile.TemporaryDirectory(prefix="work-", dir=str(storage.ROOT)) as temp:
            work = Path(temp)
            src = acquire(selected.video, work) if selected.video else selected.path
            original = retain_source(src, selected.video)
            audio, trim_report = review_audio(src, work, selected.expected_duration)
            report = encode(audio, work / "final.mp3", tags, args.target, args.peak)
            folder = storage.ROOT / "Tracks"
            folder.mkdir(exist_ok=True)
            stamp = hashlib.sha256(
                (selected.identity + str(time.time_ns())).encode()
            ).hexdigest()[:8]
            dest = folder / "{} - {} [{}].mp3".format(
                safe_name(tags["artist"]), safe_name(tags["title"]), stamp
            )
            os.replace(work / "final.mp3", dest)
            entry = dict(
                tags,
                original_path=str(original),
                trim=trim_report,
                source_id=selected.identity,
                path=str(dest),
                loudness=report,
                imported=False,
                playlist=playlist,
                created_at=time.time(),
            )
            # A failure after this point must leave both the file and recovery record.
            latest.append(entry)
            save("history.json", latest)
            print("Saved: " + str(dest))
            if not args.no_import:
                finish_music_import(entry, latest)


def add(args):
    lib = library()
    history = load("history.json", [])
    selected = select_input(args, lib)
    tags = review_tags(args, selected, lib)
    if any(is_duplicate(t, tags, selected.identity) for t in lib["tracks"] + history):
        print("Possible duplicate: {} — {}".format(tags["artist"], tags["title"]))
        if not confirm("Add another copy anyway?"):
            return
    playlist = select_playlist(args, tags, lib)
    if confirm_import(args, tags, playlist):
        save_import(args, selected, tags, playlist, history)
