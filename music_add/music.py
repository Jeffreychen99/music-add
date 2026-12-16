"""macOS Music adapter and local library conventions."""

import sys
import time
from pathlib import Path

from .core import run
from .library import playlist_role
from .storage import save

# User values are passed in argv, never inserted into script source.
MUSIC_SCRIPT = Path(__file__).with_name("music.applescript").read_text(encoding="utf-8")


def music_call(*args):
    if sys.platform != "darwin":
        raise RuntimeError(
            "Music integration requires macOS. Use --no-import elsewhere."
        )
    if len(args) == 3 and args[0] == "import" and playlist_role(args[2]) == "immersion":
        args = (*args, "no-shuffle")
    return run(["osascript", "-e", MUSIC_SCRIPT, *args], timeout=180)


def scan_library():
    tracks, playlists, memberships = [], [], {}
    for line in music_call("scan").splitlines():
        fields = line.split(chr(31))
        if fields[0] == "T" and len(fields) in (5, 6):
            track = dict(zip(("id", "title", "artist", "genre"), fields[1:5]))
            if len(fields) == 6:
                try:
                    track["added_at"] = time.time() + float(fields[5])
                except ValueError:
                    pass
            tracks.append(track)
        elif fields[0] == "P" and len(fields) == 2:
            playlists.append(fields[1])
        elif fields[0] == "M" and len(fields) == 3:
            memberships.setdefault(fields[2], []).append(fields[1])
    for t in tracks:
        t["playlists"] = memberships.get(t["id"], [])
    snapshot = {
        "tracks": tracks,
        "playlists": sorted(set(playlists)),
        "scanned_at": time.time(),
    }
    save("library.json", snapshot)
    return snapshot
