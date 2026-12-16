"""Deterministic song suggestions from library and catalogs."""

import json
import re
import time
from difflib import SequenceMatcher
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .core import key
from .library import apply_library_conventions

_mb_last = 0.0


def mb_get(url):
    global _mb_last
    time.sleep(max(0, 1.1 - (time.monotonic() - _mb_last)))
    _mb_last = time.monotonic()
    req = Request(
        url,
        headers={"User-Agent": "MusicAddLocal/0.1 (personal local music tagging tool)"},
    )
    with urlopen(req, timeout=20) as response:
        return json.load(response)


def mb_search(query):
    url = "https://musicbrainz.org/ws/2/recording/?" + urlencode(
        {"query": query, "fmt": "json", "limit": 5}
    )
    return mb_get(url).get("recordings", [])


def recording_tags(rec):
    artists = "".join(
        a.get("name", a.get("artist", {}).get("name", "")) + a.get("joinphrase", "")
        for a in rec.get("artist-credit", [])
        if isinstance(a, dict)
    )
    tags = sorted(rec.get("genres", []), key=lambda x: x.get("count", 0), reverse=True)
    return {
        "title": rec.get("title", ""),
        "artist": artists,
        "genre": tags[0]["name"] if tags else "",
    }


def video_tags(video):
    title = video.get("track") or video.get("title", "")
    if not video.get("track"):
        # The prefix can be a film/channel rather than an artist. Do not assign it.
        parts = re.split(r"\s+[-–—]\s+", title, maxsplit=1)
        if len(parts) == 2:
            title = parts[1]
    return {"title": title, "artist": video.get("artist") or "", "genre": ""}


def song_title(title):
    """Remove presentation labels, retaining meaningful song/version names."""
    title = re.sub(
        r"[\[(](?:live\s+(?:from|at|in)\b[^)\]]*|official\s+(?:music\s+)?(?:video|audio)|lyrics?|audio)[\])]",
        "",
        title,
        flags=re.IGNORECASE,
    )
    return title.strip(" -–—")


def catalog_search(query):
    url = "https://itunes.apple.com/search?" + urlencode(
        {"term": query, "media": "music", "entity": "song", "limit": 15}
    )
    req = Request(url, headers={"User-Agent": "MusicAddLocal/0.1"})
    with urlopen(req, timeout=15) as response:
        return json.load(response).get("results", [])


def musicbrainz_candidate(recording):
    """Enrich a recording, retaining search metadata when detail requests fail."""
    detail = recording
    if recording.get("id"):
        try:
            detail = mb_get(
                "https://musicbrainz.org/ws/2/recording/"
                + recording["id"]
                + "?inc=genres+artist-credits&fmt=json"
            )
        except (OSError, ValueError):
            pass
    tags = recording_tags(detail)
    if not tags["genre"]:
        tags["genre"] = credited_artist_genre(detail)
    return tags, (detail.get("length") or 0) / 1000


def credited_artist_genre(recording):
    for credit in recording.get("artist-credit", []):
        if not isinstance(credit, dict):
            continue
        artist_id = credit.get("artist", {}).get("id")
        if not artist_id:
            continue
        try:
            artist = mb_get(
                "https://musicbrainz.org/ws/2/artist/"
                + artist_id
                + "?inc=genres&fmt=json"
            )
        except (OSError, ValueError):
            continue
        genres = sorted(
            artist.get("genres", []),
            key=lambda genre: genre.get("count", 0),
            reverse=True,
        )
        if genres:
            return genres[0]["name"]
    return ""


def tag_suggestions(query, video, lib, offline=False):
    """Return up to five song matches; unknown library genres remain blank."""
    candidates = []
    seen = set()
    title_hint = song_title(video_tags(video)["title"]) if video else query
    source_artist = video.get("artist", "") if video else ""
    source_genre = ""

    def add_candidate(tags, origin, duration=None):
        nonlocal source_artist, source_genre
        tags = dict(tags)
        if origin != "Your library":
            tags = apply_library_conventions(
                tags, lib, keep_genre=True, restrict_genre=True
            )
        if not all(tags.get(f) for f in ("title", "artist")):
            return
        title_match = SequenceMatcher(
            None, key(title_hint), key(song_title(tags["title"]))
        ).ratio()
        if video:
            prefix = re.split(r"\s+[-–—]\s+", video.get("title", ""), maxsplit=1)[0]
            if key(prefix) == key(tags["artist"]):
                source_artist = tags["artist"]
                source_genre = source_genre or tags.get("genre", "")
            # Artist similarity must never compensate for a different song.
            if title_match < 0.85:
                return
        full_match = SequenceMatcher(
            None, key(query), key(tags["artist"] + " " + tags["title"])
        ).ratio()
        score = max(title_match, full_match)
        if video:
            artist = key(tags["artist"])
            video_title = " " + key(video.get("title", "")) + " "
            # Validate catalog artists against the title, without assuming every
            # title prefix (e.g. a film name) is an artist.
            if artist and " " + artist + " " in video_title:
                score += 0.5
            if video.get("artist") and key(video["artist"]) == artist:
                score += 0.5
        if origin == "Your library" and title_match < 0.85:
            return
        if video and video.get("duration") and duration:
            score -= min(abs(video["duration"] - duration) / 300, 0.3)
        candidate = {
            "tags": tags,
            "origin": origin,
            "duration": duration,
            "score": score,
        }
        identity = tuple(key(tags[f]) for f in ("title", "artist", "genre"))
        if identity in seen:
            return
        seen.add(identity)
        candidates.append(candidate)

    for track in lib.get("tracks", []):
        add_candidate(track, "Your library")
    if not offline:
        try:
            songs = catalog_search(query)
            if video and key(title_hint) != key(query):
                songs += catalog_search(title_hint)
            for song in songs:
                add_candidate(
                    {
                        "title": song.get("trackName", ""),
                        "artist": song.get("artistName", ""),
                        "genre": song.get("primaryGenreName", ""),
                    },
                    "Apple catalog",
                    (song.get("trackTimeMillis") or 0) / 1000,
                )
        except (OSError, ValueError) as e:
            print("Apple song lookup unavailable: " + str(e))
        if len(candidates) < 5:
            try:
                for recording in mb_search(query):
                    tags, duration = musicbrainz_candidate(recording)
                    add_candidate(tags, "MusicBrainz", duration)
            except (OSError, ValueError) as e:
                print("MusicBrainz lookup unavailable: " + str(e))
    if video:
        add_candidate(
            {"title": title_hint, "artist": source_artist, "genre": source_genre},
            "Video title",
            video.get("duration"),
        )
    return sorted(candidates, key=lambda c: c["score"], reverse=True)[:5]


def suggestion_label(candidate):
    if candidate is None:
        return "Enter my own title, artist and genre"
    tags = candidate["tags"]
    return "{} | {} | {} [{}]".format(
        tags["title"],
        tags["artist"],
        tags["genre"] or "Choose genre",
        candidate["origin"],
    )
