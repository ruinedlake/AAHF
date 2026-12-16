from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from copilot.generate import prepare_generated, save_generated
from copilot.draft_preview import format_draft
from copilot.model import load_job
from copilot.roster import Owned, Roster
from copilot.stages import Stage


class GeneratedJobTest(unittest.TestCase):
    def setUp(self):
        self.context = SimpleNamespace(
            stage=Stage("main_01-07", "1-7", "暴君", "NORMAL"),
            roster=Roster([Owned("芬", elite=1, level=55)]),
            warnings=["敌人信息待补。"],
            reference_ids=(123,),
            positions={"芬": "MELEE"},
            tiles=[[{"buildableType": 1}, {"buildableType": 2}, {"buildableType": 0}]],
        )
        self.raw = {
            "stage_name": "main_01-07",
            "opers": [{"name": "芬", "skill": 1, "skill_usage": 1}],
            "actions": [
                {"type": "Deploy", "name": "芬", "direction": "Left", "location": [0, 0], "costs": 9},
                {"type": "SkillDaemon"},
            ],
            "doc": {"title": "先锋开局"},
        }

    def test_job_is_valid_and_saved_as_an_unverified_draft(self):
        result = prepare_generated(self.raw, self.context)
        self.assertEqual(result.warnings, ["敌人信息待补。"])
        with TemporaryDirectory() as folder:
            output = Path(folder) / "draft.json"
            save_generated(result, output)
            job = load_job(output)
            self.assertEqual(job.stage_name, "main_01-07")
            self.assertEqual(job.opers[0].name, "芬")
            self.assertEqual(job.actions[0].location, [0, 0])
            self.assertIn("未实机演习", job.doc["details"])
            self.assertIn("#123", job.doc["details"])
            with self.assertRaises(FileExistsError):
                save_generated(result, output)

    def test_wrong_stage_or_difficulty_is_rejected(self):
        self.raw["stage_name"] = "main_01-07#f#"
        with self.assertRaisesRegex(ValueError, "关卡.*不一致"):
            prepare_generated(self.raw, self.context)

    def test_unowned_operator_is_rejected(self):
        self.raw["opers"][0]["name"] = "能天使"
        with self.assertRaisesRegex(ValueError, "已持有"):
            prepare_generated(self.raw, self.context)

    def test_invalid_deployment_is_rejected(self):
        for position, message in [
            ([True, 0], "非负整数"),
            ([99, 99], "超出地图"),
            ([1, 0], "部署类型不符"),
            ([2, 0], "禁止部署"),
        ]:
            with self.subTest(position=position):
                self.raw["actions"][0]["location"] = position
                with self.assertRaisesRegex(ValueError, message):
                    prepare_generated(self.raw, self.context)

    def test_ai_can_only_require_confirmed_module_branches_and_levels(self):
        self.context.roster.get("芬").module_levels = {"X": 3, "Y": 1, "D": 0}
        oper = self.raw["opers"][0]
        oper["requirements"] = {"module": 1, "module_level": 2}
        result = prepare_generated(self.raw, self.context)
        self.assertIn("X 模组 ≥2级", format_draft(result))
        for required in ({"module": 2, "module_level": 2}, {"module": 4}, {"module": 5},
                         {"module": 7}, {"module_level": 1}, {"module": 1, "module_level": 4}):
            with self.subTest(required=required):
                oper["requirements"] = required
                with self.assertRaisesRegex(ValueError, "模组"):
                    prepare_generated(self.raw, self.context)

    def test_absolute_timer_requires_reset_action(self):
        self.raw["actions"][0]["elapsed_time"] = 1000
        with self.assertRaisesRegex(ValueError, "ResetStopwatch"):
            prepare_generated(self.raw, self.context)
