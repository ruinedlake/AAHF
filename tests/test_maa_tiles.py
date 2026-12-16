import json
import tempfile
import unittest
from pathlib import Path

from copilot.maa import stage_supported
from copilot.maa_tiles import ensure_stage_tile, overview_key, tile_filename
from copilot.stages import Stage


class MaaTileSyncTests(unittest.TestCase):
    def test_filename_and_key_follow_maa_convention(self):
        stage = Stage("act56side_ex02", "DS-EX-2", "空心洞", "NORMAL",
                      level_id="Activities/act56side/level_act56side_ex02")
        self.assertEqual(
            tile_filename(stage),
            "act56side_ex02-activities-act56side-level_act56side_ex02.json",
        )
        self.assertEqual(
            overview_key(stage),
            "act56side_ex02-activities/act56side/level_act56side_ex02",
        )

    def test_existing_overview_short_circuits(self):
        with tempfile.TemporaryDirectory() as tmp:
            maa = Path(tmp) / "MAA"
            folder = maa / "resource" / "Arknights-Tile-Pos"
            folder.mkdir(parents=True)
            (folder / "overview.json").write_text(json.dumps({
                "x": {"stageId": "act56side_ex02"},
            }), encoding="utf-8")
            stages = Path(tmp) / "stages.json"
            stages.write_text(json.dumps([{
                "stageId": "act56side_ex02", "code": "DS-EX-2", "name": "空心洞",
                "difficulty": "NORMAL", "zoneId": "z",
                "levelId": "Activities/act56side/level_act56side_ex02", "stageType": "ACTIVITY",
            }], ensure_ascii=False), encoding="utf-8")
            ok, message = ensure_stage_tile(maa, "act56side_ex02", stages)
            self.assertTrue(ok)
            self.assertEqual(message, "已存在")


class MaaStageSupportTests(unittest.TestCase):
    def test_stage_supported_reads_overview(self):
        with tempfile.TemporaryDirectory() as tmp:
            maa = Path(tmp) / "MAA"
            folder = maa / "resource" / "Arknights-Tile-Pos"
            folder.mkdir(parents=True)
            (folder / "overview.json").write_text(json.dumps({
                "a": {"stageId": "main_01-07"},
                "b": {"stageId": "act56side_ex01"},
            }), encoding="utf-8")
            self.assertTrue(stage_supported(maa, "act56side_ex01"))
            self.assertFalse(stage_supported(maa, "act56side_ex09"))

    def test_missing_overview_is_treated_as_supported(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(stage_supported(Path(tmp), "whatever"))


if __name__ == "__main__":
    unittest.main()
