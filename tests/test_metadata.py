import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from music_add import (
    menu,
    metadata,
    storage,
    workflow,
)


class VideoMetadataTests(unittest.TestCase):
    def test_film_prefix_is_not_assumed_to_be_artist(self):
        self.assertEqual(
            metadata.video_tags({"title": "Nacho Libre - I am I am"}),
            {"title": "I am I am", "artist": "", "genre": ""},
        )

    def test_structured_tags_preserve_song_title(self):
        tags = metadata.video_tags(
            {
                "title": "Channel - Official Video",
                "track": "Actual Song",
                "artist": "Artist",
            }
        )
        self.assertEqual(tags["title"], "Actual Song")
        self.assertEqual(tags["artist"], "Artist")

    def test_url_complete_suggestion_needs_no_field_prompts(self):
        import argparse

        args = argparse.Namespace(
            input="https://www.youtube.com/watch?v=h3z8DnS_0eg",
            title=None,
            artist=None,
            genre=None,
            playlist=None,
            no_import=True,
            offline=False,
            target=-16,
            peak=-1.5,
        )
        video = {"id": "h3z8DnS_0eg", "title": "Nacho Libre - I am I am"}
        with tempfile.TemporaryDirectory() as d, patch.object(
            storage, "ROOT", Path(d)
        ), patch.object(workflow, "source", return_value=video), patch.object(
            workflow,
            "tag_suggestions",
            return_value=[
                {
                    "tags": {
                        "title": "I am I am",
                        "artist": "Artist",
                        "genre": "Soundtrack",
                    },
                    "origin": "Apple catalog",
                    "duration": 100,
                }
            ],
        ) as lookup, patch.object(workflow, "encode") as encode, patch(
            "builtins.input", side_effect=["", "1", "2"]
        ):
            workflow.add(args)
            lookup.assert_called_once()
            encode.assert_not_called()


class CompleteSuggestionTests(unittest.TestCase):
    def test_five_complete_suggestions_and_manual_sixth(self):
        songs = [
            {
                "trackName": "Song " + str(i),
                "artistName": "Artist",
                "primaryGenreName": "Jazz",
            }
            for i in range(5)
        ]
        with patch.object(metadata, "catalog_search", return_value=songs), patch.object(
            metadata, "mb_search"
        ) as mb:
            candidates = metadata.tag_suggestions(
                "Artist Song",
                None,
                {"tracks": [{"title": "Other", "artist": "Other", "genre": "Jazz"}]},
            )
            self.assertEqual(len(candidates), 5)
            mb.assert_not_called()
            self.assertTrue(
                all(
                    all(c["tags"][f] for f in ("title", "artist", "genre"))
                    for c in candidates
                )
            )
        with patch.object(menu.sys.stdin, "isatty", return_value=False), patch(
            "builtins.input", return_value="6"
        ):
            self.assertIsNone(
                menu.choose(candidates + [None], metadata.suggestion_label)
            )

    def test_genre_inferred_from_saved_artist_and_duplicates_removed(self):
        lib = {
            "tracks": [{"title": "Old Song", "artist": "Artist", "genre": "Hip-Hop"}]
        }
        songs = [
            {"trackName": "New Song", "artistName": "artist", "primaryGenreName": ""}
        ] * 2
        with patch.object(metadata, "catalog_search", return_value=songs), patch.object(
            metadata, "mb_search", return_value=[]
        ):
            results = metadata.tag_suggestions("New Song", None, lib)
            found = [c for c in results if c["tags"]["title"] == "New Song"]
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0]["tags"]["genre"], "Hip-Hop")

    def test_incomplete_results_do_not_become_fake_suggestions(self):
        with patch.object(
            metadata,
            "catalog_search",
            return_value=[{"trackName": "Song"}],
        ), patch.object(metadata, "mb_search", return_value=[]):
            self.assertEqual(
                metadata.tag_suggestions(
                    "Song",
                    None,
                    {
                        "tracks": [
                            {"title": "Other", "artist": "Other", "genre": "Soul"}
                        ]
                    },
                ),
                [],
            )

    def test_musicbrainz_artist_genre_fallback(self):
        rec = {
            "title": "Song",
            "id": "recording-id",
            "artist-credit": [{"name": "Artist", "artist": {"id": "artist-id"}}],
        }
        with patch.object(metadata, "catalog_search", return_value=[]), patch.object(
            metadata, "mb_search", return_value=[rec]
        ), patch.object(
            metadata,
            "mb_get",
            side_effect=[rec, {"genres": [{"name": "Soul", "count": 5}]}],
        ):
            candidates = metadata.tag_suggestions(
                "Song",
                None,
                {"tracks": [{"title": "Other", "artist": "Other", "genre": "Soul"}]},
            )
            self.assertEqual(
                candidates[0]["tags"],
                {"title": "Song", "artist": "Artist", "genre": "Soul"},
            )


