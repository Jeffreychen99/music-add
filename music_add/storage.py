"""Atomic local persistence and filenames."""

import json
import os
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(os.environ.get("MUSIC_ADD_HOME", str(Path.home() / "Music" / "Music Add")))


def load(name, fallback):
    path = ROOT / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else fallback


def save(name, value):
    ROOT.mkdir(parents=True, exist_ok=True)
    path = ROOT / name
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=str(ROOT), delete=False
        ) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def library():
    return load("library.json", {"tracks": [], "playlists": []})


def safe_name(value):
    return re.sub(r"[\x00-\x1f/\\:]", "_", value).strip(" .")[:100] or "Untitled"


@contextmanager
def import_lock():
    """Serialize imports without holding an open database or losing crash recovery."""
    import fcntl

    ROOT.mkdir(parents=True, exist_ok=True)
    with (ROOT / ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(
                "Another music-add import is running. Try again when it finishes."
            ) from None
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
