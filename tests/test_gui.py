import gc
import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest.mock import patch

from copilot.box import create_box, save_box
from copilot.generation_context import GenerationContext
from copilot.prts import JobSummary, QueryResult
from copilot.roster import Owned, Roster
from copilot.stages import Stage

try:
    import tkinter as tk

    from copilot.gui import App, JobWindow, RosterWindow, SettingsPage
    from copilot.gui_generate import GenerateWindow
except ImportError:
    tk = None


@unittest.skipUnless(tk, "Python 未提供 Tkinter")
class RosterWindowTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.root.withdraw()
        self.addCleanup(self._destroy_root)

        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.table = Path(temp.name) / "operators.json"
        self.box = Path(temp.name) / "OperBoxData.yituliu.json"
        self.table.write_text(json.dumps([{"id": "demo", "name": "示例干员"}]), encoding="utf-8")

    def _destroy_root(self):
        self.root.destroy()
        self.root = None
        # 在 Tk 所在线程回收上一个测试留下的控件和回调。
        gc.collect()

    def _wait_for_result(self, window):
        deadline = monotonic() + 3
        while window.fetch_button.instate(["disabled"]) and monotonic() < deadline:
            self.root.update()
            sleep(0.01)
        self.assertFalse(window.fetch_button.instate(["disabled"]))

    def test_token_fetch_search_and_export(self):
        operator = {
            "id": "demo", "level": 70, "evolvePhase": 2, "potentialRank": 3, "mainSkillLevel": 7,
            "skills": [{"id": "skill_demo", "level": 3}],
            "equips": [{"id": "equip_demo", "type": "X", "level": 2}],
        }
        response = io.BytesIO(json.dumps({"code": 200, "data": [operator]}).encode())
        response.status = 200
        window = RosterWindow(self.root, self.table, self.box)
        self.assertTrue(window.token_entry.cget("show"))
        with patch("copilot.yituliu.HTTPSConnection") as connect:
            client = connect.return_value
            client.getresponse.return_value = response
            window.token.set("sample-read-token")
            window.fetch_button.invoke()
            self._wait_for_result(window)
            client.request.assert_called_once_with(
                "GET", "/open-api/operator/info", headers={"Authorization": "sample-read-token"},
            )

        self.assertEqual(window.token.get(), "")
        self.assertEqual(window.count.get(), "1 名")
        self.assertEqual(window.selected_name.get(), "示例干员")
        self.assertEqual(window.skills.item(window.skills.get_children()[0], "values"), ("技能 1", "3"))
        self.assertEqual(window.equips.item(window.equips.get_children()[0], "values"), ("X 模组", "2"))
        self.assertNotIn("sample-read-token", self.box.read_text(encoding="utf-8"))

        window.query.set("不存在")
        self.assertEqual(window.count.get(), "0 / 1 名")
        window.query.set("demo")
        self.assertEqual(window.count.get(), "1 / 1 名")

        output = self.box.with_name("export.json")
        with patch("copilot.gui.filedialog.asksaveasfilename", return_value=str(output)):
            window.export_button.invoke()
        self.assertEqual(output.read_bytes(), self.box.read_bytes())

    def test_fetch_failure_keeps_the_loaded_snapshot(self):
        save_box(self.box, create_box([{"id": "demo", "name": "原有干员", "own": True}], "yituliu"))
        original = self.box.read_bytes()
        window = RosterWindow(self.root, self.table, self.box)
        with patch("copilot.gui.fetch_yituliu_box", side_effect=RuntimeError("Token 无效")):
            window.token.set("sample-read-token")
            window.fetch_button.invoke()
            self._wait_for_result(window)
        self.assertEqual(window.token.get(), "")
        self.assertIn("Token 无效", window.status.get())
        self.assertEqual(window.selected_name.get(), "原有干员")
        self.assertEqual(self.box.read_bytes(), original)

    def test_job_search_uses_local_box_until_yituliu_sync(self):
        local_box = self.box.with_name("OperBoxData.json")
        save_box(local_box, create_box([{"id": "demo", "name": "本地干员", "own": True}], "local"))
        window = RosterWindow(self.root, self.table, self.box, fallback_box_path=local_box)
        self.assertEqual(window.selected_name.get(), "本地干员")

        with patch("copilot.gui.JobWindow") as jobs:
            window._open_jobs()
            jobs.assert_called_once_with(self.root, local_box, self.table)

        snapshot = create_box([{"id": "demo", "name": "同步干员", "own": True}], "yituliu")
        with patch("copilot.gui.fetch_yituliu_box", return_value=snapshot):
            window.token.set("sample-read-token")
            window.fetch_button.invoke()
            self._wait_for_result(window)

        self.assertEqual(window.selected_name.get(), "同步干员")
        with patch("copilot.gui.JobWindow") as jobs:
            window._open_jobs()
            jobs.assert_called_once_with(self.root, self.box, self.table)

    def _jobs_window(self):
        owned = {"id": "demo", "name": "示例干员", "own": True, "level": 30}
        save_box(self.box, create_box([owned], "yituliu"))
        jobs = [
            JobSummary(id=1, opers=[{"name": "示例干员"}]),
            JobSummary(id=2, opers=[{"name": "遥"}]),
            JobSummary(id=3, opers=[{"name": "示例干员", "requirements": {"level": 50}}]),
            JobSummary(id=4, groups=[{"name": "先锋组", "opers": [{"name": "桃金娘"}, {"name": "极境"}]}]),
            JobSummary(id=5, opers=[{"name": "芬"}, {"name": "极境"}]),
        ]

        window = JobWindow(self.root, self.box, self.table)
        window.window.withdraw()
        with patch("copilot.plan.query", return_value=QueryResult(items=jobs, total=len(jobs))):
            window._do_search("1-7")
        window._receive_search()
        self.root.update()
        return window

    def test_borrow_tab_shows_support_candidates(self):
        window = self._jobs_window()
        self.assertNotIn("support", window.trees["direct"]["columns"])
        self.assertTrue(window.trees["direct"].exists("1"))
        borrow = window.trees["borrow"]
        self.assertEqual(borrow.heading("support", "text"), "助战候选")
        self.assertEqual(borrow.set("2", "support"), "遥")
        self.assertEqual(borrow.set("3", "support"), "示例干员")
        self.assertEqual(borrow.set("4", "support"), "桃金娘、极境")

    def test_module_shortfall_shows_required_branch_and_actual_level(self):
        owned = {"id": "demo", "name": "示例干员", "own": True,
                 "equips": [{"type": "X", "level": 3}, {"type": "Y", "level": 1}]}
        save_box(self.box, create_box([owned], "yituliu"))
        job = JobSummary(id=25, opers=[{"name": "示例干员", "requirements": {"module": 2, "module_level": 2}}])
        window = JobWindow(self.root, self.box, self.table)
        with patch("copilot.plan.query", return_value=QueryResult(items=[job])):
            window._do_search("1-7")
        window._receive_search()
        self.root.update()
        self.assertEqual(window.notebook.index("current"), 1)
        self.assertEqual(window.trees["borrow"].set("25", "support"), "示例干员")
        row = window.req_tree.get_children()[0]
        self.assertIn("Y 模组 ≥2级", window.req_tree.set(row, "req"))
        self.assertIn("Y 模组1级", window.req_tree.set(row, "actual"))
        self.assertEqual(window.req_tree.set(row, "status"), "练度不足")

    def test_active_tab_controls_preview_and_run(self):
        window = self._jobs_window()
        window.notebook.select(1)
        window.trees["borrow"].selection_set("3")
        self.root.update()
        self.assertEqual(window._selected_candidate().summary.id, 3)
        self.assertIn("练度不足", window.status.get())
        self.assertNotIn("编队可用", window.status.get())
        self.assertTrue(window.run_practice.instate(["!disabled"]))
        window.notebook.select(2)
        self.root.update()
        self.assertTrue(window.run_practice.instate(["disabled"]))
        self.assertTrue(window.run_normal.instate(["disabled"]))
        self.assertEqual(len(window.req_tree.get_children()), 2)
        with patch("copilot.gui.JobPreview") as preview, patch("copilot.gui.Thread") as thread:
            window._open_selected()
            preview.assert_called_once()
            self.assertEqual(preview.call_args.args[1].summary.id, 5)
            window._run(True)
            thread.assert_not_called()

    def test_execution_result_survives_tree_events(self):
        window = self._jobs_window()
        window.run_results.put(({"maa_status": "completed", "outcome": "cleared", "stars": 3,
                                 "star_source": "StageDrops",
                                 "star_evidence": {"template": "StageDrops-Stars-2", "score": 0.9}}, None))
        window._receive_run()
        self.root.update()
        self.assertEqual(window.bottom.index("current"), 1)
        self.assertIn("三星通关", window.status.get())
        self.assertIn("结算回调", window.status.get())
        self.assertNotIn("Stars-2", window.status.get())
        self.assertEqual(json.loads(window.result.get("1.0", "end"))["stars"], 3)

    def test_filter_change_discards_old_and_late_results(self):
        window = self._jobs_window()
        with patch("copilot.plan.query", return_value=QueryResult(items=[JobSummary(id=6)])):
            window._do_search("1-7")
        window.difficulty.set("突袭/磨难")
        self.assertIsNone(window._selected_candidate())
        window._receive_search()
        self.root.update()
        self.assertIsNone(window.found)
        self.assertIn("重新搜索", window.status.get())
        self.assertTrue(window.run_normal.instate(["disabled"]))

    def test_box_change_blocks_old_selection(self):
        window = self._jobs_window()
        self.box.unlink()
        with patch("copilot.gui.Thread") as thread:
            window._run(False)
            thread.assert_not_called()
        self.assertIsNone(window.found)

    def test_raid_support_execution_uses_selected_job_and_keeps_report(self):
        window = self._jobs_window()
        window.stage.set("4-1")
        window.difficulty.set("突袭/磨难")
        job = JobSummary.from_api({"id": 45, "content": {
            "stage_name": "main_04-01", "difficulty": 3, "opers": [{"name": "极境"}],
            "actions": [{"type": "SpeedUp"}],
        }})
        with patch("copilot.plan.query", return_value=QueryResult(items=[job], total=1)):
            window._do_search(*window._search_options())
        window._receive_search()
        self.root.update()
        self.assertEqual(window.notebook.index("current"), 1)
        self.assertEqual(window.trees["borrow"].set("45", "support"), "极境")
        report = {"maa_status": "completed", "outcome": "cleared", "stars": 3}
        with (
            patch("copilot.gui.RUNTIME", self.box.parent),
            patch("copilot.prts.get", return_value=job) as get,
            patch("copilot.maa.resolve_maa_dir", return_value=self.box.parent),
            patch("copilot.maa_run.run_copilot", return_value=report) as run,
        ):
            window.run_practice.invoke()
            deadline = monotonic() + 3
            while window.busy and monotonic() < deadline:
                self.root.update()
                sleep(0.01)
            self.assertFalse(window.busy)
            get.assert_called_once_with(45)
            run.assert_called_once()
            self.assertEqual(run.call_args.kwargs["support_unit_usage"], 1)
            self.assertTrue(run.call_args.kwargs["force_raid"])
            self.assertFalse(run.call_args.kwargs["navigate"])
            self.assertEqual(json.loads(run.call_args.args[0].read_text(encoding="utf-8")), job.content)
        self.assertEqual(window.bottom.index("current"), 1)
        self.assertEqual(json.loads(window.result.get("1.0", "end")), report)

    def test_campaign_double_click_is_preview_only(self):
        window = self._jobs_window()
        window.stage.set("camp_02")
        with patch("copilot.plan.query", return_value=QueryResult(items=[JobSummary(id=9)])):
            window._do_search(*window._search_options())
        window._receive_search()
        self.root.update()
        self.assertTrue(window.run_normal.instate(["disabled"]))
        self.assertIn("耗理智", window.run_practice.cget("text"))
        with patch("copilot.gui.JobPreview") as preview, patch("copilot.gui.Thread") as thread:
            window._open_selected()
            preview.assert_called_once()
            thread.assert_not_called()

    def test_open_generator_carries_stage_and_difficulty(self):
        save_box(self.box, create_box([{"id": "demo", "name": "示例干员", "own": True}], "yituliu"))
        with (
            patch("copilot.gui.tk.Tk", return_value=self.root),
            patch("copilot.gui.RUNTIME", self.box.parent),
            patch("copilot.setup_wizard.load_config", return_value={}),
        ):
            app = App(self.table, self.box)
            window = app.show("jobs")
            window.stage.set("4-1")
            window.difficulty.set("突袭/磨难")
            window._open_generator()
            page = app.pages["generate"]
            self.assertEqual((page.stage.get(), page.difficulty.get()), ("4-1", "突袭/磨难"))
            app.show("jobs")
            window.stage.set("4-2")
            app.show("generate")
            self.assertEqual(page.stage.get(), "4-2")
            page.operation = "generate"
            app.show("jobs")
            window.stage.set("4-3")
            window._open_generator()
            self.assertEqual(page.stage.get(), "4-2")

    def test_settings_displays_scaled_connection_screenshot(self):
        png = self.box.parent / "screen.png"
        tk.PhotoImage(master=self.root, width=1280, height=720).write(str(png), format="png")
        detected = {"adb": None, "maa_dir": None, "address": None, "notes": []}
        with patch("copilot.setup_wizard.detect_environment", return_value=detected), patch.object(
            SettingsPage, "after",
        ):
            page = SettingsPage(self.root, self.box.parent)
            page.queue.put((True, "连接成功", png))
            page._poll()
        self.assertIsNotNone(page.preview)
        self.assertLessEqual(page.preview.height(), 190)
        self.assertLessEqual(page.preview.width(), 480)

    def test_generate_window_checks_data_then_previews_and_runs_draft(self):
        save_box(self.box, create_box([{"id": "fang", "name": "芬", "own": True}], "yituliu"))
        original_reference = {"stage_name": "main_01-07", "actions": [{"type": "Deploy", "name": "芬"}],
                              "doc": {"title": "原始作业"}}
        context = GenerationContext(
            stage=Stage("main_01-07", "1-7", "暴君", "NORMAL"),
            roster=Roster([Owned("芬", elite=1)]),
            payload={"stage": {"map": {"width": 1, "height": 1}}, "references": [{"job_id": 101217}]},
            warnings=[], tiles=[[{"buildableType": 1}]],
            reference_ids=(101217,), reference_jobs={101217: original_reference},
        )
        draft = {
            "stage_name": "main_01-07", "opers": [{"name": "芬", "skill": 1}],
            "actions": [{"type": "Deploy", "name": "芬", "direction": "Left", "location": [0, 0], "costs": 9}],
        }
        window = GenerateWindow(self.root, "1-7", self.box, self.table, self.table, self.box.parent)
        window.window.withdraw()

        def wait_for_worker():
            deadline = monotonic() + 3
            while window.operation is not None and monotonic() < deadline:
                self.root.update()
                sleep(0.01)
            self.assertIsNone(window.operation)

        with patch("copilot.generation_context.build_context", return_value=context) as build, patch(
            "copilot.llm.complete_json", return_value=draft,
        ) as model:
            window.check_button.invoke()
            wait_for_worker()
            model.assert_not_called()
            self.assertIn("1 名已持有干员", window.panels["context"].get("1.0", "end"))
            self.assertEqual(window.reference_selector.get(), "#101217")
            self.assertEqual(json.loads(window.panels["references"].get("1.0", "end")), original_reference)
            self.assertTrue(window.practice_button.instate(["disabled"]))

            window.api_key.set("demo-api-key")
            window.generate_button.invoke()
            wait_for_worker()
            model.assert_called_once()
            self.assertEqual(model.call_args.args, ("https://api.deepseek.com", "deepseek-flash", "demo-api-key"))
            self.assertEqual(json.loads(model.call_args.kwargs["user"])["references"], [{"job_id": 101217}])
            build.assert_called_once()

        self.assertEqual(window.api_key.get(), "")
        self.assertIn("芬", window.panels["draft"].get("1.0", "end"))
        self.assertIn("费用 ≥ 9", window.panels["draft"].get("1.0", "end"))
        self.assertIn('"actions"', window.panels["json"].get("1.0", "end"))
        with patch(
            "copilot.practice.run_copilot", return_value={"maa_status": "completed", "stars": None, "actions": []},
        ) as maa, patch("copilot.gui_generate.messagebox.askokcancel", return_value=False) as confirm:
            window.practice_button.invoke()
            maa.assert_not_called()
            confirm.return_value = True
            window.practice_button.invoke()
            wait_for_worker()
            maa.assert_called_once()
            self.assertIs(maa.call_args.kwargs["navigate"], False)
        self.assertIn("星级待确认", window.panels["practice"].get("1.0", "end"))
        reports = list((self.box.parent / "maa-runs").glob("*.json"))
        self.assertEqual(len(reports), 1)
        self.assertIsNone(json.loads(reports[0].read_text(encoding="utf-8"))["stars"])
        window.set_target("4-1", "突袭/磨难")
        self.assertTrue(window.save_button.instate(["!disabled"]))
        self.assertTrue(window.practice_button.instate(["disabled"]))
        self.assertIsNone(window.prepared)
        self.assertEqual(window.reference_jobs, {})
        with patch("copilot.gui_generate.messagebox.askokcancel") as confirm:
            window._practice()
            confirm.assert_not_called()
