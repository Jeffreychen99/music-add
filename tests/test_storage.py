import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from music_add import storage


class StorageFailureTests(unittest.TestCase):
    def test_failed_save_preserves_existing_data_and_cleans_temporary_file(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(
            storage, "ROOT", Path(folder)
        ):
            storage.save("history.json", [{"title": "Existing"}])
            with patch.object(storage.os, "replace", side_effect=OSError("disk error")):
                with self.assertRaises(OSError):
                    storage.save("history.json", [{"title": "Replacement"}])
            self.assertEqual(storage.load("history.json", []), [{"title": "Existing"}])
            self.assertEqual([p.name for p in Path(folder).iterdir()], ["history.json"])

    def test_import_lock_is_exclusive_and_released_after_failure(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(
            storage, "ROOT", Path(folder)
        ):
            with self.assertRaisesRegex(ValueError, "failure"):
                with storage.import_lock():
                    with self.assertRaisesRegex(RuntimeError, "Another music-add"):
                        with storage.import_lock():
                            self.fail("Second import acquired the lock")
                    raise ValueError("failure")
            with storage.import_lock():
                pass
