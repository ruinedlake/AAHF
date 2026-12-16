"""在桌面检查生成资料、预览作业并交给 MAA 演习。"""

from __future__ import annotations

import json
import re
import tkinter as tk
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event, Thread
from tkinter import filedialog, messagebox, ttk
from typing import TYPE_CHECKING

from .gui import CARD_PADDING, MAA_RUN_LOCK, PAGE_PADDING, ROOT, apply_theme, reading_panel, wrapping_label
from .llm import DEEPSEEK_API_BASE, DEEPSEEK_MODEL, deepseek_api_key_from_env

if TYPE_CHECKING:
    from .generate import GeneratedJob
    from .generation_context import GenerationContext


ContextKey = tuple[str, str | None, Path, int, Path | None, int | None]


class GeneratePage(ttk.Frame):
    def __init__(
        self, master: tk.Misc, stage: str, box_path: Path, table_path: Path,
        stages_path: Path, runtime: Path, app: object | None = None,
    ):
        super().__init__(master, style="Page.TFrame")
        self.window = self
        self.root = self.winfo_toplevel()
        self.app = app
        self.box_path = box_path
        self.table_path = table_path
        self.stages_path = stages_path
        self.runtime = runtime
        self.stage_file: Path | None = None
        self.prepared: tuple[ContextKey, GenerationContext] | None = None
        self.reference_jobs: dict[int, dict] = {}
        self.result: GeneratedJob | None = None
        self.result_key: ContextKey | None = None
        self.events: SimpleQueue[tuple[str, object]] = SimpleQueue()
        self.operation: str | None = None
        self.stop_event: Event | None = None
        self.input_widgets: list[ttk.Widget] = []

        self.stage = tk.StringVar(self, value=stage)
        self.difficulty = tk.StringVar(self, value="按关卡代号")
        self.api_key = tk.StringVar(self)
        self.stage_file_label = tk.StringVar(self)
        self.status = tk.StringVar(self, value="可以先检查生成资料。此步骤无需 API Key。")
        self.practice_tip = tk.StringVar(self)
        if app is None:
            apply_theme(self.root)
        self._build()
        for field in (self.stage, self.difficulty, self.stage_file_label):
            field.trace_add("write", self._inputs_changed)

    def withdraw(self) -> None:  # 兼容旧的 Toplevel 用法
        self.pack_forget()

    def deiconify(self) -> None:
        self.pack(fill="both", expand=True)

    def set_box(self, box_path: Path) -> None:
        self.box_path = box_path
        self.box_label.configure(text=f"当前 BOX  {box_path.name}")
        self._inputs_changed()

    def set_target(self, stage: str, difficulty: str) -> None:
        if self.operation is not None or not stage:
            return
        if (self.stage.get().strip(), self.difficulty.get()) != (stage, difficulty):
            if self.stage_file is not None:
                self._pick_stage_file(clear=True)
            self.stage.set(stage)
            self.difficulty.set(difficulty)

    def _context_key(self) -> ContextKey:
        difficulty = {"普通": "normal", "突袭/磨难": "four_star"}.get(self.difficulty.get())
        return (
            self.stage.get().strip(), difficulty, self.box_path, self.box_path.stat().st_mtime_ns,
            self.stage_file, self.stage_file.stat().st_mtime_ns if self.stage_file else None,
        )

    def _matches(self, key: ContextKey | None) -> bool:
        try:
            return key is not None and self._context_key() == key
        except OSError:
            return False

    def _inputs_changed(self, *_args) -> None:
        if self.operation is not None:
            return
        if self.prepared and not self._matches(self.prepared[0]):
            self.prepared = None
            self._set_reference_jobs({})
            self._show("context", "关卡、难度或资料已变化，请重新检查生成资料。")
            self._set_status("请重新检查生成资料。")
        self._update_controls()

    def _build(self) -> None:
        page = ttk.Frame(self.window, padding=PAGE_PADDING)
        page.pack(fill="both", expand=True)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(3, weight=1)

        ttk.Label(page, text="AI 生成作业", style="PageTitle.TLabel").grid(row=0, column=0, sticky="w")
        self.box_label = wrapping_label(page, text=f"当前 BOX  {self.box_path.name}", style="Muted.TLabel")
        self.box_label.grid(row=1, column=0, sticky="ew", pady=(4, 16))

        form = ttk.Frame(page, style="Surface.TFrame", padding=CARD_PADDING)
        form.grid(row=2, column=0, sticky="ew", pady=(0, 16))
        form.columnconfigure(1, weight=1)

        ttk.Label(form, text="关卡", style="Surface.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 16))
        stage_input = ttk.Entry(form, textvariable=self.stage, width=16)
        stage_input.grid(row=0, column=1, sticky="ew")
        self.input_widgets.append(stage_input)
        ttk.Label(form, text="难度", style="Surface.TLabel").grid(row=0, column=2, sticky="w", padx=(16, 12))
        difficulty = ttk.Combobox(
            form, textvariable=self.difficulty, values=("按关卡代号", "普通", "突袭/磨难"),
            state="readonly", width=13,
        )
        difficulty.grid(row=0, column=3, sticky="w")
        self.input_widgets.append(difficulty)

        ttk.Label(form, text="关卡资料 JSON", style="Surface.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 16), pady=(12, 0),
        )
        ttk.Entry(form, textvariable=self.stage_file_label, state="readonly").grid(
            row=1, column=1, sticky="ew", pady=(12, 0),
        )
        files = ttk.Frame(form, style="Surface.TFrame")
        files.grid(row=1, column=2, columnspan=2, sticky="w", padx=(16, 0), pady=(12, 0))
        choose = ttk.Button(files, text="选择…", command=self._pick_stage_file)
        choose.pack(side="left")
        clear = ttk.Button(files, text="清除", command=lambda: self._pick_stage_file(clear=True))
        clear.pack(side="left", padx=(10, 0))
        self.input_widgets.extend((choose, clear))

        ttk.Label(form, text=f"DeepSeek · {DEEPSEEK_MODEL}", style="Section.TLabel").grid(
            row=2, column=0, columnspan=4, sticky="w", pady=(16, 8),
        )
        ttk.Label(form, text="API Key", style="Surface.TLabel").grid(row=3, column=0, sticky="w", padx=(0, 16))
        ttk.Entry(form, textvariable=self.api_key, show="●").grid(row=3, column=1, columnspan=3, sticky="ew")
        wrapping_label(form, text="生成会发送 BOX、关卡资料和参考作业的编队与动作。",
                       style="SurfaceMuted.TLabel").grid(row=4, column=0, columnspan=4, sticky="ew", pady=(10, 0))

        self.notebook = ttk.Notebook(page)
        self.notebook.grid(row=3, column=0, sticky="nsew")
        self.panels = {
            "context": self._output_tab("生成资料"),
            "references": self._output_tab("参考 JSON", references=True),
            "draft": self._output_tab("作业预览"),
            "json": self._output_tab("作业 JSON"),
            "practice": self._output_tab("演习结果"),
        }
        self._show("context", "点「检查生成资料」查看实际读取到的 BOX、关卡资料和参考作业。")
        self._set_reference_jobs({})

        actions = ttk.Frame(page)
        actions.grid(row=4, column=0, sticky="ew", pady=(14, 0))
        self.check_button = ttk.Button(actions, text="检查生成资料", command=lambda: self._start(generate=False))
        self.check_button.pack(side="left")
        self.generate_button = ttk.Button(
            actions, text="开始生成", style="Primary.TButton", command=lambda: self._start(generate=True),
        )
        self.generate_button.pack(side="left", padx=(12, 0))
        self.save_button = ttk.Button(actions, text="保存作业 JSON", command=self._save, state="disabled")
        self.save_button.pack(side="left", padx=(12, 0))
        self.stop_button = ttk.Button(actions, text="停止执行", command=self._stop, state="disabled")
        self.stop_button.pack(side="right")
        self.practice_button = ttk.Button(actions, text="交给 MAA 演习", command=self._practice, state="disabled")
        self.practice_button.pack(side="right", padx=(0, 12))
        self.practice_label = wrapping_label(page, textvariable=self.practice_tip, style="Muted.TLabel")
        self.practice_label.grid(row=5, column=0, sticky="ew", pady=(10, 0))
        self.practice_label.grid_remove()
        self.status_label = wrapping_label(page, textvariable=self.status, style="Muted.TLabel")
        self.status_label.grid(row=6, column=0, sticky="ew", pady=(10, 0))

    def _output_tab(self, label: str, *, references: bool = False) -> tk.Text:
        panel = ttk.Frame(self.notebook, style="Surface.TFrame")
        self.notebook.add(panel, text=label)
        if references:
            selector_row = ttk.Frame(panel, style="Surface.TFrame", padding=(18, 12))
            selector_row.pack(fill="x")
            ttk.Label(selector_row, text="作业 ID", style="Surface.TLabel").pack(side="left", padx=(0, 12))
            self.reference_selector = ttk.Combobox(selector_row, state="disabled", width=16)
            self.reference_selector.pack(side="left")
            self.reference_selector.bind("<<ComboboxSelected>>", self._preview_reference)
        return reading_panel(panel)

    def _pick_stage_file(self, *, clear: bool = False) -> None:
        if clear:
            self.stage_file = None
            self.stage_file_label.set("")
            return
        file = filedialog.askopenfilename(
            parent=self.window, title="选择关卡资料 JSON", filetypes=(("JSON 文件", "*.json"),),
        )
        if file:
            self.stage_file = Path(file)
            self.stage_file_label.set(file)

    def _set_reference_jobs(self, jobs: dict[int, dict], *, empty_text: str = "暂无完整参考作业。") -> None:
        self.reference_jobs = jobs
        self.reference_selector.configure(
            values=[f"#{job_id}" for job_id in jobs], state="readonly" if jobs else "disabled",
        )
        if jobs:
            self.reference_selector.current(0)
            self._preview_reference()
        else:
            self.reference_selector.set("")
            self._show("references", empty_text, select=False)

    def _preview_reference(self, _event=None) -> None:
        selected = self.reference_selector.get()
        if selected:
            job = self.reference_jobs[int(selected[1:])]
            self._show("references", json.dumps(job, ensure_ascii=False, indent=2), select=False)

    def _set_status(self, value: str, *, error: bool = False) -> None:
        self.status.set(value)
        self.status_label.configure(style="Error.TLabel" if error else "Muted.TLabel")

    def _show(self, tab: str, text: str, *, select: bool = True) -> None:
        output = self.panels[tab]
        output.configure(state="normal")
        output.delete("1.0", tk.END)
        output.insert("1.0", text)
        output.configure(state="disabled")
        if select:
            self.notebook.select(output.master)

    def _update_controls(self) -> None:
        working = self.operation is not None
        for control in (*self.input_widgets, self.check_button, self.generate_button):
            control.state(["disabled" if working else "!disabled"])
        self.save_button.state(["disabled" if working or self.result is None else "!disabled"])
        current = self.result is not None and self._matches(self.result_key)
        self.practice_button.state(["disabled" if working or not current else "!disabled"])
        if self.result is not None:
            stage = self.result.stage.describe()
            self.practice_tip.set(
                f"演习前，将游戏停在 {stage} 的「开始演习」编队页。" if current else
                f"上份草稿（{stage}）仍可另存。关卡或资料已更改，请重新生成后再演习。"
            )
        can_stop = self.stop_event is not None and not self.stop_event.is_set()
        self.stop_button.state(["!disabled" if can_stop else "disabled"])

    def _start(self, *, generate: bool = True) -> None:
        if self.operation is not None:
            return
        stage = self.stage.get().strip()
        if not stage:
            self._set_status("请输入关卡代号，例如 1-7。", error=True)
            return
        api_key = None
        if generate:
            api_key = self.api_key.get().strip() or deepseek_api_key_from_env()
            if not api_key:
                self._set_status("请填写 DeepSeek API Key。", error=True)
                return

        try:
            key = self._context_key()
        except OSError as exc:
            self._set_status(f"无法读取 BOX 或关卡资料文件。{exc}", error=True)
            return
        checked = None
        if generate and self.prepared and self.prepared[0] == key and self.prepared[1].reference_jobs:
            checked = self.prepared[1]
        if api_key:
            self.api_key.set("")
        self.operation = "generate" if generate else "check"
        if checked is None:
            self.prepared = None
            self._set_reference_jobs({}, empty_text="正在查找同关卡的完整参考作业…")
            self._show("context", "正在读取 BOX，查找关卡资料和参考作业…")
            self._set_status("正在准备生成资料…")
        self._update_controls()
        Thread(target=self._prepare, args=(key, checked, api_key), daemon=True).start()
        self.window.after(100, self._receive)

    def _prepare(self, key: ContextKey, checked: GenerationContext | None, api_key: str | None) -> None:
        try:
            from .generate import generate_from_context
            from .generation_context import build_context
            from .maa import resolve_maa_dir

            stage, difficulty, box_path, _, stage_file, _ = key
            context = checked or build_context(
                stage, box_path, table_path=self.table_path, stages_path=self.stages_path,
                maa_dir=resolve_maa_dir(ROOT, None), difficulty=difficulty, stage_file=stage_file,
            )
            self.events.put(("context", (key, context)))
            if api_key is not None:
                self.events.put(("draft", generate_from_context(
                    context, base_url=DEEPSEEK_API_BASE, model=DEEPSEEK_MODEL, api_key=api_key,
                )))
        except Exception as exc:
            message = str(exc)
            if api_key is not None:
                message = message.replace(api_key, "[已隐藏]")
            self.events.put(("error", message))

    def _receive(self) -> None:
        from .draft_preview import format_context, format_draft, format_practice

        try:
            event, value = self.events.get_nowait()
        except Empty:
            self.window.after(100, self._receive)
            return

        if event == "context":
            self.prepared = value
            _, context = self.prepared
            self._set_reference_jobs(context.reference_jobs)
            self._show("context", format_context(context))
            if self.operation == "generate":
                self._set_status("生成资料已就绪，正在等待 DeepSeek 返回…")
                self.window.after(100, self._receive)
                return
            self._set_status("资料检查完成。填写 DeepSeek API Key 即可开始生成。")
        elif event == "draft":
            self.result = value
            self.result_key = self.prepared[0]
            self._show("json", json.dumps(self.result.job.to_dict(), ensure_ascii=False, indent=2), select=False)
            self._show("practice", "", select=False)
            self._show("draft", format_draft(self.result))
            self.practice_label.grid()
            self._set_status("作业草稿已通过静态校验，待演习验证。")
        elif event == "practice":
            self._show("practice", format_practice(value))
            if value.get("report_error"):
                self._set_status("演习已返回，结果报告写入失败。", error=True)
            else:
                self._set_status("请在演习结果页核对战果和报告。")
        else:
            label = {"check": "资料检查", "generate": "生成", "practice": "演习"}[self.operation]
            tab = "practice" if self.operation == "practice" else "context"
            if tab == "context" and self.prepared is None:
                self._set_reference_jobs({})
            previous = self.panels[tab].get("1.0", tk.END).strip() if self.operation == "generate" else ""
            error = f"{label}失败。{value}"
            self._show(tab, f"{error}\n\n{previous}".strip())
            kept = "上一次的草稿仍可预览和保存。" if self.operation == "generate" and self.result else ""
            self._set_status(f"{label}失败，请查看详情。{kept}", error=True)

        self.operation = None
        self.stop_event = None
        self._inputs_changed()

    def _practice(self) -> None:
        if self.operation is not None or self.result is None:
            return
        if not self._matches(self.result_key):
            self._inputs_changed()
            self._set_status("关卡或资料已更改，请重新生成后再演习。", error=True)
            return
        stage = self.result.stage.describe()
        if not messagebox.askokcancel(
            "开始 MAA 演习",
            f"目标关卡  {stage}\n\n请确认游戏已停在该关卡的「开始演习」编队页。",
            parent=self.window,
        ):
            return
        self.operation = "practice"
        self.stop_event = Event()
        self._show("practice", f"正在将 {stage} 的草稿交给 MAA 演习…")
        self._set_status("正在启动演习…")
        self._update_controls()
        Thread(target=self._run_practice, args=(self.result, self.stop_event), daemon=True).start()
        self.window.after(100, self._receive)

    def _run_practice(self, result: GeneratedJob, stop_event: Event) -> None:
        if not MAA_RUN_LOCK.acquire(blocking=False):
            self.events.put(("error", "另一个窗口正在使用 MAA。"))
            return
        try:
            from .maa import resolve_maa_dir
            from .practice import run_generated_practice

            report = run_generated_practice(result, self.runtime, resolve_maa_dir(ROOT, None), stop_event, root=ROOT)
        except Exception as exc:
            self.events.put(("error", str(exc)))
        else:
            self.events.put(("practice", report))
        finally:
            MAA_RUN_LOCK.release()

    def _stop(self) -> None:
        if self.stop_event is not None:
            self.stop_event.set()
            self._update_controls()
            self._set_status("正在请求停止 MAA。游戏中已开始的战斗可能继续。")

    def _save(self) -> None:
        if self.result is None:
            return
        stage = re.sub(r"[^\w-]+", "-", self.result.job.stage_name)
        output = filedialog.asksaveasfilename(
            parent=self.window, title="保存 AI 作业", initialdir=self.runtime, initialfile=f"{stage}-ai.json",
            defaultextension=".json", filetypes=(("JSON 文件", "*.json"),), confirmoverwrite=False,
        )
        if not output:
            return
        try:
            from .generate import save_generated

            save_generated(self.result, Path(output))
        except FileExistsError:
            self._set_status("文件已存在，请用另一个文件名。", error=True)
        except (OSError, RuntimeError, ValueError) as exc:
            self._set_status(f"保存失败。{exc}", error=True)
        else:
            self._set_status(f"已保存作业到 {output}。")

    def _close(self) -> None:
        self.api_key.set("")
        if self.app is not None:
            self.app.show("jobs")
        else:
            self.pack_forget()


# 旧名字兼容。
GenerateWindow = GeneratePage
