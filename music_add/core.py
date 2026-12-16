"""Shared process and text helpers."""

import re
import subprocess
import unicodedata


def run(args, timeout=180):
    try:
        p = subprocess.run(
            [str(a) for a in args], capture_output=True, text=True, timeout=timeout
        )
    except FileNotFoundError:
        raise RuntimeError(f"Missing {args[0]}. Run music-add doctor.") from None
    if p.returncode:
        raise RuntimeError(f"{args[0]} failed:\n{p.stderr[-2500:]}")
    return p.stdout


def key(s):
    return re.sub(r"[^\w]+", " ", unicodedata.normalize("NFKC", s).casefold()).strip()
