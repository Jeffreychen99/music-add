"""Read-only loudness auditing, sharing the importer's measurements and gain rule."""

import math
import re
import subprocess

from .audio import DEFAULT_CEILING, DEFAULT_TARGET, gain_for, measure


def loud_section(path):
    """95th percentile of non-silent three-second loudness windows (LUFS)."""
    result = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostdin",
            "-i",
            str(path),
            "-vn",
            "-af",
            "ebur128",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        timeout=600,
    )
    if result.returncode:
        raise RuntimeError(
            "Short-term loudness analysis failed: " + result.stderr[-1000:]
        )
    values = sorted(
        float(v)
        for v in re.findall(r"\bS:\s*(-?\d+(?:\.\d+)?)", result.stderr)
        if float(v) > -70
    )
    return (
        values[min(len(values) - 1, math.ceil(len(values) * 0.95) - 1)]
        if values
        else None
    )


def audit_track(track):
    stats = measure(track["path"])
    gain = gain_for(stats, DEFAULT_TARGET, DEFAULT_CEILING)
    return dict(
        track,
        **stats,
        loud_section_lufs=loud_section(track["path"]),
        target_gain_db=DEFAULT_TARGET - stats["lufs"],
        safe_gain_db=gain,
        predicted_lufs=stats["lufs"] + gain,
        peak_limited=stats["lufs"] + gain < DEFAULT_TARGET - 1,
    )
