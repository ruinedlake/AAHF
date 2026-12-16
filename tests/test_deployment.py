import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from copilot.cli import main
from copilot.model import Job
from copilot.validate import validate, validate_local


def deploy(location, name="先锋甲"):
    return {"type": "Deploy", "location": location, "name": name, "direction": "Right", "costs": 10}


class DeploymentTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.stages = self.write("stages.json", [
            {"stageId": "main_04-01", "code": "4-1"},
            {"stageId": "main_04-01#f#", "code": "4-1", "difficulty": "FOUR_STAR"},
        ])
        self.board = self.write("resource/Arknights-Tile-Pos/main_04-01-a.json", {
            "stageId": "main_04-01",
            "tiles": [[{"buildableType": kind} for kind in ("MELEE", "RANGED", "NONE", "ALL")]],
        })
        self.write("resource/battle_data.json", {"chars": {
            "a": {"name": "先锋甲", "position": "MELEE"},
            "b": {"name": "术师乙", "position": "RANGED"},
        }})

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def check(self, *actions, **kwargs):
        job = Job.from_dict({"stage_name": "4-1", "opers": [{"name": "先锋甲"}, {"name": "术师乙"}],
                             "actions": list(actions)})
        return validate_local(job, maa_dir=self.root, stages_path=self.stages, **kwargs)

    def test_bad_coordinate_types_are_rejected_without_map(self):
        for loc in ([-1, 0], [True, 0], [0, 1.5], ["0", 0], [0], None):
            with self.subTest(loc=loc):
                job = Job.from_dict({"stage_name": "4-1", "actions": [deploy(loc)]})
                self.assertIn("非负整数", validate(job)[0][0])

    def test_bounds_forbidden_tile_and_deployment_type(self):
        errors, _ = self.check(deploy([0, 1]), deploy([2, 0]), deploy([1, 0]), deploy([0, 0], "术师乙"))
        self.assertEqual(len(errors), 4)
        self.assertIn("超出地图", errors[0])
        self.assertIn("禁止部署", errors[1])
        self.assertTrue(all("部署类型不符" in err for err in errors[2:]))
        self.assertEqual(self.check(deploy([0, 0]), deploy([1, 0], "术师乙"), deploy([3, 0])), ([], []))

    def test_skill_by_location_uses_only_map_bounds(self):
        skill = {"type": "Skill", "location": [2, 0]}
        self.assertEqual(self.check(skill), ([], []))
        self.assertIn("超出地图", self.check({**skill, "location": [4, 0]})[0][0])

    def test_explicit_map_has_priority_and_matches_stage(self):
        data = {"stageId": "main_04-01", "mapData": {"tiles": [{"buildableType": 0}], "map": [[0]]}}
        explicit = self.write("map.json", data)
        self.assertIn("禁止部署", self.check(deploy([0, 0]), stage_file=explicit)[0][0])
        with self.assertRaisesRegex(ValueError, "不一致"):
            self.check(deploy([0, 0]), stage_file=explicit, difficulty="four_star")
        with self.assertRaisesRegex(ValueError, "有效地图"):
            self.check(deploy([0, 0]), stage_file=self.write("bad.json", {"tiles": []}))

    def test_missing_raid_map_does_not_use_normal_map(self):
        errors, warnings = self.check(deploy([2, 0]), difficulty="four_star")
        self.assertEqual(errors, [])
        self.assertIn("未核对", warnings[0])

    def test_cli_checks_map_before_connecting_and_marks_job_unplayable(self):
        job = self.write("job.json", {"stage_name": "4-1", "actions": [deploy([1, 0])],
                                      "opers": [{"name": "先锋甲"}]})
        box = self.write("box.json", ["先锋甲"])
        output = io.StringIO()
        with redirect_stdout(output):
            code = main(["check", str(job), "--box", str(box), "--maa-dir", str(self.root),
                         "--stage-data", str(self.board), "--json"])
        self.assertEqual(code, 1)
        report = json.loads(output.getvalue())
        self.assertFalse(report["playable"])
        self.assertIn("部署类型不符", report["errors"][0])
        error = io.StringIO()
        with redirect_stderr(error):
            code = main(["run", str(job), "--dry-run", "--maa-dir", str(self.root)])
        self.assertEqual(code, 2)
        self.assertIn("部署类型不符", error.getvalue())
