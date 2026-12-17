import json
import tempfile
import unittest
from enum import IntEnum
from pathlib import Path
from queue import Queue
from time import monotonic
from unittest.mock import Mock, patch

from copilot.maa_run import (
    _apply_star_evidence,
    _missing_names,
    build_params,
    collect,
    normalize_stage,
    read_failure,
    read_star_evidence,
    run_copilot,
    stars_from_evidence,
)

ROOT = Path(__file__).resolve().parent.parent
STAGES = ROOT / "data" / "stages.json"

LOG_SAMPLE = (
    "[2026-12-03 17:19:20.348][TRC][Px1][Tx1] match_templ | StageDrops-Stars-3.png "
    "[opencv] score: 0.993839 rect: [ 71, 292, 205, 58 ] roi: [ 50, 270, 250, 100 ]\n"
)


class Message(IntEnum):
    InternalError = 0
    InitFailed = 1
    AllTasksCompleted = 3
    TaskChainError = 10000
    TaskChainCompleted = 10002
    TaskChainStopped = 10004
    SubTaskExtraInfo = 20003


def event(kind, payload):
    return kind, json.dumps(payload).encode("utf-8")


class ParamsTest(unittest.TestCase):
    def test_single_file_mode(self):
        params = build_params(Path("job.json"), formation=True, navigate=False)
        self.assertEqual(params["filename"], "job.json")
        self.assertTrue(params["formation"])
        self.assertNotIn("copilot_list", params)

    def test_navigate_mode_uses_list(self):
        params = build_params(Path("job.json"), formation=False, navigate=True, nav_name="1-7", is_raid=True)
        self.assertEqual(len(params["copilot_list"]), 1)
        entry = params["copilot_list"][0]
        self.assertEqual(entry["nav_name_override"], "1-7")
        self.assertTrue(entry["is_raid"])
        self.assertFalse(params["formation"])

    def test_support_unit_usage(self):
        params = build_params(Path("job.json"), formation=True, navigate=False, support_unit_usage=1)
        self.assertEqual(params["support_unit_usage"], 1)
        plain = build_params(Path("job.json"), formation=True, navigate=False)
        self.assertNotIn("support_unit_usage", plain)

    def test_relaxed_and_manual_formation_in_both_modes(self):
        for navigate in (False, True):
            opts = {"navigate": navigate, "support_unit_usage": 1, "ignore_requirements": True}
            relaxed = build_params(Path("original.json"), formation=True, **opts)
            self.assertTrue(relaxed["ignore_requirements"])
            self.assertEqual(relaxed["support_unit_usage"], 1)
            manual = build_params(Path("original.json"), formation=False, **opts)
            self.assertFalse(manual["formation"] or manual["ignore_requirements"])
            self.assertNotIn("support_unit_usage", manual)


@unittest.skipUnless(STAGES.exists(), "缺少关卡索引")
class MissingNamesTest(unittest.TestCase):
    def test_extracts_operator_names(self):
        text = (
            '"why":"OperatorMissing","details":{"opers":['
            '{"name":"逻各斯","reason":"Missing"},'
            '{"name":"圣聆初雪","reason":"Unavailable"}]}'
        )
        self.assertEqual(_missing_names(text), ["逻各斯", "圣聆初雪"])


class NormalizeTest(unittest.TestCase):
    def test_raid_only_job_selects_raid_in_navigation_and_report(self):
        asst = Mock()
        asst.CallBackType = lambda callback: callback
        instance = Mock()
        result = {"maa_status": "completed", "stars": None, "actions": [], "outcome": "unknown"}
        with (
            tempfile.TemporaryDirectory() as folder,
            patch("copilot.maa._sdk", return_value=(asst, None, Message, None)),
            patch("copilot.maa._connect", return_value=instance),
            patch("copilot.maa_run.collect", return_value=result),
        ):
            tmp = Path(folder)
            job = tmp / "demo.json"
            job.write_text(json.dumps({"stage_name": "main_04-01", "difficulty": 2,
                                       "actions": [{"type": "SpeedUp"}]}), encoding="utf-8")
            report = run_copilot(job, tmp, tmp / "user", 2, navigate=True)
            entry = instance.append_task.call_args.args[1]["copilot_list"][0]
            self.assertIs(entry["is_raid"], True)
            self.assertEqual(entry["nav_name_override"], "4-1")
            self.assertEqual(report["stage_id"], "main_04-01#f#")

    def test_display_code(self):
        stage_id, nav, raid = normalize_stage("1-7")
        self.assertEqual(stage_id, "main_01-07")
        self.assertEqual(nav, "1-7")
        self.assertFalse(raid)

    def test_internal_id(self):
        stage_id, nav, _ = normalize_stage("main_01-07")
        self.assertEqual(stage_id, "main_01-07")
        self.assertEqual(nav, "1-7")

    def test_unknown_passthrough(self):
        stage_id, nav, raid = normalize_stage("某活动关")
        self.assertEqual(stage_id, "某活动关")
        self.assertIsNone(nav)
        self.assertFalse(raid)


