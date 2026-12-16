import unittest

from copilot.draft_preview import format_context, format_draft, format_practice
from copilot.generate import GeneratedJob
from copilot.generation_context import GenerationContext
from copilot.model import Job
from copilot.roster import Owned, Roster
from copilot.stages import Stage


class DraftPreviewTest(unittest.TestCase):
    def setUp(self):
        self.stage = Stage("main_01-07", "1-7", "暴君", "NORMAL")

    def test_distinguishes_missing_map_and_waves_from_empty_enemies(self):
        context = GenerationContext(
            self.stage, Roster([Owned("芬")]),
            {"stage": {"enemy_refs": []}, "references": [{"job_id": 123}, {"job_id": None}]},
            ["缺少可用的敌人波次和出场时序。"], None,
        )
        preview = format_context(context)
        self.assertIn("地图 · 未获取", preview)
        self.assertIn("出怪波次 · 未获取", preview)
        self.assertIn("敌人资料 · 0 条", preview)
        self.assertIn("参考作业 · 2 份（#123、本地 JSON）", preview)

    def test_includes_coordinates_and_meaningful_action_conditions(self):
        draft = Job.from_dict({
            "stage_name": self.stage.stage_id,
            "opers": [{"name": "芬", "skill": 1, "skill_usage": 2, "skill_times": 3}],
            "actions": [
                {"type": "Deploy", "location": [0, 0], "direction": "Left", "name": "芬", "costs": 7, "kills": 0},
                {"type": "Skill", "name": "芬", "cost_changes": -2, "timeout": 0},
            ],
        })
        text = format_draft(GeneratedJob(draft, self.stage, ["费用待核对"], (123,)))
        self.assertLess(text.index("费用待核对"), text.index("编队与技能"))
        self.assertIn("芬 · 技能 1 · 自动使用 3 次", text)
        self.assertIn("部署 · 芬 · [0, 0] · 朝向 左 · 费用 ≥ 7", text)
        self.assertIn("费用变化 -2／仅检查一次", text)
        self.assertNotIn("击杀 ≥ 0", text)

    def test_completed_task_unknown_star_count_and_report_error(self):
        report = {
            "maa_status": "completed", "stars": None,
            "actions": [{"action": "Deploy", "target": "芬"}],
            "report_error": "目标目录无法写入",
        }
        text = format_practice(report)
        self.assertIn("结算 · 星级待确认", text)
        self.assertIn("最后回调 · 部署 · 芬", text)
        self.assertIn("报告写入错误 · 目标目录无法写入", text)
        self.assertIn("结算 · 0 星", format_practice({**report, "stars": 0}))
