"""Audio analysis, encoding, trimming, fades, and preview playback."""

import json
import math
import re
import shutil
import subprocess
from pathlib import Path

from .core import run

DEFAULT_TARGET = -16.0
DEFAULT_CEILING = -1.5


def measure(path):
    stderr = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostdin",
            "-i",
            str(path),
            "-vn",
            "-af",
            "loudnorm=I=-16:TP=-1.5:print_format=json",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        timeout=600,
    )
    if stderr.returncode:
        raise RuntimeError("Audio analysis failed:\n" + stderr.stderr[-1500:])
    blocks = re.findall(r'\{\s*"input_i".*?\}', stderr.stderr, flags=re.DOTALL)
    if not blocks:
        raise RuntimeError("FFmpeg returned no loudness measurements.")
    result = json.loads(blocks[-1])
    return {
        "lufs": float(result["input_i"]),
        "peak": float(result["input_tp"]),
        "range": float(result["input_lra"]),
    }


def gain_for(stats, target, ceiling):
    if not all(math.isfinite(stats[k]) for k in ("lufs", "peak")):
        raise RuntimeError("Audio is silent or has invalid loudness measurements.")
    return min(target - stats["lufs"], ceiling - stats["peak"])


def encode(src, dest, tags, target=DEFAULT_TARGET, ceiling=DEFAULT_CEILING):
    stats = measure(src)
    gain = gain_for(stats, target, ceiling)
    print(
        "Source: {:.1f} LUFS · peak {:.1f} dBTP → gain {:+.1f} dB".format(
            stats["lufs"], stats["peak"], gain
        )
    )
    # Reserve extra headroom for lossy encoding; remeasure the actual MP3 and retry.
    for _ in range(4):
        run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-nostdin",
                "-y",
                "-i",
                src,
                "-map",
                "0:a:0",
                "-vn",
                "-map_metadata",
                "-1",
                "-af",
                f"volume={gain:.4f}dB",
                "-c:a",
                "libmp3lame",
                "-q:a",
                "2",
                "-id3v2_version",
                "3",
                "-metadata",
                "title=" + tags["title"],
                "-metadata",
                "artist=" + tags["artist"],
                "-metadata",
                "genre=" + tags["genre"],
                dest,
            ],
            timeout=600,
        )
        final = measure(dest)
        if final["peak"] <= ceiling + 0.05:
            break
        gain -= final["peak"] - ceiling + 0.15
    else:
        raise RuntimeError(
            "Could not satisfy the encoded peak ceiling; nothing imported."
        )
    print("MP3: {:.1f} LUFS · peak {:.1f} dBTP".format(final["lufs"], final["peak"]))
    if final["lufs"] < target - 1:
        print("Kept quieter to preserve dynamics and avoid clipping (no compression).")
    return {
        "source": stats,
        "final": final,
        "gain_db": gain,
        "target_lufs": target,
        "ceiling_dbtp": ceiling,
    }


def audio_duration(path):
    data = json.loads(
        run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "json",
                path,
            ]
        )
    )
    duration = float(data["format"]["duration"])
    if not math.isfinite(duration) or duration <= 0:
        raise RuntimeError("Invalid audio duration.")
    return duration


def scan_boundaries(path):
    duration = audio_duration(path)
    process = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostdin",
            "-i",
            str(path),
            "-map",
            "0:a:0",
            "-af",
            "silencedetect=noise=-50dB:d=0.8",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        timeout=600,
    )
    if process.returncode:
        raise RuntimeError("Boundary scan failed: " + process.stderr[-1000:])
    intervals, start = [], None
    for kind, value in re.findall(r"silence_(start|end):\s*([\d.]+)", process.stderr):
        if kind == "start":
            start = float(value)
        elif start is not None:
            intervals.append((start, min(float(value), duration)))
            start = None
    if start is not None:
        intervals.append((start, duration))
    beginning, ending = 0.0, duration
    for left, right in intervals:
        if left <= 0.05:
            beginning = max(0, right - 0.15)
        if right >= duration - 0.05:
            ending = min(duration, left + 0.25)
    if beginning >= ending:
        raise RuntimeError("Audio appears entirely silent; nothing imported.")
    gaps = [
        (a, b)
        for a, b in intervals
        if a > 0.05 and b < duration - 0.05 and (b <= 30 or a >= duration - 30)
    ]
    return {
        "duration": duration,
        "start": beginning,
        "end": ending,
        "edge_gaps": gaps,
        "threshold_db": -50,
    }


def timestamp(seconds):
    return f"{int(seconds // 60)}:{seconds % 60:06.3f}"


def parse_timestamp(text):
    parts = text.strip().split(":")
    if len(parts) > 3 or not all(re.fullmatch(r"\d+(?:\.\d+)?", p) for p in parts):
        raise ValueError("Use seconds, M:SS, or H:MM:SS.")
    if len(parts) > 1 and any(float(p) >= 60 for p in parts[1:]):
        raise ValueError("Seconds/minutes after a colon must be below 60.")
    value = 0.0
    for part in parts:
        value = value * 60 + float(part)
    if not math.isfinite(value):
        raise ValueError("Time must be finite.")
    return value


def validate_fades(fade_in, fade_out, duration):
    if not all(math.isfinite(v) and v >= 0 for v in (fade_in, fade_out)):
        raise ValueError("Fade durations must be finite and nonnegative.")
    if fade_in + fade_out > duration:
        raise ValueError("Combined fades cannot exceed the kept audio duration.")


def trim_audio(src, dest, start, end, fade_in=0, fade_out=0):
    validate_fades(fade_in, fade_out, end - start)
    filters = [f"atrim=start={start:.6f}:end={end:.6f}", "asetpts=PTS-STARTPTS"]
    if fade_in:
        filters.append(f"afade=t=in:st=0:d={fade_in:.6f}")
    if fade_out:
        filters.append(f"afade=t=out:st={end - start - fade_out:.6f}:d={fade_out:.6f}")
    run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-y",
            "-i",
            src,
            "-map",
            "0:a:0",
            "-vn",
            "-af",
            ",".join(filters),
            "-c:a",
            "pcm_s24le",
            dest,
        ],
        timeout=600,
    )


def preview_boundaries(src, work, start, end, duration, fade_in=0, fade_out=0):
    player = shutil.which("afplay") or shutil.which("ffplay")
    if not player:
        print("No audio player found. Install ffplay or use macOS afplay.")
        return
    edited = bool(fade_in or fade_out)
    if edited:
        processed = work / "preview-edited.wav"
        trim_audio(src, processed, start, end, fade_in, fade_out)
        src = processed
        duration = end - start
        start, end = 0, duration
    windows = [
        (max(0, start - 5), min(duration, start + 8)),
        (max(0, end - 8), min(duration, end + 5)),
    ]
    for index, (left, right) in enumerate(windows):
        print(
            "Playing {} boundary {}–{} ({}).".format(
                "start" if index == 0 else "end",
                timestamp(left),
                timestamp(right),
                "trimmed + faded audio" if edited else "original audio",
            )
        )
        clip = work / "preview.wav"
        trim_audio(src, clip, left, right)
        command = (
            [player, str(clip)]
            if Path(player).name == "afplay"
            else [player, "-nodisp", "-autoexit", "-loglevel", "error", str(clip)]
        )
        try:
            subprocess.run(command, check=True, timeout=40)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            print("Preview could not play: " + str(e))
            return
