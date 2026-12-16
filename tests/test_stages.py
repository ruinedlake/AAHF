import unittest
from pathlib import Path

from copilot.stages import load_stages

ROOT = Path(__file__).resolve().parent.parent
STAGES = ROOT / "data" / "stages.json"


@unittest.skipUnless(STAGES.exists(), "缺少 data/stages.json，先跑 scripts/trim_stages.py")
class StageIndexTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = load_stages(STAGES)

    def test_display_code_prefers_normal(self):
        stage = self.index.resolve("1-7")
        self.assertIsNotNone(stage)
        self.assertEqual(stage.stage_id, "main_01-07")
        self.assertEqual(stage.difficulty, "NORMAL")
        self.assertEqual(stage.name, "暴君")

    def test_internal_id(self):
        stage = self.index.resolve("main_01-07")
        self.assertIsNotNone(stage)
        self.assertEqual(stage.code, "1-7")

    def test_chinese_name(self):
        stage = self.index.resolve("暴君")
        self.assertIsNotNone(stage)
        self.assertEqual(stage.stage_id, "main_01-07")

    def test_hard_difficulty(self):
        stage = self.index.resolve("1-7", "突袭")
        self.assertIsNotNone(stage)
        self.assertEqual(stage.stage_id, "main_01-07#f#")
        self.assertEqual(stage.difficulty, "FOUR_STAR")

    def test_hard_difficulty_alias(self):
        stage = self.index.resolve("1-7", "four_star")
        self.assertEqual(stage.stage_id, "main_01-07#f#")

    def test_internal_id_honors_explicit_difficulty(self):
        raid = self.index.resolve("main_01-07", "突袭")
        self.assertEqual(raid.stage_id, "main_01-07#f#")
        self.assertEqual(raid.prts_id, "main_01-07")
        self.assertEqual(self.index.resolve(raid.stage_id, "normal").stage_id, raid.prts_id)
        self.assertIsNone(self.index.resolve("main_01-07", "wrong"))

    def test_unknown_stage(self):
        self.assertIsNone(self.index.resolve("这一关不存在"))

    def test_options_lists_both_difficulties(self):
        options = self.index.options("1-7")
        ids = {stage.stage_id for stage in options}
        self.assertIn("main_01-07", ids)
        self.assertIn("main_01-07#f#", ids)

    def test_campaign_stage_and_listing(self):
        stage = self.index.resolve("龙门外环")
        self.assertIsNotNone(stage)
        self.assertEqual(stage.stage_id, "camp_02")
        self.assertTrue(stage.is_campaign)
        self.assertIn("剿灭", stage.describe())
        campaigns = self.index.campaigns()
        self.assertGreater(len(campaigns), 0)
        self.assertIn(stage, campaigns)


if __name__ == "__main__":
    unittest.main()
