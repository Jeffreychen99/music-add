"""Deterministic discovery from recent artists, genre charts, and a public playlist."""

import hashlib
import json
import random
import re
import time
from collections import Counter
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from . import storage
from .core import key
from .metadata import catalog_search

from .preferences import settings

PLAYLIST_ID = settings.get("spotify_playlist_id", "")
PLAYLIST_URL = "https://open.spotify.com/playlist/" + PLAYLIST_ID
# Apple genre IDs; preserve the library's own labels in the explanation.
CHART_GENRES = {
    "pop": 14,
    "electronic": 7,
    "rap": 18,
    "hip hop": 18,
    "rock": 21,
    "classic rock": 21,
    "soft rock": 21,
    "soundtrack": 16,
    "classical": 5,
    "jazz": 11,
    "country": 6,
    "r b": 15,
}


def read_url(url, json_data=True):
    request = Request(url, headers={"User-Agent": "Mozilla/5.0 MusicAddLocal/0.1"})
    with urlopen(request, timeout=10) as response:
        text = response.read(4 * 1024 * 1024 + 1)
    if len(text) > 4 * 1024 * 1024:
        raise ValueError("Music feed exceeded the size limit.")
    text = text.decode("utf-8")
    return json.loads(text) if json_data else text


def safe_link(url):
    parsed = urlparse(url or "")
    return (
        url
        if parsed.scheme == "https"
        and parsed.hostname
        in {"music.apple.com", "open.spotify.com", "itunes.apple.com"}
        else ""
    )


def spotify_playlist(playlist_id=PLAYLIST_ID):
    html = read_url("https://open.spotify.com/embed/playlist/" + playlist_id, False)
    match = re.search(
        r'<script\b(?=[^>]*\bid="__NEXT_DATA__")[^>]*>(.*?)</script>', html, re.DOTALL
    )
    if not match:
        raise ValueError("Spotify's public playlist preview is unavailable.")
    entity = json.loads(match[1])["props"]["pageProps"]["state"]["data"]["entity"]
    songs = []
    for track in entity.get("trackList", []):
        uri = track.get("uri", "")
        if not re.fullmatch(r"spotify:track:[A-Za-z0-9]+", uri):
            continue
        if track.get("title") and track.get("subtitle"):
            songs.append(
                {
                    "title": track["title"],
                    "artist": track["subtitle"].replace("\xa0", " "),
                    "url": "https://open.spotify.com/track/" + uri.rsplit(":", 1)[1],
                }
            )
    if not songs:
        raise ValueError("No tracks were exposed by Spotify's public preview.")
    return {"name": entity.get("name", "Spotify").strip(), "songs": songs}


def genre_chart(genre_id):
    data = read_url(
        f"https://itunes.apple.com/us/rss/topsongs/limit=50/genre={genre_id}/json"
    )
    entries = data.get("feed", {}).get("entry", [])
    if isinstance(entries, dict):
        entries = [entries]
    return [
        {
            "title": e.get("im:name", {}).get("label", ""),
            "artist": e.get("im:artist", {}).get("label", ""),
            "url": safe_link(e.get("id", {}).get("label", "")),
        }
        for e in entries
    ]


def artist_key(artist):
    artist = re.split(
        r"\s+(?:feat\.?|ft\.?)\s+|,| & ", artist, maxsplit=1, flags=re.IGNORECASE
    )[0]
    if re.fullmatch(r"(?:[A-Za-z]\s+){2,}[A-Za-z]", artist.strip()):
        artist = artist.replace(" ", "")
    return key(artist)


def title_key(title):
    # The library often appends the Japanese spelling to an English song name.
    bilingual = re.split(r"\s+(?=[\u3040-\u30ff\u4e00-\u9fff])", title, maxsplit=1)
    if len(bilingual) == 2 and re.search(r"[A-Za-z]", bilingual[0]):
        title = bilingual[0]
    title = re.sub(r"\s*[([]feat\.?\s+.*?[])]", "", title, flags=re.IGNORECASE)
    parts = re.split(r"\s+-\s+", title, maxsplit=1)
    if len(parts) == 2 and (":" in parts[1] or parts[1].lower().startswith("from ")):
        title = parts[0]
    return key(title)


def identity(song):
    return title_key(song.get("title", "")), artist_key(song.get("artist", ""))


def recent_tracks(lib, history, focus=None):
    """Use real added dates, then import history; never mistake scan order for recency."""
    result = []
    seen = set()
    dated = [t for t in lib.get("tracks", []) if t.get("added_at")]
    ordered = sorted(
        dated + history,
        key=lambda t: t.get("added_at", t.get("created_at", 0)),
        reverse=True,
    )
    for track in ([focus] if focus else []) + ordered:
        if track.get("artist") and key(track.get("genre", "")) not in {
            "audio",
            "science",
            "hockey",
        }:
            ident = identity(track)
            if ident not in seen:
                seen.add(ident)
                result.append(track)
    return result[:20]


