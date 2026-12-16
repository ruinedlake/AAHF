import io
import json
import unittest
from enum import IntEnum
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from unittest.mock import patch

from copilot.cli import main
from copilot.box import save_box
from copilot.maa import _wait_for_operbox
from copilot.operators import Operator, OperatorTable
from copilot.roster import load_roster
from copilot.yituliu import fetch_yituliu_box


class Message(IntEnum):
    InternalError = 0
    InitFailed = 1
    AllTasksCompleted = 3
    TaskChainError = 10000
    TaskChainCompleted = 10002
    TaskChainStopped = 10004
    SubTaskExtraInfo = 20003


OWNED = {"id": "char_demo", "name": "样例干员", "own": True, "elite": 2, "level": 60}


def report(done):
    message = {"what": "OperBoxInfo", "details": {"done": done, "own_opers": [OWNED]}}
    return Message.SubTaskExtraInfo, json.dumps(message).encode("utf-8")


class MaaBoxTest(unittest.TestCase):
    def test_finished_capture_can_be_loaded(self):
        messages = Queue()
        messages.put((Message.TaskChainCompleted, b'{"taskchain": "Custom"}'))
        messages.put(report(False))
        messages.put(report(True))
        messages.put((Message.TaskChainCompleted, b"{}"))
        snapshot = _wait_for_operbox(messages, Message, 1)
        with TemporaryDirectory() as directory:
            output = Path(directory) / "box.json"
            save_box(output, snapshot)
            roster = load_roster(output)
            self.assertEqual(len(roster), 1)
            self.assertEqual(roster.get("样例干员").level, 60)

    def test_partial_capture_is_rejected(self):
        messages = Queue()
        messages.put(report(False))
        messages.put((Message.TaskChainCompleted, b"{}"))
        with self.assertRaisesRegex(RuntimeError, "没有收到完成"):
            _wait_for_operbox(messages, Message, 1)
        with TemporaryDirectory() as directory:
            output = Path(directory) / "box.json"
            output.write_text(json.dumps({"done": False, "own_opers": [OWNED]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "尚未完成"):
                load_roster(output)

    def test_failed_refresh_preserves_previous_snapshot(self):
        with TemporaryDirectory() as directory:
            output = Path(directory) / "box.json"
            output.write_text("previous", encoding="utf-8")
            with patch("copilot.maa.fetch_maa_box", side_effect=RuntimeError("模拟识别失败")):
                with patch("sys.stderr", new=io.StringIO()), patch("sys.stdout", new=io.StringIO()):
                    self.assertEqual(main(["fetch-box", "--output", str(output)]), 1)
            self.assertEqual(output.read_text(encoding="utf-8"), "previous")

    def test_gui_export_ignores_unowned_and_uses_selected_skill(self):
        rows = [
            {**OWNED, "mainSkillLevel": 7, "skills": [{"id": "a", "level": 3}, {"id": "b", "level": 0}]},
            {"id": "char_unowned", "name": "未持有干员", "own": False},
        ]
        with TemporaryDirectory() as directory:
            output = Path(directory) / "box.json"
            output.write_text(json.dumps(rows), encoding="utf-8")
            roster = load_roster(output)
            self.assertEqual(roster.names, {"样例干员"})
            self.assertEqual(roster.get("样例干员").masteries, {"a": 3, "b": 0})
            self.assertIs(roster.meets("样例干员", {"skill_level": 10}, skill=1)[0], True)
            self.assertIs(roster.meets("样例干员", {"skill_level": 10}, skill=2)[0], False)
            self.assertIsNone(roster.meets("样例干员", {"skill_level": 10}, skill=3)[0])

    def test_yituliu_conversion_retains_skills_equips_and_unknown_ids(self):
        skills = [{"id": "a", "level": 3}]
        equips = [{"id": "mod_demo", "type": "X", "level": 2}]
        table = OperatorTable([Operator("char_demo", "样例干员", "PIONEER", "bearer", 4, 1, 8)])
        result = {"code": 200, "data": [
            {"id": "char_demo", "level": 60, "evolvePhase": 2, "potentialRank": 4,
             "mainSkillLevel": 7, "skills": skills, "equips": equips},
            {"id": "char_new", "level": 1, "evolvePhase": 0, "potentialRank": 1},
        ]}
        response = io.BytesIO(json.dumps(result).encode("utf-8"))
        response.status = 200
        with patch("copilot.yituliu.HTTPSConnection") as connection:
            client = connection.return_value
            client.getresponse.return_value = response
            snapshot = fetch_yituliu_box("demo-token", table, 10)
            client.request.assert_called_once_with(
                "GET", "/open-api/operator/info", headers={"Authorization": "demo-token"},
            )
        first, second = snapshot["own_opers"]
        self.assertEqual((first["name"], first["potential"], first["skills"], first["equips"]),
                         ("样例干员", 4, skills, equips))
        self.assertEqual(second["id"], "char_new")
