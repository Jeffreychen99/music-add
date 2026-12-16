"""Command-line parsing and dispatch."""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from . import storage
from .audio import DEFAULT_CEILING, DEFAULT_TARGET, measure
from .menu import ask
from .music import scan_library
from .storage import library, load
from .web import serve
from .workflow import add


def build_parser():
    parser = argparse.ArgumentParser(
        prog="music-add",
        description="Find clean audio, review three tags, normalize, and import to Music.",
    )
    sub = parser.add_subparsers(dest="command")
    p = sub.add_parser(
        "add", help="Search by name, paste a YouTube URL, or use a local audio file"
    )
    p.add_argument("input", nargs="?")
    for field in ("title", "artist", "genre", "playlist"):
        p.add_argument("--" + field)
    p.add_argument(
        "--no-import",
        action="store_true",
        help="Save the tagged MP3 without modifying Music",
    )
    p.add_argument(
        "--offline",
        action="store_true",
        help="Skip catalog lookups (YouTube still needs internet)",
    )
    p.add_argument(
        "--target",
        type=float,
        default=DEFAULT_TARGET,
        help="Integrated LUFS target (default -16)",
    )
    p.add_argument(
        "--peak",
        type=float,
        default=DEFAULT_CEILING,
        help="True peak ceiling dBTP (default -1.5)",
    )
    p = sub.add_parser(
        "analyze", help="Measure local audio files without changing them"
    )
    p.add_argument("files", nargs="+")
    p = sub.add_parser("library", help="Local Music library index")
    p.add_argument("action", choices=["scan", "summary"])
    sub.add_parser(
        "doctor", help="Check dependencies without touching Music or the network"
    )
    sub.add_parser("history", help="Show saved imports and any pending Music imports")
    web = sub.add_parser("serve", help="Open the local web app")
    web.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Preferred port; automatically uses a free port if occupied",
    )
    web.add_argument("--no-browser", action="store_true")
    return parser


def doctor():
    missing = []
    for tool in ("ffmpeg", "ffprobe", "yt-dlp", "osascript"):
        found = shutil.which(tool)
        print("{}: {}".format(tool, found or "MISSING"))
        if not found:
            missing.append(tool)
    print("Data folder: " + str(storage.ROOT))
    print("Install audio tools if needed: brew install ffmpeg yt-dlp")
    return 1 if missing else 0


def show_library():
    lib = library()
    genres = sorted({track["genre"] for track in lib["tracks"] if track.get("genre")})
    print(
        "{} tracks\nPlaylists: {}\nGenres: {}".format(
            len(lib["tracks"]), ", ".join(lib["playlists"]), ", ".join(genres)
        )
    )


def show_history():
    for track in load("history.json", []):
        status = "in Music" if track["imported"] else "saved; not confirmed in Music"
        print(
            "{} — {} | {} | {}".format(
                track["artist"], track["title"], status, track["path"]
            )
        )


def main(argv=None):
    parser = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    commands = {"add", "analyze", "library", "doctor", "history", "serve"}
    if not argv:
        argv = ["serve"]
    elif argv[0] not in commands and not argv[0].startswith("-"):
        argv.insert(0, "add")
    args = parser.parse_args(argv)
    try:
        if args.command == "serve":
            serve(args.port, not args.no_browser)
        elif args.command == "add":
            if not (-30 <= args.target <= -10) or not (-6 <= args.peak <= -1):
                parser.error(
                    "Use a target between -30 and -10 LUFS and peak between -6 and -1 dBTP."
                )
            if not sys.stdin.isatty():
                raise RuntimeError(
                    "Run add in an interactive terminal to review the source and tags."
                )
            if not args.input:
                args.input = ask("Song + artist, YouTube URL, or local audio file")
                if not args.input:
                    raise RuntimeError("Enter a song, URL, or local audio file.")
            if not args.no_import:
                scan_library()
            add(args)
        elif args.command == "analyze":
            for f in args.files:
                print(
                    f"{f}: {json.dumps(measure(Path(f).expanduser()), ensure_ascii=False)}"
                )
        elif args.command == "library":
            if args.action == "scan":
                snapshot = scan_library()
                print(
                    f"Library refreshed: {len(snapshot['tracks'])} tracks, {len(snapshot['playlists'])} playlists."
                )
            else:
                show_library()
        elif args.command == "doctor":
            return doctor()
        elif args.command == "history":
            show_history()
        else:
            parser.print_help()
        return 0
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130
    except (
        RuntimeError,
        ValueError,
        OSError,
        EOFError,
        subprocess.TimeoutExpired,
    ) as e:
        print("Error: " + str(e), file=sys.stderr)
        return 1