class CollectTest(unittest.TestCase):
    def test_formation_warnings_are_reported_without_forcing_failure(self):
        queue = Queue()
        for key in ("level", "level", "skill_level", "elite", "module"):
            queue.put(event(Message.SubTaskExtraInfo, {"what": "BattleFormationOperUnavailable",
                            "details": {"oper_name": "桃金娘", "requirement_type": key}}))
        queue.put(event(Message.TaskChainCompleted, {"taskchain": "Copilot"}))
        result = collect(queue, Message, timeout=5, started=monotonic())
        self.assertEqual(result["maa_status"], "completed")
        self.assertEqual([r["requirement"] for r in result["formation_issues"]],
                         ["等级", "技能等级或专精", "精英阶段", "模组"])

    def test_callback_stars_survive_chain_error_and_conflicting_log(self):
        queue = Queue()
        queue.put(event(Message.SubTaskExtraInfo, {"what": "StageDrops", "details": {"stars": 3}}))
        queue.put(event(Message.TaskChainError, {"why": "connection lost"}))
        result = collect(queue, Message, timeout=5, started=monotonic())
        _apply_star_evidence(result, {"template": "StageDrops-Stars-2", "score": 0.99})
        self.assertEqual(result["maa_status"], "failed")
        self.assertEqual(result["outcome"], "cleared")
        self.assertEqual(result["star_source"], "StageDrops")
        self.assertEqual(result["stars"], 3)
        self.assertEqual(result["stage_results"][0]["stars"], 3)

    def test_interrupted_action_without_settlement_keeps_unknown_result(self):
        asst = Mock()
        asst.CallBackType = lambda callback: callback
        instance = Mock()

        def connect(*args):
            callback = args[3]
            callback(*event(Message.SubTaskExtraInfo, {
                "what": "CopilotAction", "details": {"action": "Deploy", "target": "芬"},
            }), None)
            callback(*event(Message.TaskChainError, {"why": "connection lost"}), None)
            return instance

        with (
            tempfile.TemporaryDirectory() as folder,
            patch("copilot.maa._sdk", return_value=(asst, None, Message, None)),
            patch("copilot.maa._connect", side_effect=connect),
        ):
            tmp = Path(folder)
            job = tmp / "demo.json"
            job.write_text(json.dumps({"stage_name": "main_01-07"}), encoding="utf-8")
            for image in (None, RuntimeError("截图失败")):
                with self.subTest(image=image):
                    instance.get_image.side_effect = [image]
                    result = run_copilot(job, tmp, tmp / "user", 2)
                    self.assertEqual(result["maa_status"], "failed")
                    self.assertEqual(result["outcome"], "unknown")
                    self.assertIsNone(result["stars"])
                    self.assertIn("connection lost", result["error"])
                    self.assertEqual(result["last_action"]["target"], "芬")

    def test_completed_with_actions(self):
        queue = Queue()
        queue.put(event(Message.SubTaskExtraInfo, {
            "what": "CopilotAction",
            "details": {"action": "Deploy", "target": "桃金娘", "elapsed_time": 1200},
        }))
        queue.put(event(Message.TaskChainCompleted, {"taskchain": "Copilot"}))
        result = collect(queue, Message, timeout=5, started=monotonic())
        self.assertEqual(result["maa_status"], "completed")
        self.assertEqual(len(result["actions"]), 1)
        self.assertEqual(result["actions"][0]["target"], "桃金娘")

    def test_stars_from_stage_drops(self):
        for details in (
            {"stage": {"stageCode": "1-7"}, "stars": 3},
            {"stage": {"stageCode": "1-7", "stars": 3}},
        ):
            with self.subTest(details=details):
                queue = Queue()
                queue.put(event(Message.SubTaskExtraInfo, {"what": "StageDrops", "details": details}))
                queue.put(event(Message.AllTasksCompleted, {}))
                result = collect(queue, Message, timeout=5, started=monotonic())
                self.assertEqual(result["stars"], 3)
                self.assertEqual(result["outcome"], "cleared")

    def test_two_stars_is_defeat(self):
        queue = Queue()
        queue.put(event(Message.SubTaskExtraInfo, {"what": "StageDrops", "details": {"stage": {"stars": 2}}}))
        queue.put(event(Message.AllTasksCompleted, {}))
        result = collect(queue, Message, timeout=5, started=monotonic())
        self.assertEqual(result["outcome"], "defeated")

    def test_chain_error(self):
        queue = Queue()
        queue.put(event(Message.TaskChainError, {"what": "Copilot", "why": "unsupported"}))
        result = collect(queue, Message, timeout=5, started=monotonic())
        self.assertEqual(result["maa_status"], "failed")
        self.assertIn("unsupported", result["error"])

    def test_timeout(self):
        result = collect(Queue(), Message, timeout=0.05, started=monotonic())
        self.assertEqual(result["maa_status"], "timeout")

    def test_stop_event(self):
        from threading import Event

        stop = Event()
        stop.set()
        result = collect(Queue(), Message, timeout=60, started=monotonic(), stop_event=stop)
        self.assertEqual(result["maa_status"], "stopped")
        self.assertIn("停止", result["error"])

    def test_stop_during_wait(self):
        from threading import Event, Thread
        from time import sleep

        stop = Event()
        queue: Queue = Queue()

        def trigger():
            sleep(0.2)
            stop.set()

        Thread(target=trigger, daemon=True).start()
        started = monotonic()
        result = collect(queue, Message, timeout=60, started=started, stop_event=stop)
        self.assertEqual(result["maa_status"], "stopped")
        self.assertLess(monotonic() - started, 2.0)


