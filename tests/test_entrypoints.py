import subprocess
import tempfile
import unittest
from pathlib import Path


class EntrypointTests(unittest.TestCase):
    def test_launcher_works_from_another_directory(self):
        launcher = Path(__file__).resolve().parents[1] / "music-add"
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [str(launcher), "--help"],
                cwd=directory,
                capture_output=True,
                text=True,
                check=True,
            )
        self.assertIn("usage: music-add", result.stdout)
        self.assertIn("Find clean audio", result.stdout)
        self.assertIn("analyze", result.stdout)
