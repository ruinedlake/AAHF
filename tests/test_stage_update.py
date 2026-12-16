import unittest

from copilot.stage_update import looks_like_new_stage, trim_stage_table


class StageUpdateTests(unittest.TestCase):
    def test_looks_like_new_stage(self):
        self.assertTrue(looks_like_new_stage("DS-EX-1"))
        self.assertTrue(looks_like_new_stage("IW-EX-8"))
        self.assertTrue(looks_like_new_stage("H14-2"))
        self.assertTrue(looks_like_new_stage("16-1"))
        self.assertTrue(looks_like_new_stage("act56side_ex01"))
        self.assertTrue(looks_like_new_stage("1-7"))
        self.assertFalse(looks_like_new_stage("暴君"))
        self.assertFalse(looks_like_new_stage(""))

    def test_trim_stage_table_filters_and_sorts(self):
        raw = {"stages": {
            "act56side_ex01": {"code": "DS-EX-1", "name": "坏巫婆", "difficulty": "NORMAL",
                               "zoneId": "act56side_zone2", "levelId": "x", "stageType": "ACTIVITY"},
            "no_code": {"code": "", "name": "无代号"},
            "main_01-07": {"code": "1-7", "name": "暴君", "difficulty": "NORMAL",
                           "zoneId": "main_01", "levelId": "y", "stageType": "MAIN"},
        }}
        rows = trim_stage_table(raw)
        self.assertEqual([row["stageId"] for row in rows], ["act56side_ex01", "main_01-07"])
        self.assertEqual(rows[0]["code"], "DS-EX-1")
        self.assertEqual(set(rows[1]), {"stageId", "code", "name", "difficulty", "zoneId", "levelId", "stageType"})

    def test_trim_rejects_missing_stages(self):
        with self.assertRaises(ValueError):
            trim_stage_table({"levels": {}})


if __name__ == "__main__":
    unittest.main()
