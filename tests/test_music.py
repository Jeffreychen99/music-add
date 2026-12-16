import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from music_add import cli, music


class ScanOutputTests(unittest.TestCase):
    def test_background_scan_is_silent_and_retains_library_data(self):
        sep = chr(31)
        rows = "\n".join(
            [
                sep.join(["T", "id1", "Song", "Artist", "Jazz"]),
                sep.join(["P", "Example A"]),
                sep.join(["M", "Example A", "id1"]),
            ]
        )
        with patch.object(music, "music_call", return_value=rows), patch.object(
            music, "save"
        ) as save, redirect_stdout(io.StringIO()) as output:
            snapshot = music.scan_library()
        self.assertEqual(output.getvalue(), "")
        self.assertEqual(snapshot["tracks"][0]["playlists"], ["Example A"])
        save.assert_called_once_with("library.json", snapshot)

    def test_explicit_scan_reports_completion(self):
        with patch.object(
            cli, "scan_library", return_value={"tracks": [], "playlists": []}
        ), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(["library", "scan"]), 0)
        self.assertIn("Library refreshed", output.getvalue())


class GenreCleanupTests(unittest.TestCase):
    def test_majority_wins_and_distinct_genres_stay_separate(self):
        from music_add.library import genre_cleanup_plan

        genres = [
            "Electronic",
            "Electronic",
            "Electronics",
            "Eletronic",
            "Rap",
            "Rap",
            "Hip-Hop",
            "Rock",
            "Soft Rock",
            "Classic Rock",
        ]
        lib = {
            "tracks": [
                {"id": str(i), "title": "Song", "artist": "Artist", "genre": g}
                for i, g in enumerate(genres)
            ]
        }
        plan = genre_cleanup_plan(lib)
        self.assertEqual(
            [(c["before"], c["after"]) for c in plan],
            [
                ("Electronics", "Electronic"),
                ("Eletronic", "Electronic"),
                ("Hip-Hop", "Rap"),
            ],
        )

    def test_most_used_variant_can_win_over_normal_spelling(self):
        from music_add.library import genre_cleanup_plan

        lib = {
            "tracks": [
                {"id": str(i), "title": "Song", "artist": "Artist", "genre": g}
                for i, g in enumerate(["Electronics", "Electronics", "Electronic"])
            ]
        }
        self.assertEqual(genre_cleanup_plan(lib)[0]["after"], "Electronics")


class AddedDateTests(unittest.TestCase):
    def test_scan_reads_added_dates_without_changing_existing_track_fields(self):
        sep = chr(31)
        row = sep.join(["T", "id1", "Song", "Artist", "Pop", "-100"])
        with patch.object(music, "music_call", return_value=row), patch.object(
            music, "save"
        ), patch.object(music.time, "time", return_value=1000):
            lib = music.scan_library()
        self.assertEqual(lib["tracks"][0]["added_at"], 900)
        self.assertEqual(lib["tracks"][0]["genre"], "Pop")
