"""Verify the audit shares import normalization and handles real audio."""

import shutil
import tempfile
import unittest
from pathlib import Path

from music_add.audio import DEFAULT_CEILING, DEFAULT_TARGET, encode
from music_add.audit import audit_track
from music_add.core import run


@unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg required")
class LoudnessAuditTests(unittest.TestCase):
    def test_quiet_recording_prediction_matches_imported_output(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "quiet.wav"
            final = Path(folder) / "normalized.mp3"
            run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:duration=5",
                    "-af",
                    "volume=-15dB",
                    source,
                ]
            )
            report = audit_track({"path": str(source)})
            encoded = encode(
                source, final, {"title": "Test", "artist": "Test", "genre": "Audio"}
            )
            self.assertGreater(report["safe_gain_db"], 10)
            self.assertIsNotNone(report["loud_section_lufs"])
            self.assertAlmostEqual(
                report["safe_gain_db"], encoded["gain_db"], delta=0.3
            )
            self.assertAlmostEqual(
                report["predicted_lufs"], encoded["final"]["lufs"], delta=0.5
            )
            self.assertEqual(encoded["target_lufs"], DEFAULT_TARGET)
            self.assertEqual(encoded["ceiling_dbtp"], DEFAULT_CEILING)
