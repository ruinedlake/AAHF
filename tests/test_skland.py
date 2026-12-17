import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch

from copilot.box import cached_boxes, save_box, skland_box_path
from copilot.cli import DEFAULT_TABLE, main
from copilot.operators import load_table
from copilot.roster import load_roster
from copilot.skland import PASSPORT, SKLAND, Role, SklandClient, SklandError, convert_characters


def character(level=70):
    return {
        "id": "char_103_angel", "evolvePhase": 2, "level": level, "potentialRank": 0, "mainSkillLevel": 7,
        "skills": [{"level": 0}, {"level": 1}, {"id": "skchr_angel_3", "level": 3}],
        "equips": [{"id": "uniequip_001_angel", "level": 1}, {"id": "uniequip_002_angel", "level": 3}],
        "nickname": "不应被保存",
    }


def response(data, status=200):
    stream = io.BytesIO(json.dumps(data).encode())
    stream.status = status
    return stream


class SklandTests(unittest.TestCase):
    def setUp(self):
        self.table = load_table(DEFAULT_TABLE)
        self.stop = Event()
        self.client = SklandClient(self.stop)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.yituliu = Path(temp.name) / "OperBoxData.yituliu.json"
        self.path = skland_box_path(self.yituliu)

    def test_scan_confirm_select_bound_role_and_read_training(self):
        responses = [
            {"status": 0, "data": {"scanId": "test-scan"}},
            {"status": 100}, {"status": 101}, {"status": 101},
            {"status": 0, "data": {"scanCode": "test-code"}},
            {"status": 0, "data": {"token": "test-passport"}},
            {"status": 0, "data": {"code": "test-grant"}},
            {"code": 0, "data": {"cred": "test-cred", "token": "test-key"}},
            {"code": 0, "data": {"list": [
                {"appCode": "other", "bindingList": [{"uid": "6789"}]},
                {"appCode": "arknights", "bindingList": [
                    {"uid": "11223344", "nickName": "测试甲", "channelName": "官服"},
                    {"uid": "22114433", "nickName": "测试乙", "channelName": "B服"},
                    {"uid": "22114433"}, {"uid": "invalid"},
                ]},
            ]}},
            {"code": 0, "data": {"characters": [character()]}},
        ]
        scanned = Mock()
        with (patch("copilot.skland.HTTPSConnection") as connect, patch.object(self.stop, "wait", return_value=False)):
            conn = connect.return_value
            conn.getresponse.side_effect = [response(item) for item in responses]
            scan_id = self.client.create_login()
            self.client.wait_for_login(scan_id, scanned)
            scanned.assert_called_once_with()
            roles = self.client.roles()
            self.assertEqual(len(roles), 2)
            self.assertIn("尾号 4433", roles[1].label())
            self.assertNotIn("22114433", roles[1].label())
            with self.assertRaises(SklandError):
                self.client.fetch_box(Role("111", "未绑定", ""), self.table)
            snapshot = self.client.fetch_box(roles[1], self.table)
            self.assertEqual([c.args[0] for c in connect.call_args_list], [PASSPORT] * 7 + [SKLAND] * 3)
            self.assertEqual(conn.request.call_args.args[1], "/api/v1/game/cultivate/player?uid=22114433")
            headers = conn.request.call_args.args[3]
            self.assertEqual(headers["cred"], "test-cred")
            self.assertRegex(headers["sign"], r"^[0-9a-f]{32}$")
            self.assertNotIn("test-key", headers.values())
            self.assertEqual(conn.close.call_count, len(responses))
        self.client.close()
        with self.assertRaises(SklandError):
            self.client.roles()
        self.assertEqual(snapshot["source"], "skland")
        save_box(self.path, snapshot)
        saved = self.path.read_text(encoding="utf-8")
        for value in ("22114433", "测试乙", "不应被保存", "test-scan", "test-cred", "test-key", "test-passport"):
            self.assertNotIn(value, saved)
        roster = load_roster(self.path)
        owned = roster.get("能天使")
        self.assertEqual((owned.elite, owned.level, owned.potential, owned.rarity), (2, 70, 1, 6))
        self.assertEqual(owned.skill_mastery_levels, (0, 1, 3))
        self.assertEqual(owned.module_levels, {"X": 3})
        requirements = {"module": 1, "module_level": 3, "skill_level": 10}
        self.assertTrue(roster.meets("能天使", requirements, skill=3)[0])
        self.assertFalse(roster.meets("能天使", requirements, skill=2)[0])

    def test_cancel_timeout_and_expired_qr(self):
        with patch.object(self.client, "_request", return_value={"status": 102}):
            with self.assertRaisesRegex(SklandError, "过期"):
                self.client.check_login("demo")
        with patch("copilot.skland.monotonic", side_effect=[0, 120]):
            with self.assertRaisesRegex(SklandError, "过期"):
                self.client.wait_for_login("demo", Mock())
        self.stop.set()
        with patch("copilot.skland.HTTPSConnection") as connect:
            with self.assertRaisesRegex(SklandError, "取消"):
                self.client.create_login()
            with self.assertRaisesRegex(SklandError, "取消"):
                self.client.wait_for_login("demo", Mock())
            connect.assert_not_called()

    def test_login_errors_and_no_roles_do_not_leak_response(self):
        with patch("copilot.skland.HTTPSConnection") as connect:
            conn = connect.return_value
            conn.getresponse.side_effect = [
                response({"status": 403, "message": "private-value"}), response({"cred": "private-value"}, 429),
                OSError("private-value"),
            ]
            for _ in range(3):
                with self.assertRaises(SklandError) as exc:
                    self.client.create_login()
                self.assertNotIn("private-value", str(exc.exception))
        with patch.object(self.client, "_read", return_value={"list": []}):
            with self.assertRaisesRegex(SklandError, "没有找到绑定"):
                self.client.roles()

    def test_invalid_data_and_unknown_module_are_not_guessed(self):
        for items in ([], [character(0)], [character(True)], [character(), character()], [{}]):
            with self.assertRaises(SklandError):
                convert_characters(items, self.table)
        row = character()
        row["equips"] = [{"id": "uniequip_002_angel", "level": 1, "locked": True},
                         {"id": "uniequip_020_new", "level": 2}]
        row["skills"] = [None, {"level": 8}]
        saved = convert_characters([row], self.table)["own_opers"][0]
        self.assertEqual(saved["skills"], [{"level": None}, {"level": None}])
        self.assertEqual(saved["equips"][0]["level"], 0)
        self.assertNotIn("type", saved["equips"][1])

    def test_latest_web_snapshot_then_maa(self):
        maa = self.path.with_name("OperBoxData.json")
        maa.touch()
        self.assertEqual(cached_boxes(self.yituliu, maa), [maa])
        self.yituliu.touch()
        self.path.touch()
        os.utime(self.yituliu, (10, 10))
        self.assertEqual(cached_boxes(self.yituliu, maa), [self.path, self.yituliu, maa])
        os.utime(self.path, (1, 1))
        self.assertEqual(cached_boxes(self.yituliu, maa)[0], self.yituliu)

    @unittest.skipUnless(find_spec("tkinter"), "需要 Tkinter")
    def test_cli_saves_separate_cache_and_keeps_it_on_cancel(self):
        snapshot = convert_characters([character()], self.table)
        self.yituliu.write_bytes(b"original")
        args = ["fetch-box", "--source", "skland", "--timeout", "90"]
        with (patch("copilot.cli.YITULIU_BOX", self.yituliu), redirect_stdout(io.StringIO()),
              redirect_stderr(io.StringIO()), patch("copilot.gui_skland.fetch_with_window") as login):
            login.return_value = snapshot
            self.assertEqual(main(args), 0)
            login.assert_called_once_with(DEFAULT_TABLE, 90)
            self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), snapshot)
            before = self.path.read_bytes()
            login.side_effect = SklandError("取消")
            self.assertEqual(main(args), 1)
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(self.yituliu.read_bytes(), b"original")
