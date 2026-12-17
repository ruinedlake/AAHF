import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from copilot import prts
from copilot.feedback import community_feedback
from copilot.stages import Stage


class RatingTest(unittest.TestCase):
    def test_only_like_and_current_id_are_sent(self):
        with patch("copilot.prts.HTTPSConnection") as connection:
            client = connection.return_value
            reply = client.getresponse.return_value
            reply.status = 200
            reply.read.return_value = b'{"status_code":200,"data":{}}'
            prts.like(91)
        connection.assert_called_once_with("prts.maa.plus", timeout=5)
        client.request.assert_called_once()
        self.assertEqual(client.request.call_args.args, ("POST", "/copilot/rating"))
        self.assertEqual(json.loads(client.request.call_args.kwargs["body"]), {"id": 91, "rating": "Like"})
        headers = client.request.call_args.kwargs["headers"]
        self.assertEqual(set(headers), {"Content-Type", "Accept", "User-Agent"})
        client.close.assert_called_once()

    def test_invalid_or_unsuccessful_responses_are_not_success(self):
        for code, body in [(403, b"{}"), (429, b""), (200, b"<html>"), (200, b'{"status_code":400}'), (200, b"null")]:
            with self.subTest(code=code, body=body), patch("copilot.prts.HTTPSConnection") as connection:
                reply = connection.return_value.getresponse.return_value
                reply.status, reply.read.return_value = code, body
                with self.assertRaises(prts.PrtsError):
                    prts.like(91)
                connection.return_value.request.assert_called_once()
        with patch("copilot.prts.HTTPSConnection") as connection:
            for bad in (-1, 0, None, True, "91"):
                with self.assertRaises(ValueError):
                    prts.like(bad)
            connection.assert_not_called()


class CommunityFeedbackTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.runtime = Path(temp.name)
        self.stage = Stage("main_01-07", "1-7", "测试", "NORMAL")
        self.job = prts.JobSummary.from_api({"id": 79, "content": {
            "stage_name": "main_01-07", "actions": [{"type": "SpeedUp"}],
        }})
        self.path = self.runtime / "job.json"
        self.path.write_text(json.dumps(self.job.content), encoding="utf8")
        self.success = {"maa_status": "completed", "stars": 3, "outcome": "cleared", "star_source": "StageDrops",
                        "stage_results": [{"stage_id": "main_01-07", "stage_code": "1-7", "stars": 3}]}
        like = patch("copilot.prts.like")
        self.like = like.start()
        self.addCleanup(like.stop)

    def submit(self, *, enabled=True, **changes):
        return community_feedback(self.success | changes, self.job, self.stage, self.path,
                                  self.runtime, enabled=enabled)["status"]

    def test_completed_task_alone_or_conflicting_evidence_never_votes(self):
        cases = [{"maa_status": s} for s in ("failed", "timeout", "stopped", "not_started")]
        cases.extend([{"error": "中断"}, {"stars": None, "outcome": "unknown"}, {"stars": 2},
                      {"stars": 1, "outcome": "defeated"}, {"outcome": "not_three"},
                      {"star_source": None}, {"stage_id": "main_01-06"}, {"stage_code": "1-6"},
                      {"stage_results": [{"stage_code": "1-6", "stars": 3}]},
                      {"stage_results": [{"stars": 2}]}, {"star_source": "log", "star_evidence": None}])
        for case in cases:
            with self.subTest(case=case):
                self.assertEqual(self.submit(**case), "skipped")
        self.assertEqual(self.submit(enabled=False), "disabled")
        self.like.assert_not_called()
        self.assertFalse((self.runtime / "prts-likes").exists())
        self.assertEqual(self.submit(), "liked")
        self.like.assert_called_once_with(79)

    def test_unchanged_community_job_required(self):
        self.job.id = 0
        self.assertEqual(self.submit(), "skipped")
        self.job.id = 79
        self.path.write_text("{}", encoding="utf8")
        self.assertEqual(self.submit(), "skipped")
        self.like.assert_not_called()

    def test_verified_log_and_subsequent_runs_send_only_one_like(self):
        log = {"template": "StageDrops-Stars-3", "score": 0.98}
        self.assertEqual(self.submit(star_source="log", star_evidence=log, stage_results=[]), "liked")
        self.assertEqual(self.submit(), "already_liked")
        self.like.assert_called_once_with(79)

    def test_concurrent_clears_vote_only_once(self):
        with ThreadPoolExecutor(max_workers=3) as workers:
            results = list(workers.map(lambda _: self.submit(), range(3)))
        self.assertEqual(results.count("liked"), 1)
        self.like.assert_called_once_with(79)

    def test_uncertain_response_does_not_trigger_another_vote(self):
        self.like.side_effect = prts.PrtsError("超时")
        self.assertEqual(self.submit(), "unconfirmed")
        self.assertEqual(self.submit(), "unconfirmed")
        self.like.assert_called_once_with(79)
