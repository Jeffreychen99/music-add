import errno
import http.client
import shutil
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from music_add import cli, storage
from music_add.web import MusicServer, bind_server
from music_add.web_jobs import Jobs, validate_edits


def wait_job(jobs, job):
    deadline = time.monotonic() + 30
    while job["state"] in ("queued", "working") and time.monotonic() < deadline:
        time.sleep(0.02)
        job = jobs.snapshot(job["id"])
    if job["state"] != "done":
        raise AssertionError(job)
    return job


class WebValidationTests(unittest.TestCase):
    def test_default_command_opens_web_app(self):
        with patch.object(cli, "serve") as serve:
            self.assertEqual(cli.main([]), 0)
            serve.assert_called_once_with(8765, True)

    def test_invalid_edits_rejected(self):
        for edits in (
            {"start": -1},
            {"end": 11},
            {"start": 3, "end": 2},
            {"fade_in": 9, "fade_out": 2},
            {"start": float("nan")},
        ):
            with self.subTest(edits=edits), self.assertRaises(ValueError):
                validate_edits(edits, 10)


class WebHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.jobs = Jobs(Path(self.temp.name))
        self.server = MusicServer(("127.0.0.1", 0), self.jobs)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.jobs.close()
        self.temp.cleanup()

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port)
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        result = (response.status, dict(response.getheaders()), response.read())
        connection.close()
        return result

    def test_index_loads_without_library_or_network_calls(self):
        with patch("music_add.web.scan_library") as scan:
            code, headers, body = self.request("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn(b"Music Add", body)
        self.assertNotIn(b"__MUSIC_TOKEN__", body)
        self.assertIn(self.server.token.encode(), body)
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        scan.assert_not_called()

    def test_api_requires_token_and_rejects_cross_origin_requests(self):
        self.assertEqual(self.request("POST", "/api/lookup", b"{}")[0], 403)
        headers = {
            "X-Music-Token": self.server.token,
            "Origin": "https://unrelated.example",
        }
        self.assertEqual(self.request("POST", "/api/lookup", b"{}", headers)[0], 403)
        self.assertEqual(
            self.request("GET", "/", headers={"Host": "unrelated.example"})[0], 403
        )

    def test_audio_seeking_supports_byte_ranges(self):
        self.jobs.jobs["fixture"] = {
            "id": "fixture",
            "kind": "prepare",
            "state": "done",
        }
        folder = self.jobs.workdir("fixture")
        (folder / "preview.mp3").write_bytes(b"0123456789")
        path = "/media/fixture/preview.mp3?token=" + self.server.token
        code, headers, body = self.request("GET", path, headers={"Range": "bytes=3-6"})
        self.assertEqual(code, 206)
        self.assertEqual(body, b"3456")
        self.assertEqual(headers["Content-Range"], "bytes 3-6/10")
        self.assertEqual(
            self.request("GET", path, headers={"Range": "bytes=99-"})[0], 416
        )
        self.assertEqual(self.request("GET", "/media/fixture/preview.mp3")[0], 403)


@unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required"
)
class WebAudioTests(unittest.TestCase):
    def test_upload_preview_and_save_do_not_modify_music(self):
        from music_add.audio import audio_duration
        from music_add.core import run

        with tempfile.TemporaryDirectory() as directory, patch.object(
            storage, "ROOT", Path(directory) / "data"
        ):
            source = Path(directory) / "tone.wav"
            run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:duration=3",
                    source,
                ]
            )
            original = source.read_bytes()
            jobs = Jobs(Path(directory) / "sessions")
            try:
                prepared = wait_job(jobs, jobs.upload("tone.wav", original))
                self.assertTrue(prepared["result"]["waveform"])
                self.assertLessEqual(len(prepared["result"]["waveform"]), 1400)
                edits = {"start": 0.2, "end": 2.8, "fade_in": 0.1, "fade_out": 0.2}
                preview = wait_job(
                    jobs, jobs.render(prepared["id"], dict(edits, preview=True))
                )
                self.assertAlmostEqual(
                    audio_duration(jobs.media(preview["id"], "preview.mp3")),
                    2.6,
                    delta=0.1,
                )
                data = dict(
                    edits,
                    title="Tone",
                    artist="Test",
                    genre="Audio",
                    import_music=False,
                )
                with patch("music_add.web_jobs.finish_music_import") as music:
                    saved = wait_job(jobs, jobs.render(prepared["id"], data))
                    music.assert_not_called()
                self.assertFalse(saved["result"]["imported"])
                self.assertTrue(jobs.media(saved["id"], "final.mp3").exists())
                self.assertEqual(
                    Path(saved["result"]["original_path"]).read_bytes(), original
                )
                self.assertEqual(
                    storage.load("history.json", [])[0]["trim"]["fade_out_seconds"], 0.2
                )
                with self.assertRaisesRegex(ValueError, "already"):
                    jobs.render(prepared["id"], dict(data, allow_duplicate=True))
            finally:
                jobs.close()


