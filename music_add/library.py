"""Pure library conventions and optional playlist selection."""

import re
from collections import Counter

from .core import key
from .menu import choose
from .preferences import ROLES


def library_genres(lib):
    return sorted(
        {t["genre"] for t in lib.get("tracks", []) if t.get("genre", "").strip()},
        key=str.casefold,
    )


def suggest_genre(genre, lib):
    """Resolve catalog labels only to the user's existing vocabulary."""
    counts = Counter(t["genre"] for t in lib.get("tracks", []) if t.get("genre"))
    normalized = key(genre)
    exact = [g for g in counts if key(g) == normalized]
    if exact:
        return max(exact, key=counts.get)
    families = [
        {
            "rap",
            "hip hop",
            "hip hop rap",
            "alternative rap",
            "gangsta rap",
            "underground hip hop",
            "trap",
        },
        {"electronic", "electronica", "dance", "house", "techno", "edm", "electro"},
        {"r b", "r b soul", "rhythm and blues", "soul"},
        {"lo fi", "lofi", "lo fi hip hop"},
        {"soundtrack", "soundtracks", "original score", "film score"},
        {"pop", "latin pop", "indie pop", "dance pop", "k pop", "j pop"},
        {"rock", "alternative rock", "indie rock", "alternative"},
    ]
    for family in families:
        if normalized in family:
            matches = [g for g in counts if key(g) in family]
            if matches:
                return max(matches, key=counts.get)
    return ""


def apply_library_conventions(tags, lib, keep_genre=False, restrict_genre=False):
    tags = dict(tags)
    matching = [t for t in lib["tracks"] if key(t["artist"]) == key(tags["artist"])]
    if matching:
        tags["artist"] = Counter(t["artist"] for t in matching).most_common(1)[0][0]
        genres = Counter(t["genre"] for t in matching if t.get("genre"))
        if len(genres) == 1:
            tags["genre"] = genres.most_common(1)[0][0]
        elif genres and not keep_genre:
            tags["genre"] = ""
    if restrict_genre:
        tags["genre"] = suggest_genre(tags.get("genre", ""), lib)
    else:
        vocabulary = {key(g): g for g in library_genres(lib)}
        tags["genre"] = vocabulary.get(key(tags["genre"]), tags["genre"])
    return tags


def playlist_role(name):
    return ROLES.get(key(name), "general")


def playlist_suggestions(tags, lib):
    scores = Counter()
    artist = key(tags.get("artist", ""))
    artist_roles = {
        playlist_role(p)
        for t in lib["tracks"]
        if artist and key(t["artist"]) == artist
        for p in t.get("playlists", [])
    }
    japanese = bool(
        re.search(r"[\u3040-\u30ff]", tags.get("title", "") + tags.get("artist", ""))
    ) or bool(artist_roles & {"japanese_music", "immersion"})
    immersion = key(tags.get("genre", "")) == "audio"
    for t in lib["tracks"]:
        weight = 3 if artist and key(t["artist"]) == artist else 0
        if tags.get("genre") and key(t.get("genre", "")) == key(tags["genre"]):
            weight += 1
        for p in t.get("playlists", []):
            role = playlist_role(p)
            if role == "never_suggest":
                continue
            if role == "japanese_music" and (not japanese or immersion):
                continue
            if role == "immersion" and not immersion:
                continue
            if weight:
                scores[p] += weight
    for p in lib.get("playlists", []):
        role = playlist_role(p)
        if (role == "japanese_music" and japanese and not immersion) or (
            role == "immersion" and immersion
        ):
            scores[p] += 10000
    return scores.most_common(3)


def pick_playlist(tags, lib):
    recommended = [p for p, _ in playlist_suggestions(tags, lib)]
    names = sorted(set(lib.get("playlists", [])))
    ordered = [p for p in recommended if p in names] + [
        p for p in names if p not in recommended
    ]
    print("Choose playlist:")
    return (
        choose(
            [""] + ordered,
            lambda p: (
                (p + (" (suggested: artist/genre overlap)" if p in recommended else ""))
                if p
                else "None — library only"
            ),
            "Playlist",
        )
        or None
    )


def genre_cleanup_plan(lib):
    """Merge spelling variants and equivalent labels using library frequency."""
    counts = Counter(t["genre"] for t in lib["tracks"] if t.get("genre"))
    aliases = {
        "eletronic": "electronic",
        "electronics": "electronic",
        "hip hop": "rap",
        "hiphop": "rap",
        "hip hop rap": "rap",
        "lofi": "lo fi",
        "rhythm and blues": "r b",
    }
    groups = {}
    for genre in counts:
        normalized = key(genre)
        groups.setdefault(aliases.get(normalized, normalized), []).append(genre)
    replacements = {}
    for variants in groups.values():
        winner = min(variants, key=lambda g: (-counts[g], g))
        replacements.update({g: winner for g in variants if g != winner})
    return [
        {
            "id": t["id"],
            "title": t["title"],
            "artist": t["artist"],
            "before": t["genre"],
            "after": replacements[t["genre"]],
        }
        for t in lib["tracks"]
        if t.get("genre") in replacements
    ]
