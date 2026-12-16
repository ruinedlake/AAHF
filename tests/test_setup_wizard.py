import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from copilot import maa
from copilot.setup_wizard import adb_devices, detect_address, detect_maa, save_config


class SetupWizardTests(unittest.TestCase):
    def test_save_config_keeps_relative_maa_dir_and_merges(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tools" / "MAA").mkdir(parents=True)
            (root / "config").mkdir()
            (root / "config" / "maa.local.json").write_text('{"old": 1}', encoding="utf-8")
            path = save_config(root, {
                "maa_dir": str(root / "tools" / "MAA"),
                "adb": r"C:\emulator\adb.exe",
                "address": "127.0.0.1:16384",
                "connection": "MuMuEmulator12",
                "touch": "MaaTouch",
            })
            data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["maa_dir"], "tools/MAA")
        self.assertEqual(data["adb"], r"C:\emulator\adb.exe")
        self.assertEqual(data["address"], "127.0.0.1:16384")
        self.assertEqual(data["old"], 1)

    def test_gui_settings_prefers_local_connection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            maa_dir = root / "tools" / "MAA"
            (maa_dir / "Python" / "asst").mkdir(parents=True)
            (maa_dir / "MaaCore.dll").write_bytes(b"")
            (maa_dir / "Python" / "asst" / "asst.py").write_text("", encoding="utf-8")
            (root / "config").mkdir()
            (root / "config" / "maa.local.json").write_text(json.dumps({
                "maa_dir": "tools/MAA", "adb": "C:/adb.exe",
                "address": "127.0.0.1:16384", "connection": "MuMuEmulator12",
                "touch": "MuMuExtras",
            }), encoding="utf-8")
            settings, performance, client = maa._gui_settings(maa_dir, root)
        self.assertEqual(settings["AdbPath"], "C:/adb.exe")
        self.assertEqual(settings["Address"], "127.0.0.1:16384")
        self.assertEqual(settings["Config"], "MuMuEmulator12")
        self.assertEqual(settings["TouchMode"], "MuMuExtras")
        self.assertEqual(performance, {})
        self.assertEqual(client, "Official")

    def test_detect_maa_requires_core_and_sdk(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            maa_dir = root / "tools" / "MAA"
            (maa_dir / "Python" / "asst").mkdir(parents=True)
            (maa_dir / "Python" / "asst" / "asst.py").write_text("", encoding="utf-8")
            self.assertIsNone(detect_maa(root))
            (maa_dir / "MaaCore.dll").write_bytes(b"")
            self.assertEqual(detect_maa(root), maa_dir.resolve())

    def test_adb_devices_parses_online_device(self):
        output = "List of devices attached\n127.0.0.1:16384\tdevice\n127.0.0.1:5555\toffline\n\n"
        with patch("copilot.setup_wizard.subprocess.run",
                   return_value=SimpleNamespace(stdout=output, stderr="", returncode=0)):
            devices, note = adb_devices("adb.exe")
        self.assertEqual(devices, ["127.0.0.1:16384"])

    def test_detect_address_uses_adb_devices(self):
        with patch("copilot.setup_wizard.adb_devices", return_value=(["127.0.0.1:16384"], "")):
            self.assertEqual(detect_address("adb.exe"), "127.0.0.1:16384")


if __name__ == "__main__":
    unittest.main()