class WebRecoveryTests(unittest.TestCase):
    def test_failed_render_can_retry_but_partial_import_cannot_duplicate(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            storage, "ROOT", Path(directory) / "data"
        ):
            jobs = Jobs(Path(directory) / "sessions")
            try:
                analysis = {
                    "scan": {"duration": 3, "start": 0, "end": 3},
                    "waveform": [0.5],
                    "playlists": [],
                }
                with patch.object(jobs, "_analyze", return_value=analysis):
                    prepared = wait_job(jobs, jobs.upload("fixture.wav", b"original"))
                data = {
                    "title": "Song",
                    "artist": "Artist",
                    "genre": "Jazz",
                    "import_music": True,
                }
                with patch(
                    "music_add.web_jobs.trim_audio",
                    side_effect=RuntimeError("render failed"),
                ):
                    failed = jobs.render(prepared["id"], data)
                    jobs.executor.submit(lambda: None).result(timeout=5)
                self.assertEqual(jobs.snapshot(failed["id"])["state"], "error")
                self.assertFalse(jobs.jobs[prepared["id"]]["_saved"])

                def fake_encode(src, destination, tags):
                    destination.write_bytes(b"finished MP3")
                    return {"final": {"lufs": -16}}

                with patch("music_add.web_jobs.trim_audio"), patch(
                    "music_add.web_jobs.encode", side_effect=fake_encode
                ), patch(
                    "music_add.web_jobs.finish_music_import",
                    side_effect=RuntimeError("Music failed"),
                ):
                    partial = jobs.render(prepared["id"], data)
                    jobs.executor.submit(lambda: None).result(timeout=5)
                partial = jobs.snapshot(partial["id"])
                self.assertEqual(partial["state"], "error")
                self.assertEqual(
                    jobs.media(partial["id"], "final.mp3").read_bytes(), b"finished MP3"
                )
                self.assertFalse(storage.load("history.json", [])[0]["imported"])
                with self.assertRaisesRegex(ValueError, "already"):
                    jobs.render(prepared["id"], dict(data, allow_duplicate=True))
            finally:
                jobs.close()


class WebLookupTests(unittest.TestCase):
    def test_url_lookup_offers_complete_tags_and_playlists_without_downloading(self):
        with tempfile.TemporaryDirectory() as folder:
            jobs = Jobs(Path(folder))
            lib = {
                "tracks": [
                    {
                        "title": "Existing",
                        "artist": "Artist",
                        "genre": "Jazz",
                        "playlists": ["General"],
                    }
                ],
                "playlists": ["General"],
            }
            video = {"id": "abcdefghijk", "title": "Artist - Song", "duration": 180}
            candidate = {
                "tags": {"title": "Song", "artist": "Artist", "genre": "Jazz"},
                "origin": "Catalog",
            }
            try:
                with patch("music_add.web_jobs.scan_library", return_value=lib), patch(
                    "music_add.web_jobs.source", return_value=video
                ), patch(
                    "music_add.web_jobs.tag_suggestions", return_value=[candidate]
                ), patch("music_add.web_jobs.acquire") as download:
                    job = wait_job(
                        jobs, jobs.lookup("https://www.youtube.com/watch?v=abcdefghijk")
                    )
                    self.assertEqual(job["result"]["videos"][0]["id"], "abcdefghijk")
                    self.assertEqual(
                        job["result"]["suggestions"][0]["playlists"], ["General"]
                    )
                    download.assert_not_called()
                with patch("music_add.web_jobs.source", return_value=video), patch(
                    "music_add.web_jobs.acquire",
                    return_value=Path(folder) / "source.wav",
                ), patch(
                    "music_add.web_jobs.retain_source",
                    return_value=Path(folder) / "source.wav",
                ), patch.object(
                    jobs, "_analyze", return_value={"playlists": ["General"]}
                ):
                    prepared = wait_job(jobs, jobs.prepare(job["id"], video["id"]))
                    self.assertEqual(prepared["result"]["tags"], candidate["tags"])
                    self.assertEqual(
                        prepared["result"]["recommended_playlists"], ["General"]
                    )
            finally:
                jobs.close()


class PortFallbackTests(unittest.TestCase):
    def test_occupied_port_uses_another_bound_local_port(self):
        with socket.socket() as occupied:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen()
            preferred = occupied.getsockname()[1]
            server = bind_server(preferred)
            try:
                self.assertNotEqual(server.server_port, preferred)
                self.assertGreater(server.server_port, 0)
                self.assertEqual(server.server_address[0], "127.0.0.1")
                with socket.socket() as probe:
                    with self.assertRaises(OSError):
                        probe.bind(server.server_address)
            finally:
                server.server_close()
                server.jobs.close()

    def test_other_bind_errors_are_reported_without_retry(self):
        with patch(
            "music_add.web.MusicServer", side_effect=OSError(errno.EACCES, "Denied")
        ) as constructor:
            with self.assertRaises(PermissionError):
                bind_server(8765)
        constructor.assert_called_once_with(("127.0.0.1", 8765))
