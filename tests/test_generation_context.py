import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import call, patch

from copilot.generation_context import build_context
from copilot.prts import JobSummary, PrtsError, QueryResult


class GenerationContextTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.stages = self.write_json("stages.json", [
            {"stageId": "test_01", "code": "TEST-1", "levelId": "Obt/Main/level_test_01"},
            {
                "stageId": "test_01#f#", "code": "TEST-1", "difficulty": "FOUR_STAR",
                "levelId": "Obt/Main/level_test_01",
            },
        ])
        self.table = self.write_json("operators.json", [
            {"id": "char_test", "name": "先锋甲", "profession": "PIONEER", "cost": 10, "block": 2},
        ])
        self.box = self.write_json("box.json", {
            "done": True, "uid": "account-marker", "token": "token-marker",
            "own_opers": [{
                "name": "先锋甲", "own": True, "elite": 2, "level": 55,
                "mainSkillLevel": 7, "skills": [{"level": 3}], "equips": [{"type": "X", "level": 2}],
                "private": "row-marker",
            }, {"name": "未持有乙", "own": False}],
        })
        self.write_json("resource/battle_data.json", {"chars": {"char_test": {"position": "MELEE"}}})

    def write_json(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    def build(self, **kwargs):
        return build_context(
            "TEST-1", self.box, table_path=self.table, stages_path=self.stages,
            maa_dir=self.root, **kwargs,
        )

    def reference(self, stage="test_01", difficulty=1):
        return {
            "stage_name": stage, "difficulty": difficulty, "doc": {"title": "ignored-reference-text"},
            "opers": [{"name": "先锋甲", "skill": 1}],
            "actions": [{"type": "Deploy", "location": [0, 0], "name": "先锋甲", "direction": "Right"}],
        }

    def test_explicit_context_uses_selected_data_and_only_gameplay_fields(self):
        self.write_json("resource/Arknights-Tile-Pos/test_01-old.json", {
            "stageId": "test_01", "tiles": [[{"buildableType": 2, "tileKey": "tile_floor"}]],
        })
        stage_file = self.write_json("level.json", {
            "stageId": "test_01",
            "tiles": [[{"buildableType": "MELEE", "tileKey": "tile_road"}]],
            "options": {"initialCost": 10},
            "enemy_refs": [{"id": "enemy_test", "name": "敌人甲"}],
            "waves": [{"fragments": [{"actions": [
                {"actionType": "SPAWN", "key": "enemy_test", "preDelay": 3, "interval": 1},
            ]}]}],
        })
        reference = self.write_json("reference.json", self.reference())
        context = self.build(stage_file=stage_file, reference_paths=(reference,))
        stage = context.payload["stage"]
        self.assertEqual(context.tiles[0][0]["buildableType"], 1)
        self.assertEqual(stage["options"], {"initialCost": 10})
        self.assertEqual(stage["enemy_refs"][0]["name"], "敌人甲")
        self.assertEqual(stage["waves"][0]["fragments"][0]["actions"][0]["preDelay"], 3)
        self.assertEqual(context.positions, {"先锋甲": "MELEE"})
        operator = dict(zip(context.payload["operator_fields"], context.payload["operators"][0]))
        self.assertEqual(operator["mastery_by_skill"], (3,))
        self.assertEqual(operator["modules"], [["X", 2]])
        payload = json.dumps(context.payload, ensure_ascii=False)
        for text in ("account-marker", "token-marker", "row-marker", "未持有乙", "ignored-reference-text"):
            self.assertNotIn(text, payload)
        self.assertEqual(context.warnings, [])

    def test_auto_reference_and_local_map_when_public_data_is_unavailable(self):
        self.write_json("resource/Arknights-Tile-Pos/test_01-map.json", {
            "stageId": "test_01", "tiles": [[{"buildableType": 1}]],
        })
        job = JobSummary.from_api({"id": 8, "content": self.reference()})
        with (
            patch("copilot.generation_context._download", side_effect=TimeoutError),
            patch("copilot.generation_context.prts.query", return_value=QueryResult(items=[job], total=1)),
            patch("copilot.generation_context.prts.get", return_value=job),
        ):
            context = self.build()
        self.assertEqual(context.reference_ids, (8,))
        self.assertEqual(context.reference_jobs, {8: job.content})
        self.assertEqual(context.payload["references"][0]["actions"], job.content["actions"])
        self.assertNotIn("ignored-reference-text", json.dumps(context.payload))
        self.assertIn("map", context.payload["stage"])
        self.assertTrue(any("敌人波次" in warning for warning in context.warnings))

    def test_raid_queries_base_id_and_filters_before_ranking(self):
        stage_file = self.write_json("level.json", {})
        normal = [JobSummary.from_api({"id": i, "content": self.reference(), "rating_level": 10})
                  for i in range(1, 8)]
        for flag in (2, 3):
            job = JobSummary.from_api({"id": 8, "content": self.reference(difficulty=flag)})
            with (
                self.subTest(flag=flag),
                patch("copilot.prts.query", return_value=QueryResult(items=[*normal, job])) as query,
                patch("copilot.prts.get", return_value=job) as get,
            ):
                context = self.build(difficulty="four_star", stage_file=stage_file)
                query.assert_called_once_with("test_01", page=1, timeout=8)
                get.assert_called_once_with(8, timeout=5)
                self.assertEqual(context.reference_ids, (8,))

    def test_auto_reference_prefers_rated_job(self):
        stage_file = self.write_json("level.json", {})
        unproven = JobSummary.from_api({
            "id": 4, "content": self.reference(), "rating_level": 10,
            "not_enough_rating": True, "like": 0,
        })
        proven = JobSummary.from_api({
            "id": 5, "content": self.reference(), "rating_level": 9,
            "not_enough_rating": False, "like": 50, "rating_ratio": 1.0,
        })
        with (
            patch("copilot.generation_context.prts.query",
                  return_value=QueryResult(items=[unproven, proven], total=2)),
            patch("copilot.generation_context.prts.get", side_effect=[proven, unproven]) as get,
        ):
            context = self.build(stage_file=stage_file)
        self.assertEqual(get.call_args_list[0], call(5, timeout=5))
        self.assertEqual(context.reference_ids[0], 5)

    def test_automatic_search_tries_next_page_after_no_usable_details(self):
        stage_file = self.write_json("level.json", {})
        jobs = [JobSummary.from_api({"id": i, "content": self.reference()}) for i in (1, 2, 3)]
        missing = JobSummary.from_api({"id": 1, "content": {**self.reference(), "actions": []}})
        wrong = JobSummary.from_api({"id": 2, "content": self.reference(stage="elsewhere")})
        with (
            patch("copilot.generation_context.prts.query", side_effect=[
                QueryResult(items=jobs[:2], page=1, total=3, has_next=True),
                QueryResult(items=[jobs[0], jobs[2]], page=2, total=3),
            ]) as query,
            patch("copilot.generation_context.prts.get", side_effect=[missing, wrong, jobs[2]]) as get,
        ):
            context = self.build(stage_file=stage_file)
        self.assertEqual(query.call_args_list, [call("test_01", page=i, timeout=8) for i in (1, 2)])
        self.assertEqual(get.call_args_list, [call(i, timeout=5) for i in (1, 2, 3)])
        self.assertEqual(context.reference_ids, (3,))
        self.assertEqual(context.reference_jobs, {3: jobs[2].content})

    def test_automatic_search_can_continue_without_references(self):
        stage_file = self.write_json("level.json", {})
        with patch("copilot.generation_context.prts.query", side_effect=PrtsError("unavailable")):
            context = self.build(stage_file=stage_file)
        self.assertEqual(context.reference_ids, ())
        self.assertEqual(context.reference_jobs, {})
        self.assertEqual(context.payload["references"], [])
        self.assertTrue(any("无法自动查询作业站" in warning for warning in context.warnings))

    def test_wrong_difficulty_or_incomplete_explicit_reference_is_rejected(self):
        stage_file = self.write_json("level.json", {})
        normal = self.write_json("normal.json", self.reference())
        with self.assertRaisesRegex(ValueError, "难度不一致"):
            self.build(difficulty="four_star", stage_file=stage_file, reference_paths=(normal,))
        incomplete = self.write_json("incomplete.json", {**self.reference(), "actions": []})
        with self.assertRaisesRegex(ValueError, "缺少完整动作"):
            self.build(stage_file=stage_file, reference_paths=(incomplete,))
