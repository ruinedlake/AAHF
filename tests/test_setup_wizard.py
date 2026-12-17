import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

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
        with (tempfile.TemporaryDirectory() as tmp,
              patch("copilot.maa.subprocess.run", return_value=SimpleNamespace(stdout=output, stderr="", returncode=0))):
            devices, note = adb_devices("adb.exe", root=Path(tmp))
        self.assertEqual(devices, ["127.0.0.1:16384"])

    @unittest.skipUnless(sys.platform == "win32", "Windows ADB 临时目录")
    def test_discovery_and_connection_use_private_adb_temp_without_changing_parent(self):
        before = os.environ.get("TEMP"), os.environ.get("TMP")
        adb = r"C:\Program Files\MuMu\adb.exe"
        with (tempfile.TemporaryDirectory() as tmp,
              patch("copilot.maa.subprocess.run", return_value=subprocess.CompletedProcess([], 0, "", "")) as run):
            root = Path(tmp)
            runtime = root / ".runtime"
            adb_devices(adb, root=root)
            sdk = Mock()
            sdk.load.return_value = True
            instance = sdk.return_value

            def connect(*args):
                self.assertEqual(run.call_args.args[0], [adb, "start-server"])
                return True

            instance.connect.side_effect = connect
            maa._connect(sdk, Mock(), Mock(), None, root, runtime / "maa", {}, {}, "Official",
                         adb, "127.0.0.1:16384", "MuMuEmulator12")
            instance.connect.assert_called_once_with(adb, "127.0.0.1:16384", "MuMuEmulator12")
            self.assertEqual([call.args[0][1] for call in run.call_args_list], ["devices", "start-server"])
            self.assertTrue((runtime / "adb").is_dir())
            for call in run.call_args_list:
                env = call.kwargs["env"]
                self.assertEqual(Path(env["TEMP"]), (runtime / "adb").resolve())
                self.assertEqual(env["TMP"], env["TEMP"])
                self.assertEqual(call.kwargs["creationflags"], subprocess.CREATE_NO_WINDOW)
                self.assertEqual(call.kwargs["timeout"], 8.0)
        self.assertEqual((os.environ.get("TEMP"), os.environ.get("TMP")), before)

    @unittest.skipUnless(sys.platform == "win32", "Windows ADB 启动错误")
    def test_adb_start_error_points_to_log_or_timeout(self):
        with patch("copilot.maa.run_adb") as run:
            run.return_value = subprocess.CompletedProcess([], 1, "", "cannot open adb.log: Permission denied")
            with self.assertRaisesRegex(RuntimeError, "写入权限"):
                maa._start_adb_server("adb.exe", Path(".runtime"))
            run.side_effect = subprocess.TimeoutExpired("adb.exe", 8)
            with self.assertRaisesRegex(RuntimeError, "启动 ADB 服务超时"):
                maa._start_adb_server("adb.exe", Path(".runtime"))

    def test_detect_address_uses_adb_devices(self):
        with patch("copilot.setup_wizard.adb_devices", return_value=(["127.0.0.1:16384"], "")):
            self.assertEqual(detect_address("adb.exe"), "127.0.0.1:16384")


if __name__ == "__main__":
    unittest.main()
