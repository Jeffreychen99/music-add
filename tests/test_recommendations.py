import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from music_add import recommendations as rec
from music_add import storage
from music_add.web_jobs import Jobs


class RecommendationTests(unittest.TestCase):
    def setUp(self):
        playlist = patch.object(rec, "PLAYLIST_ID", "synthetic")
        playlist.start()
        self.addCleanup(playlist.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.patch = patch.object(storage, "ROOT", Path(self.temp.name))
        self.patch.start()
        self.lib = {
            "tracks": [
                {"title": "Owned", "artist": "Artist", "genre": "Pop", "added_at": 100}
            ],
            "playlists": [],
        }
        self.playlist = {
            "name": "Sample list",
            "songs": [
                {"title": "Owned", "artist": "Artist"},
                {
                    "title": "Playlist Song",
                    "artist": "New Artist",
                    "url": "https://open.spotify.com/track/abc",
                },
            ],
        }
        self.catalog = [
            {"trackName": "Owned", "artistName": "Artist"},
            {
                "trackName": "Similar Song",
                "artistName": "Artist",
                "trackViewUrl": "https://music.apple.com/us/song/123",
            },
        ]
        self.charts = [
            {"title": "Discovery", "artist": "Different Artist"},
            {"title": "Owned", "artist": "Artist"},
            {"title": "Playlist Song", "artist": "New Artist"},
        ]

    def tearDown(self):
        self.patch.stop()
        self.temp.cleanup()

    def build(self, **kwargs):
        with patch.object(
            rec, "spotify_playlist", return_value=self.playlist
        ), patch.object(rec, "catalog_search", return_value=self.catalog), patch.object(
            rec, "genre_chart", return_value=self.charts
        ):
            return rec.build_recommendations(self.lib, [], **kwargs)

    def test_three_distinct_categories_exclude_owned_songs_and_cross_duplicates(self):
        result = self.build()
        sections = {s["id"]: s for s in result["sections"]}
        self.assertEqual(
            [t["title"] for t in sections["similar"]["songs"]], ["Similar Song"]
        )
        self.assertEqual(
            [t["title"] for t in sections["for_you"]["songs"]], ["Discovery"]
        )
        self.assertEqual(
            [t["title"] for t in sections["playlist"]["songs"]], ["Playlist Song"]
        )
        self.assertIn("100", sections["playlist"]["note"])
        self.assertIn("chart", sections["for_you"]["songs"][0]["reason"])

    def test_current_conversion_is_not_recommended_again(self):
        result = self.build(
            focus={"title": "Similar Song", "artist": "Artist", "genre": "Pop"}
        )
        titles = [
            song["title"] for section in result["sections"] for song in section["songs"]
        ]
        self.assertNotIn("Similar Song", titles)

    def test_library_bilingual_titles_and_soundtrack_subtitles_match(self):
        self.assertEqual(
            rec.identity(
                {
                    "title": "ICE CREAM MOMENT ル-アイスクリィムモォメント",
                    "artist": "slump girl",
                }
            ),
            rec.identity({"title": "Ice Cream Moment", "artist": "slump girl"}),
        )
        self.assertEqual(
            rec.identity(
                {
                    "title": "Sunflower - Spider-Man: Into the Spider-Verse",
                    "artist": "Post Malone, Swae Lee",
                }
            ),
            rec.identity({"title": "Sunflower", "artist": "Post Malone"}),
        )
        self.assertEqual(rec.artist_key("A R I Z O N A"), rec.artist_key("ARIZONA"))
        self.assertNotEqual(rec.title_key("Song - Live"), rec.title_key("Song"))

    def test_fresh_cache_avoids_external_requests(self):
        self.build()
        with patch.object(
            rec, "read_url", side_effect=AssertionError("No network")
        ), patch.object(
            rec, "catalog_search", side_effect=AssertionError("No network")
        ):
            result = rec.build_recommendations(self.lib, [])
        self.assertEqual(len(result["sections"][0]["songs"]), 1)

    def test_stale_cache_survives_network_failure_with_notice(self):
        self.build()
        data = storage.load("recommendation-feeds.json", {})
        for entry in data.values():
            entry["at"] = 0
        storage.save("recommendation-feeds.json", data)
        with patch.object(rec, "spotify_playlist", side_effect=OSError()), patch.object(
            rec, "catalog_search", side_effect=OSError()
        ), patch.object(rec, "genre_chart", side_effect=OSError()):
            result = rec.build_recommendations(self.lib, [])
        self.assertTrue(all(s["songs"] and s["warning"] for s in result["sections"]))

    def test_empty_library_and_feed_errors_remain_actionable(self):
        with patch.object(rec, "spotify_playlist", side_effect=OSError()):
            result = rec.build_recommendations({"tracks": []}, [])
        self.assertEqual(len(result["sections"]), 3)
        self.assertTrue(all(s["warning"] for s in result["sections"]))

    def test_recency_uses_dates_and_history_not_scan_order_and_excludes_media(self):
        lib = {
            "tracks": [
                {"title": "No date", "artist": "A", "genre": "Pop"},
                {"title": "Earlier", "artist": "B", "genre": "Pop", "added_at": 10},
                {"title": "Episode", "artist": "C", "genre": "Audio", "added_at": 50},
            ]
        }
        history = [{"title": "Latest", "artist": "D", "genre": "Rap", "created_at": 20}]
        result = rec.recent_tracks(
            lib, history, {"title": "Current", "artist": "E", "genre": "Pop"}
        )
        self.assertEqual([t["title"] for t in result], ["Current", "Latest", "Earlier"])

    def test_spotify_public_preview_parser_and_safe_links(self):
        data = {
            "props": {
                "pageProps": {
                    "state": {
                        "data": {
                            "entity": {
                                "name": "Sample list ",
                                "trackList": [
                                    {
                                        "uri": "spotify:track:abc123",
                                        "title": "Song",
                                        "subtitle": "Artist",
                                    },
                                    {
                                        "uri": "spotify:episode:xyz",
                                        "title": "Podcast",
                                        "subtitle": "Host",
                                    },
                                ],
                            }
                        }
                    }
                }
            }
        }
        html = (
            '<script type="application/json" id="__NEXT_DATA__">'
            + json.dumps(data)
            + "</script>"
        )
        with patch.object(rec, "read_url", return_value=html):
            playlist = rec.spotify_playlist()
        self.assertEqual(playlist["name"], "Sample list")
        self.assertEqual(len(playlist["songs"]), 1)
        self.assertEqual(
            playlist["songs"][0]["url"], "https://open.spotify.com/track/abc123"
        )
        for value in [
            "javascript:alert(1)",
            "https://evil.example/a",
            "https://music.apple.com.evil.example",
            "http://music.apple.com",
        ]:
            self.assertEqual(rec.safe_link(value), "")

    def test_recommendation_work_does_not_block_conversion_queue(self):
        jobs = Jobs(Path(self.temp.name) / "jobs")
        started, release = threading.Event(), threading.Event()

        def slow(_):
            started.set()
            release.wait(5)
            return {}

        try:
            jobs.submit("recommendations", slow)
            self.assertTrue(started.wait(2))
            job = jobs.submit("prepare", lambda _: {"ready": True})
            deadline = time.monotonic() + 2
            while (
                jobs.snapshot(job["id"])["state"] != "done"
                and time.monotonic() < deadline
            ):
                time.sleep(0.01)
            self.assertEqual(jobs.snapshot(job["id"])["state"], "done")
        finally:
            release.set()
            jobs.close()
