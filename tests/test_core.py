import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from music_add import (
    audio,
    library,
    music,
    storage,
    youtube,
)


class LogicTests(unittest.TestCase):
    def test_url_discards_radio(self):
        self.assertEqual(
            youtube.youtube_url(
                "https://www.youtube.com/watch?v=abcdefghijk&list=RDabcdefghijk&start_radio=1"
            ),
            "https://www.youtube.com/watch?v=abcdefghijk",
        )
        for bad in [
            "https://youtube.com.evil.test/watch?v=abcdefghijk",
            "https://youtube.com/playlist?list=123",
            "file:///etc/passwd",
        ]:
            with self.assertRaises(ValueError):
                youtube.youtube_url(bad)

    def test_clean_source_ranking_and_duration(self):
        audio = {"title": "Song", "channel": "Artist - Topic", "duration": 200}
        video = {"title": "Song (Official Music Video)", "duration": 240}
        self.assertGreater(youtube.rank(audio, 200)[0], youtube.rank(video, 200)[0])

    def test_gain_preserves_headroom(self):
        self.assertEqual(audio.gain_for({"lufs": -25, "peak": -10}, -16, -1.5), 8.5)
        self.assertEqual(audio.gain_for({"lufs": -10, "peak": -0.1}, -16, -1.5), -6)
        with self.assertRaises(RuntimeError):
            audio.gain_for({"lufs": -math.inf, "peak": -math.inf}, -16, -1.5)

    def test_conflicting_genres_require_review(self):
        lib = {
            "tracks": [
                {"artist": "ARTIST", "genre": "Rock"},
                {"artist": "ARTIST", "genre": "Pop"},
            ]
        }
        result = library.apply_library_conventions(
            {"title": "Song", "artist": "artist", "genre": "metal"}, lib
        )
        self.assertEqual(result["artist"], "ARTIST")
        self.assertEqual(result["genre"], "")

    def test_music_arguments_are_not_code(self):
        with patch.object(music.sys, "platform", "darwin"), patch.object(
            music, "run", return_value="ABC"
        ) as run:
            hostile = 'quote" & do shell script "bad'
            music.music_call("import", "/tmp/a.mp3", hostile, "Artist", "Jazz")
            argv = run.call_args[0][0]
            self.assertNotIn(hostile, argv[2])
            self.assertIn(hostile, argv)

    def test_atomic_store(self):
        with tempfile.TemporaryDirectory() as d, patch.object(storage, "ROOT", Path(d)):
            storage.save("history.json", [{"title": "日本語"}])
            self.assertEqual(storage.load("history.json", []), [{"title": "日本語"}])


class PlaylistRulesTests(unittest.TestCase):
    def setUp(self):
        rules = patch.object(library, "ROLES", {
            "songs jp": "japanese_music", "lessons": "immersion",
            "excluded a": "never_suggest", "excluded b": "never_suggest",
        })
        rules.start()
        self.addCleanup(rules.stop)
        self.lib = {
            "playlists": ["Songs JP", "Lessons", "Excluded A", "Excluded B", "General"],
            "tracks": [
                {
                    "title": "Song",
                    "artist": "Ado",
                    "genre": "Pop",
                    "playlists": ["Songs JP", "Excluded A", "Excluded B"],
                },
                {
                    "title": "Episode",
                    "artist": "Anime",
                    "genre": "Audio",
                    "playlists": ["Lessons"],
                },
                {
                    "title": "Other",
                    "artist": "Other",
                    "genre": "Pop",
                    "playlists": ["General"],
                },
            ],
        }

    def test_general_pop_does_not_inherit_japanese_playlist(self):
        names = [
            p
            for p, _ in library.playlist_suggestions(
                {"title": "Song", "artist": "exampleband", "genre": "Pop"}, self.lib
            )
        ]
        self.assertEqual(names, ["General"])

    def test_known_japanese_artist_prefers_language_group(self):
        names = [
            p
            for p, _ in library.playlist_suggestions(
                {"title": "New Song", "artist": "Ado", "genre": "Pop"}, self.lib
            )
        ]
        self.assertEqual(names[0], "Songs JP")
        self.assertNotIn("Excluded A", names)
        self.assertNotIn("Excluded B", names)
        self.assertNotIn("Lessons", names)

    def test_japanese_script_song_and_immersion_are_separate(self):
        music = library.playlist_suggestions(
            {"title": "うた", "artist": "New", "genre": "Pop"}, self.lib
        )
        immersion = library.playlist_suggestions(
            {"title": "Episode", "artist": "Anime", "genre": "Audio"}, self.lib
        )
        self.assertEqual(music[0][0], "Songs JP")
        self.assertEqual(immersion[0][0], "Lessons")
        self.assertNotIn("Songs JP", [p for p, _ in immersion])