class LibraryGenreTests(unittest.TestCase):
    def test_suggestions_use_existing_genres_only(self):
        from music_add.library import suggest_genre

        lib = {
            "tracks": [{"genre": "Rap"}] * 10
            + [{"genre": "Hip-Hop"}, {"genre": "Electronic"}, {"genre": "R&B"}]
        }
        self.assertEqual(suggest_genre("Hip-Hop/Rap", lib), "Rap")
        self.assertEqual(suggest_genre("Dance", lib), "Electronic")
        self.assertEqual(suggest_genre("R&B/Soul", lib), "R&B")
        self.assertEqual(suggest_genre("reggaeton", lib), "")
        self.assertEqual(suggest_genre("electronic", lib), "Electronic")
        self.assertEqual(suggest_genre("Jazz", {"tracks": []}), "")


class MissingGenreRegressionTests(unittest.TestCase):
    def test_unmapped_genre_preserves_band_and_ranks_above_covers(self):
        video = {"title": "Hechizeros Band - El Sonidito", "duration": 200}
        songs = [
            {
                "trackName": "El Sonidito",
                "artistName": "Las Chicas Rolands",
                "primaryGenreName": "Pop",
            },
            {
                "trackName": "El Sonidito",
                "artistName": "Hechizeros Band",
                "primaryGenreName": "Música Mexicana",
            },
            {
                "trackName": "El Sonidito (GuaraTech)",
                "artistName": "Mayestik",
                "primaryGenreName": "Electronic",
            },
        ]
        lib = {
            "tracks": [
                {"title": "Other", "artist": "Other", "genre": "Pop"},
                {"title": "Other", "artist": "Other", "genre": "Electronic"},
            ]
        }
        with patch.object(metadata, "catalog_search", return_value=songs), patch.object(
            metadata, "mb_search", return_value=[]
        ):
            candidates = metadata.tag_suggestions(video["title"], video, lib)
        self.assertEqual(
            candidates[0]["tags"],
            {"title": "El Sonidito", "artist": "Hechizeros Band", "genre": ""},
        )
        self.assertIn("Choose genre", metadata.suggestion_label(candidates[0]))
        self.assertTrue(
            all(c["tags"]["genre"] in ("", "Pop", "Electronic") for c in candidates)
        )

    def test_song_with_no_catalog_genre_still_appears(self):
        with patch.object(
            metadata,
            "catalog_search",
            return_value=[{"trackName": "Song", "artistName": "Band"}],
        ), patch.object(metadata, "mb_search", return_value=[]):
            candidates = metadata.tag_suggestions("Band Song", None, {"tracks": []})
        self.assertEqual(
            candidates[0]["tags"], {"title": "Song", "artist": "Band", "genre": ""}
        )


class VideoTitleAuthorityTests(unittest.TestCase):
    def test_unrelated_song_from_same_artist_cannot_replace_video_title(self):
        video = {"title": "exampleband - sampletune (live from studio)"}
        songs = [
            {
                "trackName": "othertrack (i don't want to know)",
                "artistName": "exampleband",
                "primaryGenreName": "Pop",
            }
        ]
        lib = {"tracks": [{"title": "Other", "artist": "Other", "genre": "Pop"}]}
        with patch.object(metadata, "catalog_search", return_value=songs), patch.object(
            metadata, "mb_search", return_value=[]
        ):
            candidates = metadata.tag_suggestions(video["title"], video, lib)
        self.assertEqual(
            candidates[0]["tags"],
            {"title": "sampletune", "artist": "exampleband", "genre": "Pop"},
        )
        self.assertTrue(all("othertrack" not in c["tags"]["title"] for c in candidates))

    def test_exact_song_beats_other_songs_by_matching_artist(self):
        video = {"title": "exampleband - sampletune (live from studio)"}
        songs = [
            {"trackName": "othertrack", "artistName": "exampleband", "primaryGenreName": "Pop"},
            {
                "trackName": "sampletune",
                "artistName": "exampleband",
                "primaryGenreName": "Pop",
            },
        ]
        with patch.object(metadata, "catalog_search", return_value=songs), patch.object(
            metadata, "mb_search", return_value=[]
        ):
            candidates = metadata.tag_suggestions(video["title"], video, {"tracks": []})
        self.assertEqual(candidates[0]["tags"]["title"], "sampletune")

    def test_unverified_film_prefix_does_not_become_artist(self):
        video = {"title": "Nacho Libre - I am I am"}
        with patch.object(metadata, "catalog_search", return_value=[]), patch.object(
            metadata, "mb_search", return_value=[]
        ):
            self.assertEqual(
                metadata.tag_suggestions(video["title"], video, {"tracks": []}), []
            )
