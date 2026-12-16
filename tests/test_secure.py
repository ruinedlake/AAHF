import sys
import tempfile
import unittest
from pathlib import Path

from copilot.secure import clear_token, load_token, save_token


@unittest.skipUnless(sys.platform == "win32", "DPAPI only on Windows")
class TokenStorageTests(unittest.TestCase):
    def test_roundtrip_and_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "token.bin"
            self.assertTrue(save_token(path, "read-only-token"))
            self.assertEqual(load_token(path), "read-only-token")
            clear_token(path)
            self.assertFalse(path.exists())
            self.assertIsNone(load_token(path))

    def test_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(load_token(Path(tmp) / "none.bin"))


if __name__ == "__main__":
    unittest.main()