def build_recommendations(lib, history, focus=None, rotation=0, *, spotify=()):
    cache = storage.load("recommendation-feeds.json", {})
    warnings = {"similar": [], "for_you": [], "playlist": []}
    now = time.time()

    def feed(name, fetch, section, ttl=86400):
        saved = cache.get(name, {})
        if saved and now - saved.get("at", 0) < ttl:
            return saved["data"]
        try:
            value = fetch()
            cache[name] = {"at": now, "data": value}
            return value
        except (OSError, ValueError, KeyError, TypeError):
            warnings[section].append(
                "Using saved suggestions; refresh unavailable."
                if saved
                else "Music source unavailable. Try again later."
            )
            return saved.get("data")

    recent = recent_tracks(lib, history, focus)
    genre_counts = Counter(
        t.get("genre", "") for t in recent if key(t.get("genre", "")) in CHART_GENRES
    )
    if not genre_counts:
        genre_counts = Counter(
            t.get("genre", "")
            for t in lib.get("tracks", [])
            if key(t.get("genre", "")) in CHART_GENRES
        )
    known = {identity(t) for t in lib.get("tracks", []) + history}
    known_artists = {
        artist_key(t.get("artist", "")) for t in lib.get("tracks", []) + history
    }
    if focus:
        known.add(identity(focus))
        known_artists.add(artist_key(focus.get("artist", "")))
    selected = set()
    seed = f"{int(now // 86400)}:{identity(focus or {})}:{rotation}"
    rng = random.Random(int(hashlib.sha256(seed.encode()).hexdigest(), 16))

    def select(pool, *, shuffle=True):
        pool = list(pool)
        if shuffle:
            rng.shuffle(pool)
        result = []
        for song in pool:
            ident = identity(song)
            if not all(ident) or ident in known or ident in selected:
                continue
            selected.add(ident)
            song = dict(song, url=safe_link(song.get("url", "")))
            result.append(song)
            if len(result) == 3:
                break
        return result

    playlist = feed("spotify:" + PLAYLIST_ID, spotify_playlist, "playlist", ttl=21600) if PLAYLIST_ID else None
    playlist_name = playlist["name"] if playlist else "Spotify"
    playlist_songs = (
        select([dict(t, reason="From " + playlist_name) for t in playlist["songs"]])
        if playlist
        else []
    )
    similar_pool = []
    seeds = []
    for track in recent:
        if artist_key(track["artist"]) not in {artist_key(t["artist"]) for t in seeds}:
            seeds.append(track)
        if len(seeds) == 3:
            break
    for track in seeds:
        songs = (
            feed(
                "artist:" + key(track["artist"]),
                lambda artist=track["artist"]: catalog_search(artist),
                "similar",
            )
            or []
        )
        for song in songs:
            if artist_key(song.get("artistName", "")) != artist_key(track["artist"]):
                continue
            similar_pool.append(
                {
                    "title": song.get("trackName", ""),
                    "artist": song.get("artistName", ""),
                    "url": song.get("trackViewUrl", ""),
                    "reason": "More by "
                    + track["artist"]
                    + " · after “"
                    + track["title"]
                    + "”",
                }
            )
    similar = select(similar_pool)
    discovery_pool = []
    for genre, _ in genre_counts.most_common(2):
        genre_id = CHART_GENRES[key(genre)]
        songs = (
            feed(
                "chart:" + str(genre_id),
                lambda genre_id=genre_id: genre_chart(genre_id),
                "for_you",
            )
            or []
        )
        for song in songs:
            if artist_key(song.get("artist", "")) not in known_artists:
                discovery_pool.append(
                    dict(song, reason="New artist for you · " + genre + " chart")
                )
    discovery = select(discovery_pool)
    personalized = []
    recent_artists = Counter(artist_key(track["artist"]) for track in recent)
    collection_artists = Counter(
        artist_key(track.get("artist", "")) for track in lib.get("tracks", []) + history
    )
    for index, (section_id, label) in enumerate([
        ("release_radar", "Release Radar"), ("discover_weekly", "Discover Weekly"),
    ]):
        url = spotify[index] if index < len(spotify) else ""
        if not url:
            continue
        warnings[section_id] = []
        section = {
            "id": section_id, "title": label,
            "description": "Ranked by artists in your recent adds and library.",
            "songs": [],
        }
        personalized.append(section)
        parsed = urlparse(url)
        match = re.fullmatch(r"/playlist/([A-Za-z0-9]{22})/?", parsed.path)
        if parsed.scheme != "https" or parsed.netloc != "open.spotify.com" or not match:
            warnings[section_id].append("Use an open.spotify.com playlist link.")
            continue
        playlist_id = match[1]
        section["url"] = "https://open.spotify.com/playlist/" + playlist_id
        data = feed("spotify:" + playlist_id, lambda: spotify_playlist(playlist_id), section_id, ttl=3600)
        if not data:
            continue
        candidates = []
        for entry in data["songs"]:
            artist = artist_key(entry["artist"])
            score = 10 * recent_artists[artist] + min(8, collection_artists[artist])
            reason = "Artist you recently added" if recent_artists[artist] else "Artist in your library"
            if not score:
                reason = "New artist from your Spotify mix"
            candidates.append((score, dict(entry, reason=reason)))
        rng.shuffle(candidates)
        candidates.sort(key=lambda candidate: candidate[0], reverse=True)
        section["songs"] = select((song for _, song in candidates), shuffle=False)
    storage.save("recommendation-feeds.json", cache)
    sections = [
        {
            "id": "similar",
            "title": "Similar",
            "description": "More from artists you recently added.",
            "songs": similar,
        },
        {
            "id": "for_you",
            "title": "For you",
            "description": "Different artists in genres you collect.",
            "songs": discovery,
        },
        {
            "id": "playlist",
            "title": "From " + playlist_name,
            "description": "Picks from your Spotify playlist.",
            "songs": playlist_songs,
            "url": PLAYLIST_URL if PLAYLIST_ID else "",
            "note": "Uses Spotify’s public preview (up to 100 tracks); it may not include the full playlist.",
        },
    ]
    sections.extend(personalized)
    for section in sections:
        section["warning"] = next(iter(warnings[section["id"]]), "")
        if not section["songs"] and not section["warning"]:
            section["warning"] = (
                "No new matches right now."
                if recent or section["id"] != "similar"
                else "Add a song to start getting similar picks."
            )
    return {"sections": sections, "generated_at": now}
