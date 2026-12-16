import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from copilot.cli import main
from copilot.prts import JobSummary, QueryResult


BOX = Path(__file__).resolve().parents[1] / "samples" / "box_demo.json"


class SearchRunCliTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.job = self.root / "job.json"
        self.maa = self.root / "maa"
        self.content = {
            "stage_name": "main_04-01", "difficulty": 3,
            "opers": [{"name": "桃金娘"}], "actions": [{"type": "SpeedUp"}],
        }

    def invoke(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with patch("copilot.cli.ROOT", self.root), patch("copilot.cli.RUNTIME", self.root / "runtime"), \
                redirect_stdout(out), redirect_stderr(err):
            code = main([str(arg) for arg in args])
        return code, out.getvalue(), err.getvalue()

    def test_empty_results_text_json_and_save(self):
        normal = JobSummary(id=1, difficulty=1)
        hidden = JobSummary(id=2, difficulty=2, not_enough_rating=True)
        args = ("search", "4-1", "--difficulty", "four_star", "--box", BOX)
        with patch("copilot.plan.query", return_value=QueryResult(items=[normal, hidden])), \
                patch("copilot.prts.get") as get:
            code, out, err = self.invoke(*args)
            self.assertEqual(code, 0, err)
            self.assertIn("没有匹配", out)
            code, out, err = self.invoke(*args, "--json")
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["items"], [])
            self.assertEqual(json.loads(out)["hidden_unproven"], 1)
            code, out, err = self.invoke(*args, "--json", "--save", self.job)
            self.assertNotEqual(code, 0)
            self.assertEqual(json.loads(out)["items"], [])
            self.assertFalse(self.job.exists())
            get.assert_not_called()

    def test_search_save_keeps_stdout_machine_readable(self):
        job = JobSummary.from_api({"id": 41, "content": self.content})
        with patch("copilot.plan.query", return_value=QueryResult(items=[job])) as query, \
                patch("copilot.prts.get", return_value=job):
            code, out, err = self.invoke("search", "4-1", "--box", BOX, "--difficulty", "four_star",
                                         "--json", "--save", self.job)
        self.assertEqual(code, 0, err)
        self.assertEqual(query.call_args.args[0], "main_04-01")
        self.assertEqual(json.loads(out)["items"][0]["id"], 41)
        self.assertEqual(json.loads(self.job.read_text(encoding="utf-8")), self.content)

    def test_auto_preserves_resolved_difficulty_and_can_repeat(self):
        job = JobSummary.from_api({"id": 41, "content": self.content})
        with patch("copilot.plan.query", return_value=QueryResult(items=[job])), \
                patch("copilot.prts.get", return_value=job), patch("copilot.cli._run_job", return_value=0) as run:
            for _ in range(2):
                code, _, err = self.invoke("auto", "main_04-01#f#", "--box", BOX)
                self.assertEqual(code, 0, err)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args.args[0].difficulty, "FOUR_STAR")
        self.assertNotEqual(run.call_args_list[0].args[0].job, run.call_args_list[1].args[0].job)

    def test_auto_does_not_silently_run_an_unconfirmed_module(self):
        job = JobSummary.from_api({"id": 41, "content": {
            **self.content, "opers": [{"name": "桃金娘", "requirements": {"module": 2}}],
        }})
        with patch("copilot.plan.query", return_value=QueryResult(items=[job])), \
                patch("copilot.prts.get", return_value=job), patch("copilot.cli._run_job", return_value=0) as run:
            args = ("auto", "4-1", "--box", BOX)
            code, _, err = self.invoke(*args)
            self.assertEqual(code, 2)
            self.assertIn("待核对", err)
            code, _, err = self.invoke(*args, "--dry-run")
            self.assertEqual(code, 0, err)
            run.assert_not_called()
            code, _, err = self.invoke(*args, "--job-id", "41")
            self.assertEqual(code, 0, err)
            run.assert_called_once()

    def test_preflight_rejects_invalid_job_installation_and_connection(self):
        args = ("run", self.job, "--dry-run", "--maa-dir", self.maa)
        with patch("copilot.maa._sdk") as sdk, patch("copilot.maa_run.run_copilot") as run:
            self.assertEqual(self.invoke(*args)[0], 2)
            for data in ([], {}, {"stage_name": "main_04-01", "actions": []}):
                self.job.write_text(json.dumps(data), encoding="utf-8")
                code, _, err = self.invoke(*args)
                self.assertEqual(code, 2)
                self.assertIn("预检失败", err)
            self.job.write_text(json.dumps(self.content), encoding="utf-8")
            self.assertIn("MAA Core", self.invoke(*args)[2])
            (self.maa / "Python" / "asst").mkdir(parents=True)
            (self.maa / "MaaCore.dll").touch()
            (self.maa / "Python" / "asst" / "asst.py").touch()
            self.assertIn("ADB", self.invoke(*args)[2])
            adb = self.root / "adb.exe"
            self.assertIn("找不到 ADB", self.invoke(*args, "--adb", adb, "--address", "demo")[2])
            adb.touch()
            code, out, err = self.invoke(*args, "--adb", adb, "--address", "demo", "--json")
            self.assertEqual(code, 0, err)
            self.assertTrue(json.loads(out)["dry_run"])
            self.job.write_text(json.dumps({**self.content, "difficulty": 2}), encoding="utf-8")
            code, out, err = self.invoke(*args, "--adb", adb, "--address", "demo", "--json")
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["stage_id"], "main_04-01#f#")
            self.assertFalse((self.root / "runtime").exists())
            sdk.assert_not_called()
            run.assert_not_called()
