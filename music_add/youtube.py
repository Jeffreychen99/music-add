"""Single-video discovery and audio download."""

import json
import re
from urllib.parse import parse_qs, urlparse

from .core import run


def youtube_url(value):
    p = urlparse(value)
    host = (p.hostname or "").lower()
    if p.scheme not in ("https", "http") or host not in (
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtu.be",
    ):
        raise ValueError("Use a YouTube video URL, not a playlist or another website.")
    video = (
        p.path.strip("/").split("/")[0]
        if host == "youtu.be"
        else parse_qs(p.query).get("v", [""])[0]
    )
    if p.path.startswith(("/shorts/", "/embed/")):
        video = p.path.split("/")[2]
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video):
        raise ValueError("Could not find a single YouTube video ID.")
    return "https://www.youtube.com/watch?v=" + video


def ytdlp(*args):
    return run(
        ["yt-dlp", "--ignore-config", "--no-playlist", "--socket-timeout", "20", *args],
        timeout=240,
    )


def search(query, limit=8):
    data = json.loads(
        ytdlp("--flat-playlist", "--dump-single-json", "--", "ytsearch{}:".format(limit) + query)
    )
    return [e for e in data.get("entries", []) if e and e.get("id")]


def source(value):
    return json.loads(
        ytdlp("--skip-download", "--dump-single-json", "--", youtube_url(value))
    )


def rank(video, expected=None):
    title = video.get("title", "").lower()
    channel = (video.get("channel") or video.get("uploader") or "").lower()
    score, reasons = 0, []
    for term, weight in [
        ("official audio", 35),
        ("audio only", 25),
        ("lyrics", 5),
        ("music video", -35),
        ("official video", -25),
        ("reaction", -90),
        ("karaoke", -60),
        ("cover", -35),
        ("live", -25),
        ("sped up", -40),
        ("slowed", -40),
        ("remix", -20),
    ]:
        if term in title:
            score += weight
            reasons.append(term)
    if channel.endswith(" - topic"):
        score += 40
        reasons.append("Topic / album source")
    if video.get("is_live") or video.get("live_status") == "is_live":
        score -= 200
    duration = video.get("duration")
    if expected and duration:
        delta = abs(duration - expected)
        score += max(-60, 25 - delta * 2)
        reasons.append(f"{duration - expected:+.0f}s vs recording")
    return score, reasons


def acquire(video, work):
    ytdlp(
        "-f",
        "bestaudio/best",
        "--output",
        str(work / "source.%(ext)s"),
        "--",
        youtube_url(video["webpage_url"]),
    )
    files = [p for p in work.glob("source.*") if p.suffix not in (".part", ".ytdl")]
    if len(files) != 1:
        raise RuntimeError("Expected one downloaded audio file.")
    return files[0]


def acquire_with_info(video_id, work):
    """Download once and read metadata from the same extraction."""
    url = youtube_url("https://www.youtube.com/watch?v=" + video_id)
    ytdlp("-f", "bestaudio/best", "--match-filter", "!is_live", "--write-info-json",
          "--output", str(work / "source.%(ext)s"), "--", url)
    metadata = work / "source.info.json"
    try:
        video = json.loads(metadata.read_text())
    finally:
        metadata.unlink(missing_ok=True)
    if video.get("id") != video_id or video.get("is_live"):
        raise ValueError("Choose a video with recorded audio.")
    files = [p for p in work.glob("source.*") if p.suffix not in (".part", ".ytdl")]
    if len(files) != 1:
        raise RuntimeError("Expected one downloaded audio file.")
    return files[0], video
