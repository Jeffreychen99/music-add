import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from music_add import (
    audio,
    core,
    review,
)


@unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required"
)
class AudioTests(unittest.TestCase):
    def test_real_encoding_loudness_and_tags(self):
        with tempfile.TemporaryDirectory() as d:
            src, out = (Path(d) / "quiet.wav", Path(d) / "out.mp3")
            core.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:duration=4",
                    "-af",
                    "volume=0.1",
                    src,
                ]
            )
            tags = {
                "title": "Song 日本語",
                "artist": 'Artist "Quoted"',
                "genre": "Hip-Hop",
            }
            report = audio.encode(src, out, tags)
            self.assertLessEqual(report["final"]["peak"], -1.45)
            self.assertAlmostEqual(report["final"]["lufs"], -16, delta=0.6)
            metadata = json.loads(
                core.run(
                    [
                        "ffprobe",
                        "-v",
                        "error",
                        "-show_entries",
                        "format_tags",
                        "-of",
                        "json",
                        out,
                    ]
                )
            )["format"]["tags"]
            for k, v in tags.items():
                self.assertEqual(metadata[k], v)

    def test_silence_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "silence.wav"
            core.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc=r=44100:cl=stereo",
                    "-t",
                    "1",
                    src,
                ]
            )
            with self.assertRaises(RuntimeError):
                audio.gain_for(audio.measure(src), -16, -1.5)


@unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required"
)
class TrimTests(unittest.TestCase):
    def fixture(self, folder):
        path = Path(folder) / "edges.wav"
        core.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "aevalsrc=if(between(t\\,1\\,4)\\,0.3*sin(2*PI*440*t)\\,0):s=44100:d=6",
                path,
            ]
        )
        return path

    def test_scan_and_confirmed_trim_retains_padding(self):
        with tempfile.TemporaryDirectory() as d:
            src = self.fixture(d)
            original = src.read_bytes()
            scan = audio.scan_boundaries(src)
            self.assertAlmostEqual(scan["start"], 0.85, delta=0.03)
            self.assertAlmostEqual(scan["end"], 4.25, delta=0.03)
            with patch.object(review, "choose", return_value="apply") as menu:
                processed, report = review.review_audio(src, Path(d))
            self.assertEqual(menu.call_args.args[0][0], "apply")
            self.assertIn(
                "Suggested: trim edge silence", menu.call_args.args[1]("apply")
            )
            self.assertTrue(report["trimmed"])
            self.assertAlmostEqual(audio.audio_duration(processed), 3.4, delta=0.06)
            self.assertEqual(src.read_bytes(), original)

    def test_keep_never_trims(self):
        with tempfile.TemporaryDirectory() as d:
            src = self.fixture(d)
            with patch.object(review, "choose", return_value="keep"), patch.object(
                review, "trim_audio"
            ) as trim:
                processed, report = review.review_audio(src, Path(d))
                self.assertEqual(processed, src)
                self.assertFalse(report["trimmed"])
                trim.assert_not_called()

    def test_preview_then_manual_trim_requires_apply(self):
        with tempfile.TemporaryDirectory() as d:
            src = self.fixture(d)
            with patch.object(
                review, "choose", side_effect=["preview", "manual", "apply"]
            ), patch.object(review, "preview_boundaries") as preview, patch(
                "builtins.input", side_effect=["0:01.2", "0:03.5"]
            ):
                processed, report = review.review_audio(src, Path(d))
                preview.assert_called_once()
                self.assertEqual(report["kept_start"], 1.2)
                self.assertEqual(report["kept_end"], 3.5)
                self.assertAlmostEqual(audio.audio_duration(processed), 2.3, delta=0.02)

    def test_timestamp_validation(self):
        self.assertEqual(audio.parse_timestamp("1:02.5"), 62.5)
        for text in ("nan", "-1", "1:99", "1:2:3:4", "abc"):
            with self.assertRaises(ValueError):
                audio.parse_timestamp(text)

    def test_cancel_does_not_encode(self):
        with tempfile.TemporaryDirectory() as d:
            src = self.fixture(d)
            with patch.object(review, "choose", return_value="cancel"), patch.object(
                review, "trim_audio"
            ) as trim:
                with self.assertRaises(KeyboardInterrupt):
                    review.review_audio(src, Path(d))
                trim.assert_not_called()


@unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required"
)
class FadeTests(unittest.TestCase):
    def test_real_fades_at_kept_boundaries_preserve_duration(self):
        import struct

        with tempfile.TemporaryDirectory() as d:
            src, dest = (Path(d) / "constant.wav", Path(d) / "faded.wav")
            core.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "aevalsrc=0.5:s=8000:d=5",
                    src,
                ]
            )
            audio.trim_audio(src, dest, 1, 4, 0.5, 1)
            self.assertAlmostEqual(audio.audio_duration(dest), 3, delta=0.01)
            raw = subprocess.run(
                ["ffmpeg", "-v", "error", "-i", str(dest), "-f", "f32le", "-"],
                capture_output=True,
                check=True,
            ).stdout
            values = struct.unpack("<" + "f" * (len(raw) // 4), raw)
            self.assertLess(abs(values[0]), 0.001)
            self.assertAlmostEqual(values[8000], 0.5, delta=0.001)
            self.assertLess(abs(values[-1]), 0.001)

    def test_invalid_fades_rejected(self):
        for start, end in [(-1, 0), (float("nan"), 0), (2, 2)]:
            with self.assertRaises(ValueError):
                audio.validate_fades(start, end, 3)

    def test_review_fades_preview_and_explicit_apply(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "source.wav"
            src.write_bytes(b"original")
            scan = {"duration": 10, "start": 0, "end": 10, "edge_gaps": []}
            with patch.object(
                review, "scan_boundaries", return_value=scan
            ), patch.object(
                review, "choose", side_effect=["fades", "preview", "apply"]
            ), patch("builtins.input", side_effect=["0.2", "0.7"]), patch.object(
                review, "preview_boundaries"
            ) as preview, patch.object(review, "trim_audio") as trim:
                processed, report = review.review_audio(src, Path(d))
                preview.assert_called_once_with(src, Path(d), 0, 10, 10, 0.2, 0.7)
                trim.assert_called_once_with(src, processed, 0, 10, 0.2, 0.7)
                self.assertEqual(report["fade_out_seconds"], 0.7)
                self.assertFalse(report["trimmed"])

    def test_keep_discards_pending_fades(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "source.wav"
            scan = {"duration": 10, "start": 0, "end": 10, "edge_gaps": []}
            with patch.object(
                review, "scan_boundaries", return_value=scan
            ), patch.object(review, "choose", side_effect=["fades", "keep"]), patch(
                "builtins.input", side_effect=["0.2", "0.7"]
            ), patch.object(review, "trim_audio") as trim:
                processed, report = review.review_audio(src, Path(d))
                self.assertEqual(processed, src)
                self.assertEqual(report["fade_out_seconds"], 0)
                trim.assert_not_called()