class StarEvidenceTest(unittest.TestCase):
    def test_log_fills_missing_stars(self):
        result = {"stars": None}
        _apply_star_evidence(result, {"template": "StageDrops-Stars-2", "score": 0.99})
        self.assertEqual(result["stars"], 2)
        self.assertEqual(result["outcome"], "defeated")
        self.assertEqual(result["star_source"], "log")

    def _log(self, text: str) -> Path:
        handle = tempfile.NamedTemporaryFile("w", suffix=".log", delete=False, encoding="utf-8")
        self.addCleanup(Path(handle.name).unlink, missing_ok=True)
        handle.write(text)
        handle.close()
        return Path(handle.name)

    def test_read_three_stars(self):
        path = self._log("old line\n" + LOG_SAMPLE)
        evidence = read_star_evidence(path, len("old line\n"))
        self.assertEqual(evidence["template"], "StageDrops-Stars-3")
        self.assertAlmostEqual(evidence["score"], 0.994, places=3)
        self.assertEqual(stars_from_evidence(evidence), 3)

    def test_offset_skips_previous_runs(self):
        path = self._log(LOG_SAMPLE + "new run\n")
        evidence = read_star_evidence(path, len(LOG_SAMPLE))
        self.assertIsNone(evidence)

    def test_low_score_is_not_three(self):
        text = "match_templ | StageDrops-Stars-3.png [opencv] score: 0.62 rect: []\n"
        evidence = read_star_evidence(self._log(text), 0)
        self.assertIsNone(stars_from_evidence(evidence))

    def test_two_star_template(self):
        text = "match_templ | StageDrops-Stars-2.png [opencv] score: 0.91 rect: []\n"
        evidence = read_star_evidence(self._log(text), 0)
        self.assertEqual(stars_from_evidence(evidence), 2)


class FailureHintTest(unittest.TestCase):
    def _log(self, text: str) -> Path:
        handle = tempfile.NamedTemporaryFile("w", suffix=".log", delete=False, encoding="utf-8")
        handle.write(text)
        handle.close()
        return Path(handle.name)

    def test_battle_start_missing(self):
        text = (
            '[..] Assistant::append_callback | SubTaskError {"class":"asst::ProcessTask",'
            '"details":{},"first":["BattleStartAll"],"taskchain":"Copilot"}\n'
        )
        failure = read_failure(self._log(text), 0)
        self.assertEqual(failure["task"], "BattleStartAll")
        self.assertIn("开始演习", failure["hint"])

    def test_no_failure(self):
        self.assertIsNone(read_failure(self._log("nothing here\n"), 0))

    def test_missing_and_support_hint(self):
        text = (
            '[..] Assistant::append_callback | SubTaskError {"class":"asst::OperBoxDataConfig",'
            '"details":{"opers":{}},"why":"OperatorMissing","taskchain":"Copilot"}\n'
        )
        failure = read_failure(self._log(text), 0)
        self.assertEqual(failure["task"], "OperatorMissing")
        self.assertIn("未开启助战", failure["hint"])
        self.assertNotIn("助战列表里没有找到", failure["hint"])

    def test_missing_with_support_does_not_claim_a_search_for_each_operator(self):
        text = '{"why":"OperatorMissing","opers":[{"name":"夜莺"},{"name":"能天使"}]}'
        failure = read_failure(self._log(text), 0, support_unit_usage=1)
        self.assertIn("夜莺、能天使", failure["hint"])
        self.assertIn("最多补 1 人", failure["hint"])
        self.assertNotIn("未开启助战", failure["hint"])

    def test_offset_ignores_previous_failure(self):
        text = 'SubTaskError {"first":["BattleStartAll"]}\nnew run ok\n'
        self.assertIsNone(read_failure(self._log(text), len(text)))


if __name__ == "__main__":
    unittest.main()
