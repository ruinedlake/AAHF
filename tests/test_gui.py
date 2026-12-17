import gc
import io
import json
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, get_ident
from time import monotonic, sleep
from unittest.mock import patch

from copilot.box import create_box, save_box, skland_box_path
from copilot.generation_context import GenerationContext
from copilot.prts import JobSummary, QueryResult
from copilot.roster import Owned, Roster
from copilot.skland import Role, SklandError
from copilot.stages import Stage
from copilot.training import CONFIG, DEFAULTS, Standard, load_standards

try:
    import tkinter as tk

    from copilot.gui import MAA_RUN_LOCK, App, JobWindow, RosterWindow, SettingsPage
    from copilot.gui_generate import GenerateWindow
    from copilot.gui_skland import SklandDialog
    from copilot.gui_training import TrainingDialog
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

    def _wait_until(self, condition):
        deadline = monotonic() + 3
        while not condition() and monotonic() < deadline:
            self.root.update()
            sleep(0.005)
        self.assertTrue(condition())

    def _wait_for_result(self, window):
        self._wait_until(lambda: not window.fetch_button.instate(["disabled"]))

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

    def test_roster_reuses_rows_and_replaces_hidden_rows_on_sync(self):
        page = RosterWindow(self.root, self.table, self.box)
        rows = [{"id": f"operator_{i}", "name": f"干员{i}", "own": True, "level": i} for i in range(1, 5)]
        page._set_snapshot(create_box(rows, "local"))
        self.root.update()
        tree = page.tree
        with patch.object(tree, "insert", wraps=tree.insert) as insert, patch.object(tree, "delete") as delete:
            page.query.set("干员2")
            page.query.set("")
            page._sort_by("level")
            self.root.update()
            self.assertEqual(page.selected_id.get(), "operator_2")
            self.assertEqual(len(tree.selection()), 1)
            self.assertEqual([tree.set(i, "level") for i in tree.get_children()], ["1", "2", "3", "4"])
            for index, item in enumerate(tree.get_children()):
                self.assertEqual(tree.tag_has("alternate", item), index % 2 == 1)
            page.query.set("无结果")
            self.assertFalse(tree.selection())
            self.assertEqual(page.selected_name.get(), "无搜索结果")
            page.query.set("operator_2")
            insert.assert_not_called()
            delete.assert_not_called()

        page._set_snapshot(create_box([dict(rows[1], level=80), rows[0]], "yituliu"))
        page.query.set("")
        self.root.update()
        self.assertEqual(len(tree.get_children()), 2)
        self.assertFalse(tree.exists("3"))
        self.assertEqual(page.selected_id.get(), "operator_2")
        self.assertEqual(tree.set(tree.selection()[0], "level"), "80")
        self.assertIn("80 级", page.selected_stats.get())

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

    def test_skland_sync_updates_current_box_jobs_and_generator(self):
        original = create_box([{"id": "demo", "name": "示例干员", "own": True, "level": 10}], "yituliu")
        save_box(self.box, original)
        previous = self.box.read_bytes()
        new_path = skland_box_path(self.box)
        snapshot = create_box([{"id": "demo", "name": "示例干员", "own": True, "level": 60}], "skland")
        with (patch("copilot.gui.tk.Tk", return_value=self.root), patch("copilot.gui.RUNTIME", self.box.parent),
              patch("copilot.setup_wizard.load_config", return_value={}),
              patch("copilot.gui_skland.ask_skland_box", return_value=snapshot) as scan):
            app = App(self.table, self.box)
            jobs = app.show("jobs")
            generate = app.show("generate")
            self.assertEqual(generate.box_path, self.box)
            app.show("roster")
            app.roster.skland_button.invoke()
            scan.assert_called_once_with(app.roster, self.table)
            self.assertEqual(app.roster.active_box_path, new_path)
            self.assertIn("森空岛", app.roster.updated.get())
            self.assertIn("60 级", app.roster.selected_stats.get())
            self.assertIs(app.show("jobs"), jobs)
            self.assertEqual(jobs.box_path, new_path)
            self.assertIs(app.show("generate"), generate)
            self.assertEqual(generate.box_path, new_path)
            self.assertEqual(self.box.read_bytes(), previous)
            self.assertEqual(json.loads(new_path.read_text(encoding="utf-8")), snapshot)
            reopened = RosterWindow(self.root, self.table, self.box)
            self.assertEqual(reopened.active_box_path, new_path)
            self.assertIn("60 级", reopened.selected_stats.get())

    def test_skland_cancel_and_save_failure_preserve_previous_level(self):
        path = skland_box_path(self.box)
        old = create_box([{"id": "demo", "name": "示例干员", "own": True, "level": 10}], "skland")
        save_box(path, old)
        previous = path.read_bytes()
        page = RosterWindow(self.root, self.table, self.box)
        updated = create_box([dict(old["own_opers"][0], level=80)], "skland")
        with patch("copilot.gui_skland.ask_skland_box", side_effect=[None, updated, updated]):
            page.skland_button.invoke()
            self.assertIn("取消", page.status.get())
            with patch("copilot.gui.save_box", side_effect=OSError("只读目录")):
                page.skland_button.invoke()
            self.assertIn("保存森空岛快照失败", page.status.get())
            self.assertEqual(path.read_bytes(), previous)
            self.assertIn("10 级", page.selected_stats.get())
            self.assertFalse(page.fetch_button.instate(["disabled"]))
            page.skland_button.invoke()
            self.assertIn("80 级", page.selected_stats.get())
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), updated)

    @unittest.skipUnless(find_spec("qrcode") and find_spec("PIL"), "需要项目二维码依赖")
    def test_skland_qr_refresh_and_role_selection(self):
        import qrcode

        roles = [Role("12345678", "甲", "官服"), Role("22334455", "乙", "B服")]
        snapshot = create_box([{"id": "demo", "name": "干员", "own": True}], "skland")
        with patch("copilot.gui_skland.SklandClient") as api, patch("qrcode.make", wraps=qrcode.make) as make:
            client = api.return_value
            client.create_login.side_effect = ["first", "second"]
            client.wait_for_login.side_effect = [SklandError("二维码已过期"), None]
            client.roles.return_value = roles
            client.fetch_box.return_value = snapshot
            dialog = SklandDialog(self.root, self.table)
            dialog.withdraw()
            self._wait_until(lambda: "过期" in dialog.status.get())
            self.assertIsNone(dialog.photo)
            self.assertIsNone(dialog.timer)
            dialog.refresh.invoke()
            self._wait_until(lambda: dialog.photo is not None)
            self.assertGreater(dialog.photo.width(), 100)
            self.assertEqual(make.call_args.args[0], "hypergryph://scan_login?scanId=second")
            self._wait_until(lambda: not dialog.confirm.instate(["disabled"]))
            self.assertIsNone(dialog.photo)
            self.assertIn("4455", dialog.roles.cget("values")[1])
            client.fetch_box.assert_not_called()
            dialog.roles.current(1)
            dialog.confirm.invoke()
            self._wait_until(lambda: not dialog.winfo_exists())
            self.assertEqual(dialog.snapshot, snapshot)
            self.assertEqual(client.fetch_box.call_args.args[0], roles[1])
            self.assertEqual(client.close.call_count, 2)

    def test_skland_cancel_discards_late_response(self):
        started, release, finished = Event(), Event(), Event()

        def slow_login():
            started.set()
            release.wait(2)
            raise SklandError("已过期")

        with patch("copilot.gui_skland.SklandClient") as api:
            client = api.return_value
            client.create_login.side_effect = slow_login
            client.close.side_effect = finished.set
            dialog = SklandDialog(self.root, self.table)
            dialog.withdraw()
            try:
                self.assertTrue(started.wait(1))
                session = dialog.session
                dialog.destroy()
                self.assertTrue(session.stop.is_set())
                self.assertIsNone(dialog.timer)
            finally:
                release.set()
            self.assertTrue(finished.wait(1))
            self.root.update()
            self.assertIsNone(dialog.snapshot)
            client.fetch_box.assert_not_called()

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
        self.assertTrue(window.run_practice.instate(["!disabled"]))
        self.assertTrue(window.run_normal.instate(["!disabled"]))
        self.assertEqual(window.run_practice.cget("text"), "尝试演习")
        self.assertIn("耗理智", window.run_normal.cget("text"))
        self.assertIn("缺员", window.status.get())
        self.assertFalse(window.trial_borrow.get())
        self.assertEqual(len(window.req_tree.get_children()), 2)
        with (patch("copilot.gui.JobPreview") as preview, patch("copilot.gui.Thread") as thread,
              patch("copilot.gui.messagebox.askokcancel", return_value=False) as confirm):
            window._open_selected()
            preview.assert_called_once()
            self.assertEqual(preview.call_args.args[1].summary.id, 5)
            confirm.assert_not_called()
            window._run(True)
            confirm.assert_called_once()
            self.assertIn("理智", confirm.call_args.args[1])
            thread.assert_not_called()
        self.assertFalse(window.busy)
        window.trial_borrow_button.invoke()
        self.assertTrue(window.trial_borrow.get())
        window.notebook.select(0)
        self.root.update()
        self.assertFalse(window.trial_borrow.get())
        self.assertFalse(window.trial_borrow_button.winfo_manager())
        self.assertEqual(window.run_practice.cget("text"), "抄这份（演习）")

    def test_sort_jobs_keeps_selection_borrow_choice_and_result(self):
        window = self._jobs_window()
        window.notebook.select(1)
        tree = window.trees["borrow"]
        tree.selection_set("3")
        self.root.update()
        window.trial_borrow.set(False)
        window._show_result("本次执行结果")
        with (patch.object(tree, "insert", wraps=tree.insert) as insert,
              patch.object(window.req_tree, "delete", wraps=window.req_tree.delete) as refresh):
            window._sort_jobs("id")
            window._sort_jobs("id")
            self.root.update()
            self.assertEqual(tree.get_children(), ("4", "3", "2"))
            self.assertEqual(window._selected_candidate().summary.id, 3)
            self.assertFalse(window.trial_borrow.get())
            self.assertEqual(window.bottom.index("current"), 1)
            insert.assert_not_called()
            refresh.assert_not_called()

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

    def _training_case(self):
        owned = {"id": "demo", "name": "桃金娘", "own": True, "elite": 1, "level": 60, "mainSkillLevel": 7}
        self.table.write_text(json.dumps([{"id": "demo", "name": "桃金娘", "rarity": 4}]), encoding="utf8")
        save_box(self.box, create_box([owned], "yituliu"))
        job = JobSummary.from_api({"id": 78, "content": {
            "stage_name": "main_01-07", "difficulty": 1, "opers": [{"name": "桃金娘", "skill": 1}],
            "actions": [{"type": "SpeedUp"}],
        }})
        window = JobWindow(self.root, self.box, self.table)
        self._search_one_job(window, job)
        return window, job

    def _search_one_job(self, window, job):
        with patch("copilot.plan.query", return_value=QueryResult(items=[job], total=1)):
            window._do_search(*window._search_options())
        window._receive_search()
        self.root.update()

    def test_below_default_runs_practice_with_original_json_and_no_support(self):
        with patch("copilot.gui.ROOT", self.box.parent):
            window, job = self._training_case()
        row = window.req_tree.get_children()[0]
        self.assertIn("默认", window.req_tree.set(row, "req"))
        self.assertEqual(window.req_tree.set(row, "status"), "建议演习")
        self.assertIn("建议演习", window.trees["direct"].set("78", "title"))
        self.assertFalse(window.trees["borrow"].get_children())
        self.assertTrue(window.run_practice.instate(["!disabled"]))
        self.assertNotIn("requirements", job.content["opers"][0])
        self._run_selected(window, job)

    def _run_selected(self, window, job, *, navigate=False, borrow=False, formation=True, relax=False):
        original = json.loads(json.dumps(job.content))
        with (
            patch("copilot.gui.RUNTIME", self.box.parent),
            patch("copilot.gui.messagebox.askokcancel", return_value=True) as confirm,
            patch("copilot.prts.get", return_value=job) as get,
            patch("copilot.maa.resolve_maa_dir", return_value=self.box.parent),
            patch("copilot.maa_run.run_copilot", return_value={"maa_status": "completed"}) as run,
        ):
            (window.run_normal if navigate else window.run_practice).invoke()
            self.assertTrue(window.busy)
            self.assertTrue(window.run_practice.instate(["disabled"]))
            self.assertTrue(window.run_normal.instate(["disabled"]))
            deadline = monotonic() + 3
            while window.busy and monotonic() < deadline:
                self.root.update()
                sleep(0.01)
            self.assertFalse(window.busy)
            if navigate or window.campaign:
                confirm.assert_called_once()
                self.assertIn("消耗理智", confirm.call_args.args[1])
            else:
                confirm.assert_not_called()
            get.assert_called_once_with(job.id)
            run.assert_called_once()
            self.assertIs(run.call_args.kwargs["navigate"], navigate)
            self.assertIs(run.call_args.kwargs["formation"], formation)
            self.assertIs(run.call_args.kwargs["ignore_requirements"], relax)
            self.assertEqual(run.call_args.kwargs["support_unit_usage"], int(borrow))
            self.assertEqual(json.loads(run.call_args.args[0].read_text(encoding="utf8")), original)

    def _trial_case(self, opers, *, campaign=False):
        owned = [{"id": name, "name": name, "own": True, "level": 1, "elite": 1}
                 for name in ("桃金娘", "德克萨斯")]
        save_box(self.box, create_box(owned, "yituliu"))
        job = JobSummary.from_api({"id": 81, "content": {
            "stage_name": "camp_02" if campaign else "main_01-07", "opers": opers,
            "actions": [{"type": "SpeedUp"}],
        }})
        window = JobWindow(self.root, self.box, self.table)
        if campaign:
            window.stage.set("camp_02")
        with patch("copilot.gui.ROOT", self.box.parent):
            self._search_one_job(window, job)
        self.assertEqual(window._active_key(), "other")
        self.assertFalse(window.found.direct or window.found.borrowable)
        self.assertFalse(window.found.others[0].analysis.playable)
        self.assertIn("可手动尝试", window.status.get())
        return window, job

    def test_trial_with_two_missing_preserves_classification_and_does_not_borrow(self):
        window, job = self._trial_case([{"name": "夜莺"}, {"name": "能天使"}])
        self.assertEqual(window.found.others[0].missing, 2)
        self._run_selected(window, job)
        self.assertEqual(window._selected_candidate().kind, "other")
        self.assertTrue(window.run_practice.instate(["!disabled"]))

    def test_trial_with_two_underleveled_uses_original_requirements(self):
        window, job = self._trial_case([{"name": name, "requirements": {"elite": 2, "level": 40}}
                                        for name in ("桃金娘", "德克萨斯")])
        self.assertEqual(window.found.others[0].underleveled, 2)
        self._run_selected(window, job)

    def test_formation_switch_can_relax_or_use_current_squad(self):
        window, job = self._trial_case([{"name": name, "requirements": {"elite": 1, "level": 40}}
                                        for name in ("桃金娘", "德克萨斯")])
        window.formation_select.set("放宽练度检查")
        window.formation_select.event_generate("<<ComboboxSelected>>")
        self.root.update()
        self.assertIn("放宽练度", window.status.get())
        self._run_selected(window, job, relax=True)
        window.trial_borrow_button.invoke()
        window.formation_select.set("使用当前编队")
        window.formation_select.event_generate("<<ComboboxSelected>>")
        self.root.update()
        self.assertFalse(window.trial_borrow_button.winfo_manager())
        self._run_selected(window, job, formation=False)
        self.assertEqual(window._active_key(), "other")

    def test_can_use_own_underleveled_operator_without_auto_borrow(self):
        with patch("copilot.gui.ROOT", self.box.parent):
            window, job = self._training_case()
            snapshot = json.loads(self.box.read_text(encoding="utf8"))
            snapshot["own_opers"][0]["mainSkillLevel"] = 6
            save_box(self.box, snapshot)
            job.opers[0]["requirements"] = {"elite": 1, "skill_level": 7}
            self._search_one_job(window, job)
        self.assertEqual(window._active_key(), "borrow")
        self.assertTrue(window.trial_borrow.get())
        window.trial_borrow_button.invoke()
        window.formation_select.set("放宽练度检查")
        self._run_selected(window, job, relax=True, borrow=False)

    def test_confirmed_normal_trial_allows_one_support_for_mixed_shortfalls(self):
        window, job = self._trial_case([{"name": "夜莺"}, {"name": "桃金娘", "requirements": {"elite": 2}}])
        window.trial_borrow_button.invoke()
        self._run_selected(window, job, navigate=True, borrow=True)
        self.assertFalse(window._selected_candidate().borrowable)

    def test_campaign_trial_confirms_cost_without_navigation(self):
        window, job = self._trial_case([{"name": "夜莺"}, {"name": "能天使"}], campaign=True)
        self.assertIn("剿灭", window.run_practice.cget("text"))
        self.assertIn("耗理智", window.run_practice.cget("text"))
        self.assertTrue(window.run_normal.instate(["disabled"]))
        self._run_selected(window, job)

    def test_campaign_shortfall_never_recommends_practice(self):
        with patch("copilot.gui.ROOT", self.box.parent):
            window, job = self._training_case()
            window.stage.set("camp_02")
            job.stage_name = job.content["stage_name"] = "camp_02"
            self._search_one_job(window, job)
        row = window.req_tree.get_children()[0]
        self.assertEqual(window.req_tree.set(row, "status"), "低于建议")
        self.assertIn("低于建议", window.trees["direct"].set("78", "title"))
        self.assertNotIn("建议演习", window.status.get())
        self.assertIn("耗理智", window.run_practice.cget("text"))
        with patch("copilot.gui.reading_panel", return_value=tk.Text(self.root)) as panel:
            window._preview()
            text = panel.return_value.get("1.0", "end")
            self.assertIn("低于建议", text)
            self.assertNotIn("建议演习", text)

    def test_editing_training_invalidates_results_and_updates_next_search(self):
        root = self.box.parent
        with patch("copilot.gui.ROOT", root):
            window, job = self._training_case()
            window.training_button.invoke()
            dialog = next(w for w in window.winfo_children() if isinstance(w, TrainingDialog))
            elite, level, skill = dialog.fields[4]
            self.assertEqual([s.get() for s in (elite, level, skill)], ["精二", "1", "7"])
            level.set("0")
            dialog._save()
            self.assertIn("等级", dialog.message.get())
            self.assertFalse((root / CONFIG).exists())
            self.assertIsNotNone(window.found)
            elite.set("精一")
            level.set("60")
            dialog._save()
            self.assertIsNone(window.found)
            self.assertTrue(window.run_practice.instate(["disabled"]))
            self.assertEqual(load_standards(root)[4], Standard(1, 60, 7))
            self._search_one_job(window, job)
            row = window.req_tree.get_children()[0]
            self.assertEqual(window.req_tree.set(row, "status"), "符合建议")
            self.assertNotIn("建议演习", window.trees["direct"].set("78", "title"))
            dialog = TrainingDialog(window, root, window._training_saved)
            self.assertEqual(dialog.fields[4][1].get(), "60")
            dialog._fill(DEFAULTS)
            dialog._save()
            self.assertEqual(load_standards(root), DEFAULTS)

    def test_preview_distinguishes_author_and_default_in_groups(self):
        with patch("copilot.gui.ROOT", self.box.parent):
            window, job = self._training_case()
            job.groups = [{"name": "先锋", "opers": [
                {"name": "临时干员", "requirements": {"elite": 1, "level": 60}},
                {"name": "桃金娘", "skill": 1},
            ]}]
            job.opers = []
            self._search_one_job(window, job)
        row = window.req_tree.get_children()[0]
        self.assertIn("桃金娘", window.req_tree.set(row, "actual"))
        self.assertEqual(window.req_tree.set(row, "status"), "建议演习")
        with patch("copilot.gui.reading_panel", return_value=tk.Text(self.root)) as panel:
            window._preview()
            text = panel.return_value.get("1.0", "end")
            self.assertIn("作者 ·", text)
            self.assertIn("默认 ·", text)
            self.assertIn("建议演习", text)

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
        report = {"maa_status": "completed", "outcome": "cleared", "stars": 3, "star_source": "StageDrops",
                  "stage_results": [{"stars": 3, "stage_id": "main_04-01#f#", "stage_code": "4-1"}]}
        with (
            patch("copilot.gui.RUNTIME", self.box.parent),
            patch("copilot.prts.get", return_value=job) as get,
            patch("copilot.prts.like") as like,
            patch("copilot.maa.resolve_maa_dir", return_value=self.box.parent),
            patch("copilot.maa_run.run_copilot", return_value=report) as run,
        ):
            window.run_practice.invoke()
            self._wait_until(lambda: not window.busy and window._feedback is None)
            get.assert_called_once_with(45)
            like.assert_called_once_with(45)
            self.assertIn("已为作业点赞", window.status.get())
            run.assert_called_once()
            self.assertEqual(run.call_args.kwargs["support_unit_usage"], 1)
            self.assertTrue(run.call_args.kwargs["force_raid"])
            self.assertFalse(run.call_args.kwargs["navigate"])
            self.assertEqual(json.loads(run.call_args.args[0].read_text(encoding="utf-8")), job.content)
        self.assertEqual(window.bottom.index("current"), 1)
        self.assertEqual(json.loads(window.result.get("1.0", "end")), report)

    def test_switch_off_auto_like_before_three_star_clear(self):
        with patch("copilot.gui.ROOT", self.box.parent):
            window, job = self._training_case()
        self.assertTrue(window.auto_like.get())
        window.like_button.invoke()
        result = {"maa_status": "completed", "outcome": "cleared", "stars": 3, "star_source": "StageDrops"}
        with (patch("copilot.gui.RUNTIME", self.box.parent), patch("copilot.prts.get", return_value=job),
              patch("copilot.maa.resolve_maa_dir", return_value=self.box.parent),
              patch("copilot.maa_run.run_copilot", return_value=result), patch("copilot.prts.like") as like):
            window.run_practice.invoke()
            self._wait_until(lambda: not window.busy and window._feedback is None)
            self.assertIn("自动点赞已关闭", window.status.get())
            like.assert_not_called()

    def test_slow_like_releases_maa_and_keeps_current_tab_and_status(self):
        with patch("copilot.gui.ROOT", self.box.parent):
            window, job = self._training_case()
        report = {"maa_status": "completed", "outcome": "cleared", "stars": 3, "star_source": "StageDrops"}
        release = Event()
        with (patch("copilot.gui.RUNTIME", self.box.parent), patch("copilot.prts.get", return_value=job),
              patch("copilot.maa.resolve_maa_dir", return_value=self.box.parent),
              patch("copilot.maa_run.run_copilot", return_value=report),
              patch("copilot.prts.like", side_effect=lambda _: release.wait(5)) as like):
            window.run_practice.invoke()
            try:
                self._wait_until(lambda: not window.busy and like.called)
                self.assertFalse(MAA_RUN_LOCK.locked())
                self.assertFalse(window.run_practice.instate(["disabled"]))
                self.assertIn("三星通关", window.status.get())
                self.assertIn("后台处理社区反馈", window.status.get())
                self.assertEqual(json.loads(window.result.get("1.0", "end")), report)
                window.bottom.select(0)
                window.stage.set("4-1")
                status = window.status.get()
            finally:
                release.set()
            self._wait_until(lambda: window._feedback is None)
            like.assert_called_once_with(job.id)
        self.assertEqual(window.bottom.index("current"), 0)
        self.assertEqual(window.status.get(), status)
        result = json.loads(window.result.get("1.0", "end"))
        self.assertEqual(result["community_feedback"]["status"], "liked")

    def test_old_like_cannot_overwrite_second_run(self):
        with patch("copilot.gui.ROOT", self.box.parent):
            window, job = self._training_case()
        first = {"maa_status": "completed", "outcome": "cleared", "stars": 3, "star_source": "StageDrops"}
        second = {"maa_status": "completed", "outcome": "not_three", "stars": 2}
        release = Event()
        with (patch("copilot.gui.RUNTIME", self.box.parent), patch("copilot.prts.get", return_value=job),
              patch("copilot.maa.resolve_maa_dir", return_value=self.box.parent),
              patch("copilot.maa_run.run_copilot", side_effect=[first, second]),
              patch("copilot.prts.like", side_effect=lambda _: release.wait(5)) as like):
            window.run_practice.invoke()
            pending = window._feedback
            try:
                self._wait_until(lambda: not window.busy and like.called)
                window.run_practice.invoke()
                self._wait_until(lambda: not window.busy and window._feedback is None)
            finally:
                release.set()
            self.assertEqual(pending.result(timeout=2)["status"], "liked")
            self._wait_until(lambda: not self.root.tk.call("after", "info"))
            like.assert_called_once_with(job.id)
        self.assertEqual(json.loads(window.result.get("1.0", "end"))["stars"], 2)
        self.assertNotIn("已为作业点赞", window.status.get())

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

    def test_settings_reuses_saved_values_and_manual_detection_runs_off_tk(self):
        config = {"maa_dir": "mypath", "adb": "myadb", "address": "mydevice"}
        detected = {"maa_dir": "newpath", "adb": "newadb", "address": "newdevice", "notes": []}
        workers = []

        def detect(_):
            workers.append(get_ident())
            return detected

        with (patch("copilot.setup_wizard.load_config", return_value=config),
              patch("copilot.setup_wizard.detect_environment", side_effect=detect) as scan):
            page = SettingsPage(self.root, self.box.parent)
            self.root.update()
            scan.assert_not_called()
            self.assertEqual(page.values["address"].get(), "mydevice")
            page.detect_button.invoke()
            page.detect_button.invoke()
            page.values["address"].set("edited")
            self._wait_until(lambda: not page.detect_button.instate(["disabled"]))
            scan.assert_called_once()
            self.assertNotEqual(workers, [get_ident()])
            self.assertEqual(page.values["address"].get(), "edited")
            self.assertEqual(page.values["adb"].get(), "newadb")
            self.assertEqual(page.values["maa_dir"].get(), "newpath")

    def test_settings_autofill_does_not_block_or_replace_saved_fields(self):
        started, release = Event(), Event()

        def slow_detect(_):
            started.set()
            release.wait(2)
            return {"maa_dir": "autopath", "adb": "auto", "address": "auto", "notes": []}

        with (patch("copilot.setup_wizard.load_config", return_value={"maa_dir": "saved"}),
              patch("copilot.setup_wizard.detect_environment", side_effect=slow_detect)):
            try:
                page = SettingsPage(self.root, self.box.parent)
                self.assertTrue(started.wait(1))
                self.root.after_idle(lambda: page.values["address"].set("edited"))
                self.root.update()
                self.assertTrue(page.detect_button.instate(["disabled"]))
                self.assertEqual(page.values["address"].get(), "edited")
            finally:
                release.set()
            self._wait_until(lambda: not page.detect_button.instate(["disabled"]))
        self.assertEqual(page.values["maa_dir"].get(), "saved")
        self.assertEqual(page.values["address"].get(), "edited")
        self.assertEqual(page.values["adb"].get(), "auto")

    def test_settings_detection_error_allows_retry_and_close_cancels_timer(self):
        with patch("copilot.setup_wizard.detect_environment", side_effect=OSError("设备离线")):
            page = SettingsPage(self.root, self.box.parent)
            self._wait_until(lambda: not page.detect_button.instate(["disabled"]))
            self.assertIn("设备离线", page.status.get())
            before = set(self.root.tk.call("after", "info"))
            page.detect_button.invoke()
            self.assertGreater(len(self.root.tk.call("after", "info")), len(before))
            page.destroy()
            self.assertEqual(set(self.root.tk.call("after", "info")), before)

    def test_settings_displays_scaled_connection_screenshot(self):
        png = self.box.parent / "screen.png"
        tk.PhotoImage(master=self.root, width=1280, height=720).write(str(png), format="png")
        (self.box.parent / "MaaCore.dll").touch()
        config = {"maa_dir": ".", "adb": "adb", "address": "device"}
        with (patch("copilot.setup_wizard.load_config", return_value=config),
              patch("copilot.setup_wizard.probe_connection", return_value=(True, "连接成功", png))):
            page = SettingsPage(self.root, self.box.parent)
            page.test_button.invoke()
            self._wait_until(lambda: not page.test_button.instate(["disabled"]))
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
