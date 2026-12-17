import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from copilot.generate import GeneratedJob
from copilot.model import Job
from copilot.practice import run_generated_practice
from copilot.stages import Stage


class GeneratedPracticeTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.runtime = Path(folder.name) / ".runtime"
        self.maa_dir = Path(folder.name) / "MAA"
        self.result = GeneratedJob(
            Job.from_dict({
                "stage_name": "main_01-07",
                "opers": [{"name": "芬", "skill": 1}],
                "actions": [{"type": "Deploy", "name": "芬", "location": [1, 2], "direction": "Left"}],
            }),
            Stage("main_01-07", "1-7", "暴君", "NORMAL"),
            [],
            (),
        )
        self.stop = Event()

    def read(self, path):
        return json.loads(Path(path).read_text(encoding="utf-8"))

    def test_saves_exact_draft_and_preserves_unknown_star_rating(self):
        runner_report = {
            "maa_status": "completed",
            "outcome": "unknown",
            "stars": None,
            "actions": [{"action": "Deploy", "target": "芬", "elapsed_time": 1.3}],
        }
        with patch("copilot.practice.run_copilot", return_value=runner_report) as runner:
            report = run_generated_practice(self.result, self.runtime, self.maa_dir, self.stop)

        job = Path(report["job"])
        report_path = Path(report["report_path"])
        self.assertEqual(job.parent, self.runtime / "generated")
        self.assertEqual(report_path.parent, self.runtime / "maa-runs")
        self.assertEqual(self.read(job), self.result.job.to_dict())
        self.assertEqual(self.read(report_path), report)
        self.assertEqual(report["mode"], "practice")
        self.assertIsNone(report["stars"])
        runner.assert_called_once_with(
            job, self.maa_dir, self.runtime / "maa", 900,
            navigate=False, formation=True, support_unit_usage=0, stop_event=self.stop,
            root=None,
        )

    def test_three_star_ai_draft_never_rates_a_reference(self):
        success = {"maa_status": "completed", "stars": 3, "star_source": "StageDrops", "outcome": "cleared"}
        with patch("copilot.practice.run_copilot", return_value=success), patch("copilot.prts.like") as like:
            report = run_generated_practice(self.result, self.runtime, self.maa_dir, self.stop)
        self.assertEqual(report["stars"], 3)
        self.assertNotIn("community_feedback", report)
        like.assert_not_called()

    def test_persists_connection_error(self):
        with patch("copilot.practice.run_copilot", side_effect=RuntimeError("MAA 未能连接")):
            report = run_generated_practice(self.result, self.runtime, self.maa_dir, self.stop)

        self.assertEqual(report["error"], "MAA 未能连接")
        self.assertEqual(self.read(report["report_path"]), report)

    def test_queued_stop_skips_maa(self):
        self.stop.set()
        with patch("copilot.practice.run_copilot") as runner:
            report = run_generated_practice(self.result, self.runtime, self.maa_dir, self.stop)

        runner.assert_not_called()
        self.assertEqual(report["maa_status"], "stopped")
        self.assertEqual(self.read(report["report_path"]), report)
