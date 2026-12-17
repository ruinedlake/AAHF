import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from copilot.analyze import analyze
from copilot.candidates import rank
from copilot.cli import main
from copilot.model import Group, Job, Oper
from copilot.operators import load_table
from copilot.prts import JobSummary, QueryResult
from copilot.roster import Owned, Roster, load_roster
from copilot.training import CONFIG, DEFAULTS, Standard, load_standards, save_standards

ROOT = Path(__file__).resolve().parents[1]


class TrainingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table = load_table(ROOT / "data/operators.json")

    def test_all_four_thresholds_and_no_implicit_mastery_or_module(self):
        for name, elite, level in [("芬", 1, 55), ("桃金娘", 2, 1), ("德克萨斯", 2, 40), ("能天使", 2, 60)]:
            with self.subTest(name=name):
                owned = Owned(name, elite, level, skill_level=7)
                box = Roster([owned])
                job = Job("demo", opers=[Oper(name, skill=1)])
                passed = analyze(job, box, self.table)
                self.assertEqual(passed.slots[0].best.standard, Standard(elite, level, 7))
                self.assertEqual(passed.slots[0].best.status, "ok")
                self.assertTrue(passed.playable)
                owned.skill_level = 6
                self.assertEqual(analyze(job, box, self.table).practice, [name])
                owned.skill_level = 7
                if level == 1:
                    owned.elite, owned.level = 1, 60
                else:
                    owned.level -= 1
                low = analyze(job, box, self.table)
                self.assertEqual(low.practice, [name])
                self.assertFalse(low.underleveled)
                self.assertTrue(low.playable)
                self.assertIsNone(job.opers[0].requirements)

    def test_author_requirements_win_and_skill_unlock_is_independent(self):
        box = Roster([Owned("能天使", 1, 60, skill_level=7)])
        for explicit in ({"elite": 1, "level": 60}, {"skill_level": 7}, {"level": 40}):
            job = Job("x", opers=[Oper("能天使", skill=2, requirements=explicit)])
            check = analyze(job, box, self.table).slots[0].best
            self.assertIsNone(check.standard)
            self.assertEqual(check.status, "ok")
        for req in (None, {"elite": 1}):
            job = Job("x", opers=[Oper("能天使", skill=3, requirements=req)])
            self.assertIn("技能 3", analyze(job, box, self.table).underleveled[0][1][0])
        job = Job("x", opers=[Oper("能天使", skill=1, requirements={"elite": 2})])
        self.assertTrue(analyze(job, box, self.table).underleveled)

    def test_promotion_resets_level_but_does_not_bypass_skill_or_module(self):
        box = Roster([Owned("桃金娘", 2, 1, skill_level=6, module_levels={"X": 0})])
        req = {"elite": 1, "level": 60}
        self.assertIs(box.meets("桃金娘", req)[0], True)
        for extra in ({"skill_level": 7}, {"module": 1}, {"elite": 2}):
            self.assertIs(box.meets("桃金娘", req | extra)[0], False)
        self.assertIs(box.meets("桃金娘", {"level": 60})[0], False)
        self.assertIsNone(Roster([Owned("桃金娘", level=1)]).meets("桃金娘", req)[0])

    def test_promotion_never_consumes_support_for_a_previous_phase_level(self):
        oper = {"name": "桃金娘", "skill": 1, "requirements": {"elite": 1, "level": 60}}
        job = JobSummary(1, opers=[oper])
        for elite, level, borrow in [(2, 1, False), (1, 60, False), (1, 59, True), (0, 40, True)]:
            with self.subTest(elite=elite, level=level):
                box = Roster([Owned("桃金娘", elite, level)])
                candidate = rank([job], box, self.table)[0]
                self.assertEqual(candidate.borrowable, borrow)
                self.assertEqual(candidate.analysis.playable, not borrow)
        group = JobSummary(2, opers=[{"name": "极境"}], groups=[{"name": "先锋", "opers": [oper]}])
        candidate = rank([group], Roster([Owned("桃金娘", 2, 1)]), self.table)[0]
        self.assertTrue(candidate.borrowable)
        self.assertEqual(candidate.problem_names(), "极境")

    def test_unknown_phase_does_not_prove_level_shortfall(self):
        box = Roster([Owned("桃金娘", level=1, skill_level=6)])
        for elite in (0, 1, 2):
            with self.subTest(elite=elite):
                req = {"elite": elite, "level": 40}
                job = JobSummary(1, opers=[{"name": "桃金娘", "requirements": req}])
                candidate = rank([job], box, self.table)[0]
                self.assertFalse(candidate.borrowable)
                self.assertEqual(candidate.unknown, 1)
                self.assertIs(box.meets("桃金娘", req | {"skill_level": 7})[0], False)
        self.assertIs(box.meets("桃金娘", {"elite": 0, "level": 1})[0], True)

    def test_promotion_still_checks_the_selected_skill_mastery(self):
        box = Roster([Owned("桃金娘", 2, 1, skill_level=7, skill_mastery_levels=(2, 3))])
        req = {"elite": 1, "level": 60, "skill_level": 10}
        self.assertIs(box.meets("桃金娘", req, skill=1)[0], False)
        self.assertIs(box.meets("桃金娘", req, skill=2)[0], True)

    def test_empty_requirements_and_unknown_skill_are_advisory(self):
        box = Roster([Owned("桃金娘", 2, 1)])
        for req in ({}, None, {"elite": -1, "level": None, "skill_level": -1},
                    {"level": 0, "skill_level": 0, "potentiality": 0}):
            result = analyze(Job("demo", opers=[Oper("桃金娘", requirements=req)]), box, self.table)
            self.assertEqual(result.verify, ["桃金娘"])
            self.assertFalse(result.practice or result.unknown or result.underleveled)
        explicit = analyze(Job("demo", opers=[Oper("桃金娘", requirements={"skill_level": 7})]), box, self.table)
        self.assertTrue(explicit.unknown)
        self.assertFalse(explicit.verify)

    def test_no_guess_for_unknown_or_low_star_operators_and_box_fallback(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "box.json"
            path.write_text(json.dumps([{"name": "新干员", "rarity": 4}, {"name": "未知"}, {"name": "黑角"}]))
            result = analyze(Job("x", opers=[Oper(n) for n in ("新干员", "未知", "黑角")]),
                             load_roster(path), self.table)
        self.assertEqual([slot.best.standard for slot in result.slots], [DEFAULTS[4], None, None])

    def test_group_uses_best_member_and_counts_only_once(self):
        group = Group("先锋", [Oper("桃金娘"), Oper("芬"), Oper("极境")])
        job = Job("x", groups=[group])
        box = Roster([Owned("桃金娘", 1, 60, skill_level=7), Owned("芬", 1, 55, skill_level=7)])
        result = analyze(job, box, self.table)
        self.assertEqual(result.slots[0].best.oper.name, "芬")
        self.assertFalse(result.practice or result.missing)
        box.get("芬").level = 1
        result = analyze(job, box, self.table)
        self.assertEqual(len(result.practice), 1)
        self.assertTrue(result.playable)

    def test_recommendations_reorder_but_do_not_consume_support(self):
        box = Roster([Owned("桃金娘", 1, 60, skill_level=7), Owned("芬", 1, 55, skill_level=7)])
        lower = JobSummary(1, rating_level=10, opers=[{"name": "桃金娘"}])
        ready = JobSummary(2, rating_level=8, opers=[{"name": "芬"}])
        borrow = JobSummary(3, opers=[{"name": "桃金娘"}, {"name": "极境"}])
        ranked = rank([lower, borrow, ready], box, self.table)
        self.assertEqual([r.summary.id for r in ranked], [2, 1, 3])
        self.assertEqual(ranked[1].verdict(), "建议演习")
        self.assertEqual(ranked[1].problems, 0)
        self.assertTrue(ranked[2].borrowable)
        self.assertEqual(ranked[2].problem_names(), "极境")
        self.assertNotIn("requirements", lower.opers[0])

    def test_bad_settings_do_not_overwrite_saved_values(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(load_standards(root), DEFAULTS)
            rules = DEFAULTS | {4: Standard(1, 60, 7)}
            save_standards(root, rules)
            for stars, invalid in [(3, Standard(2, 1, 7)), (4, Standard(2, 71, 7)), (6, Standard(2, 60, 8))]:
                with self.assertRaises(ValueError):
                    save_standards(root, rules | {stars: invalid})
            self.assertEqual(load_standards(root), rules)
            (root / CONFIG).write_text("{}", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "恢复默认"):
                load_standards(root)

    def test_cli_search_and_check_share_local_standards(self):
        content = {"stage_name": "main_01-07", "opers": [{"name": "桃金娘"}], "actions": [{"type": "SpeedUp"}]}
        remote = JobSummary.from_api({"id": 48, "content": content})
        with TemporaryDirectory() as tmp, patch("copilot.cli.ROOT", Path(tmp)), \
                patch("copilot.plan.query", return_value=QueryResult(items=[remote])):
            root = Path(tmp)
            box, job = root / "box.json", root / "job.json"
            box.write_text(json.dumps([{"name": "桃金娘", "elite": 1, "level": 60, "skill_level": 7}]))
            job.write_text(json.dumps(content))
            for custom, expected in ((False, ["桃金娘"]), (True, [])):
                if custom:
                    save_standards(root, DEFAULTS | {4: Standard(1, 60, 7)})
                for command, arg in [("search", "1-7"), ("check", str(job))]:
                    out = io.StringIO()
                    with redirect_stdout(out):
                        self.assertEqual(main([command, arg, "--box", str(box), "--json"]), 0)
                    data = json.loads(out.getvalue())
                    row = data if command == "check" else data["items"][0]
                    self.assertEqual(row["below_default"], expected)
                    self.assertFalse(row["underleveled"])
