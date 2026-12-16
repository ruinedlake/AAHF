import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from copilot.adapt import replace_operator
from copilot.analyze import analyze
from copilot.model import Job, load_job
from copilot.operators import load_table
from copilot.roster import Roster, load_roster
from copilot.validate import validate

ROOT = Path(__file__).resolve().parent.parent
TABLE = ROOT / "data" / "operators.json"
JOB = ROOT / "samples" / "job_demo_1-7.json"
BOX = ROOT / "samples" / "box_demo.json"


@unittest.skipUnless(TABLE.exists(), "缺少 data/operators.json，先跑 scripts/trim_operators.py")
class AnalysisTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table = load_table(TABLE)
        cls.job = load_job(JOB)
        cls.roster = load_roster(BOX)

    def test_sample_job_is_valid(self):
        errors, _ = validate(self.job)
        self.assertEqual(errors, [])

    def test_missing_operator_detected(self):
        result = analyze(self.job, self.roster, self.table)
        self.assertFalse(result.playable)
        names = [m.name for m in result.missing]
        self.assertIn("能天使", names)

    def test_own_zero_and_false_are_not_owned(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "box.json"
            path.write_text(json.dumps({"own_opers": [
                {"name": "能天使", "own": 0},
                {"name": "德克萨斯", "own": False},
                {"name": "桃金娘", "own": True},
            ]}, ensure_ascii=False), encoding="utf-8")
            roster = load_roster(path)
        self.assertIn("桃金娘", roster)
        self.assertNotIn("能天使", roster)
        self.assertNotIn("德克萨斯", roster)

    def test_group_requirements_are_checked(self):
        from copilot.model import Group, Job, Oper
        from copilot.roster import Owned

        roster = Roster([Owned("德克萨斯", elite=2, level=60, skill_level=3)])
        job = Job("x", groups=[Group("先锋组", [
            Oper("德克萨斯", skill=2, requirements={"skill_level": 7}),
        ])])
        result = analyze(job, roster, self.table)
        self.assertFalse(result.available)
        self.assertTrue(result.underleveled)

    def test_group_uses_candidate_that_meets_requirements(self):
        from copilot.model import Group, Job, Oper
        from copilot.roster import Owned

        roster = Roster([
            Owned("德克萨斯", elite=2, level=60, skill_level=3),
            Owned("桃金娘", elite=2, level=60, skill_level=7),
        ])
        job = Job("x", groups=[Group("先锋组", [
            Oper("德克萨斯", skill=2, requirements={"skill_level": 7}),
            Oper("桃金娘", skill=1, requirements={"skill_level": 7}),
        ])])
        result = analyze(job, roster, self.table)
        self.assertFalse(result.underleveled)
        self.assertTrue(any("桃金娘" in item for item in result.available))

    def test_substitutes_are_same_branch(self):
        result = analyze(self.job, self.roster, self.table)
        entry = next(m for m in result.missing if m.name == "能天使")
        self.assertTrue(entry.alternatives)
        for cand in entry.alternatives:
            self.assertEqual(cand.operator.sub_profession, "fastshot")
            self.assertIn(cand.operator.name, self.roster)

    def test_owned_operators_are_available(self):
        result = analyze(self.job, self.roster, self.table)
        self.assertIn("桃金娘", result.available)
        self.assertNotIn("能天使", result.available)

    def test_replace_operator_preserves_unrelated_raw_fields(self):
        original = json.loads(JOB.read_text(encoding="utf-8"))
        original["opers"][2]["requirements"] = {"skill_level": 10}
        original["actions"].append({"type": "撤退", "name": "能天使", "kills": 18})
        original["groups"] = [{"name": "备用", "opers": [{"name": "白金"}], "note": "保留"}]
        draft = replace_operator(original, "能天使", "蓝毒", 2, self.table)

        self.assertEqual(original["opers"][2]["name"], "能天使")
        self.assertEqual(draft["opers"][2]["name"], "蓝毒")
        self.assertEqual(draft["opers"][2]["skill"], 2)
        self.assertNotIn("requirements", draft["opers"][2])
        self.assertEqual(draft["actions"][2], original["actions"][2] | {"name": "蓝毒"})
        self.assertEqual(draft["actions"][-1], original["actions"][-1] | {"name": "蓝毒"})
        self.assertEqual(draft["groups"], original["groups"])


class RosterTest(unittest.TestCase):
    def _load(self, **fields):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "box.json"
            path.write_text(json.dumps({"own_opers": [{"name": "甲", "own": True, **fields}]}), encoding="utf-8")
            return load_roster(path)

    def test_module_branch_and_level_are_checked_separately(self):
        roster = self._load(equips=[{"type": "X", "level": 3}, {"type": "Y", "level": 1},
                                    {"type": "D", "level": 0}])
        self.assertIs(roster.meets("甲", {"module": 1, "module_level": 3})[0], True)
        self.assertIs(roster.meets("甲", {"module": 2})[0], True)
        status, notes = roster.meets("甲", {"module": 2, "module_level": 2})
        self.assertIs(status, False)
        self.assertIn("Y 模组", notes[0])
        self.assertIn("未开启", roster.meets("甲", {"module": 4})[1][0])
        self.assertIsNone(roster.meets("甲", {"module": 5})[0])
        self.assertIsNone(roster.meets("甲", {"module": 1, "module_level": "无效"})[0])

    def test_module_numbers_do_not_follow_box_order(self):
        roster = self._load(equips=[{"type": "D", "level": 2}, {"type": "A", "level": 1},
                                    {"type": "B", "level": 3}])
        for number, level in ((3, 1), (4, 2), (5, 3)):
            with self.subTest(number=number):
                self.assertTrue(roster.meets("甲", {"module": number, "module_level": level})[0])
                if level < 3:
                    self.assertIs(roster.meets("甲", {"module": number, "module_level": level + 1})[0], False)

    def test_missing_or_ambiguous_module_data_remains_unknown(self):
        for fields in ({}, {"module": 3}, {"equips": []},
                       {"equips": [{"id": "uniequip_002_demo", "level": 3}]},
                       {"equips": [{"type": "X", "level": True}]}):
            with self.subTest(fields=fields):
                roster = self._load(**fields)
                self.assertIsNone(roster.meets("甲", {"module": 1})[0])
                self.assertIs(roster.meets("甲", {"module": 0})[0], True)
                self.assertIs(roster.meets("甲", {"module": -1, "level": -1, "skill_level": -1})[0], True)
        self.assertTrue(self._load(module=1, module_level=3).meets("甲", {"module": 1})[0])

    def test_meets_returns_none_when_information_missing(self):
        roster = Roster([])
        status, notes = roster.meets("某人", {"elite": 2})
        self.assertFalse(status)

    def test_level_check(self):
        roster = load_roster(BOX) if BOX.exists() else Roster([])
        status, notes = roster.meets("桃金娘", {"elite": 2, "level": 90})
        self.assertFalse(status)
        self.assertTrue(any("level" in n for n in notes))

    def test_no_requirement_passes(self):
        roster = load_roster(BOX) if BOX.exists() else Roster([])
        status, _ = roster.meets("桃金娘", None)
        self.assertTrue(status)


class ModelTest(unittest.TestCase):
    def test_roundtrip_keeps_unknown_fields(self):
        raw = {
            "stage_name": "X",
            "opers": [{"name": "A", "skill": 2, "skill_usage": 1, "foo": 1}],
            "actions": [{"type": "Deploy", "name": "A", "location": [1, 2],
                         "direction": "右", "costs": 10, "bar": "keep"}],
        }
        job = Job.from_dict(raw)
        out = job.to_dict()
        self.assertEqual(out["actions"][0]["direction"], "Right")
        self.assertEqual(out["actions"][0]["bar"], "keep")
        self.assertEqual(out["opers"][0]["foo"], 1)


if __name__ == "__main__":
    unittest.main()
