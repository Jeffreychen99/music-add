import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from music_add import (
    cli,
    library,
    storage,
    workflow,
    youtube,
)


class ImportFlowTests(unittest.TestCase):
    def test_local_confirmed_save_without_music(self):
        import argparse

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src = root / "fixture.wav"
            src.write_bytes(b"fixture")
            args = argparse.Namespace(
                input=str(src),
                title="Title",
                artist="Artist",
                genre="Jazz",
                playlist=None,
                no_import=True,
                offline=True,
                target=-16,
                peak=-1.5,
            )

            def fake_encode(source, dest, tags, target, peak):
                dest.write_bytes(b"encoded fixture")
                return {"final": {"lufs": -16, "peak": -2}}

            with patch.object(storage, "ROOT", root / "data"), patch(
                "builtins.input", side_effect=["", "", "", "1"]
            ), patch.object(
                workflow,
                "review_audio",
                side_effect=lambda src, work, expected: (src, {"trimmed": False}),
            ), patch.object(workflow, "encode", side_effect=fake_encode), patch.object(
                workflow, "music_call"
            ) as music, patch.object(youtube, "ytdlp") as downloader:
                workflow.add(args)
                history = storage.load("history.json", [])
                self.assertEqual(len(history), 1)
                self.assertTrue(Path(history[0]["path"]).exists())
                self.assertFalse(history[0]["imported"])
                music.assert_not_called()
                downloader.assert_not_called()
                self.assertEqual(src.read_bytes(), b"fixture")

    def test_declined_add_does_not_encode_or_import(self):
        import argparse

        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "fixture.wav"
            src.write_bytes(b"fixture")
            args = argparse.Namespace(
                input=str(src),
                title="Title",
                artist="Artist",
                genre="Jazz",
                playlist=None,
                no_import=True,
                offline=True,
                target=-16,
                peak=-1.5,
            )
            with patch.object(storage, "ROOT", Path(d) / "data"), patch(
                "builtins.input", side_effect=["", "", "", "2"]
            ), patch.object(workflow, "encode") as encode, patch.object(
                workflow, "music_call"
            ) as music:
                workflow.add(args)
                encode.assert_not_called()
                music.assert_not_called()
                self.assertFalse((Path(d) / "data").exists())


class InteractiveFlowTests(unittest.TestCase):
    def test_add_command_prompts_and_refreshes_library(self):
        with patch.object(cli.sys, "argv", ["music-add", "add"]), patch.object(
            cli.sys.stdin, "isatty", return_value=True
        ), patch("builtins.input", return_value="Artist Song"), patch.object(
            cli, "scan_library"
        ) as scan, patch.object(cli, "add") as add:
            self.assertEqual(cli.main(), 0)
            scan.assert_called_once()
            self.assertEqual(add.call_args[0][0].input, "Artist Song")

    def test_playlist_number_resolves_exact_name(self):
        lib = {"tracks": [], "playlists": ["Example B", "Example A"]}
        with patch("builtins.input", side_effect=["", "99", "2"]):
            self.assertEqual(
                library.pick_playlist({"artist": "MF DOOM", "genre": "Hip-Hop"}, lib),
                "Example A",
            )
        with patch("builtins.input", return_value="1"):
            self.assertIsNone(
                library.pick_playlist({"artist": "MF DOOM", "genre": "Hip-Hop"}, lib)
            )


class ImportRecoveryTests(unittest.TestCase):
    def test_music_failure_retains_saved_file_and_pending_history(self):
        import argparse

        with tempfile.TemporaryDirectory() as folder, patch.object(
            storage, "ROOT", Path(folder) / "data"
        ):
            src = Path(folder) / "original.wav"
            src.write_bytes(b"original")
            selected = workflow.SelectedInput(
                tags={"title": "Song", "artist": "Artist", "genre": "Jazz"},
                identity="file:fixture",
                path=src,
            )
            args = argparse.Namespace(target=-16, peak=-1.5, no_import=False)

            def fake_encode(source, destination, *args):
                destination.write_bytes(b"mp3")
                return {"final": {"lufs": -16}}

            with patch.object(
                workflow, "review_audio", return_value=(src, {"trimmed": False})
            ), patch.object(workflow, "encode", side_effect=fake_encode), patch.object(
                workflow, "music_call", side_effect=RuntimeError("Music unavailable")
            ):
                with self.assertRaisesRegex(RuntimeError, "Music unavailable"):
                    workflow.save_import(args, selected, selected.tags, None, [])
            history = storage.load("history.json", [])
            self.assertEqual(len(history), 1)
            self.assertFalse(history[0]["imported"])
            self.assertEqual(Path(history[0]["path"]).read_bytes(), b"mp3")
            self.assertEqual(src.read_bytes(), b"original")


class MusicImportReportingTests(unittest.TestCase):
    def test_playlist_failure_preserves_confirmed_import(self):
        from music_add import workflow

        entry = {"playlist": "Lessons", "path": "/tmp/example.mp3", "imported": False}
        with patch.object(
            workflow,
            "music_call",
            return_value="0123456789ABCDEF\nCould not finish adding to Lessons: Parameter error.",
        ) as call, patch.object(workflow, "save") as save:
            workflow.finish_music_import(entry, [entry])
        call.assert_called_once_with("import", "/tmp/example.mp3", "Lessons")
        self.assertTrue(entry["imported"])
        self.assertEqual(entry["music_id"], "0123456789ABCDEF")
        self.assertIn("Parameter error", entry["import_warning"])
        save.assert_called_once_with("history.json", [entry])
