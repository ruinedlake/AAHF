"""在桌面同步和浏览干员练度，按当前快照查找并执行作业。"""

from __future__ import annotations

import ctypes
import json
import re
import sys
import tkinter as tk
import webbrowser
from datetime import datetime
from http.client import HTTPException
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event, Lock, Thread
from tkinter import filedialog, font as tkfont, ttk
from uuid import uuid4

from .box import save_box, save_json
from .candidates import Candidate
from .operators import load_table
from .plan import JobSearch, download_job, search_jobs
from .roster import module_requirement
from .stages import Stage
from .yituliu import fetch_yituliu_box

ROOT = Path(__file__).resolve().parent.parent
RUNTIME = ROOT / ".runtime"
STAGES = ROOT / "data" / "stages.json"
TABLE = ROOT / "data" / "operators.json"
MAA_RUN_LOCK = Lock()

# 蓝白主题：浅蓝灰背景、白色卡片、深蓝强调色。
BG = "#EDF2F7"
CARD = "#FFFFFF"
TEXT = "#172842"
MUTED = "#4C6076"
ACCENT = "#1958AD"
ACCENT_DARK = "#154A92"
ACCENT_SOFT = "#6F9FD8"
SIDEBAR = "#FFFFFF"
SIDEBAR_TEXT = "#172842"
SIDEBAR_MUTED = "#536982"
BORDER = "#D8E3EF"
FIELD = "#F8FBFF"
CONTROL = "#E8F0FA"
FONT = "Microsoft YaHei UI"
BODY_SIZE = 11
MIN_WINDOW_SIZE = (1200, 860)
PAGE_PADDING = (28, 22)
CARD_PADDING = (20, 16)


def _enable_dpi() -> None:
    """让 Tk 在 125% / 150% 缩放下保持清晰。"""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:  # noqa: BLE001
            pass


def apply_theme(root: tk.Misc) -> None:
    body_font = (FONT, BODY_SIZE)
    text_font = tkfont.nametofont("TkTextFont", root=root)
    text_font.configure(family=FONT, size=BODY_SIZE)
    tkfont.nametofont("TkDefaultFont", root=root).configure(family=FONT, size=BODY_SIZE)

    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("TFrame", background=BG)
    style.configure("Page.TFrame", background=BG)
    style.configure("Surface.TFrame", background=CARD)
    style.configure("TLabel", background=BG, foreground=TEXT, font=body_font)
    style.configure("PageTitle.TLabel", font=(FONT, 20, "bold"))
    style.configure("Muted.TLabel", background=BG, foreground=MUTED)
    style.configure("Error.TLabel", background=BG, foreground="#9F2E30")
    style.configure("Surface.TLabel", background=CARD)
    style.configure("SurfaceMuted.TLabel", background=CARD, foreground=MUTED)
    style.configure("Section.TLabel", background=CARD, font=(FONT, 12, "bold"))
    style.configure("Oper.TLabel", background=CARD, font=(FONT, 19, "bold"))
    style.configure("TEntry", fieldbackground=FIELD, foreground=TEXT, insertcolor=TEXT,
                    padding=(12, 9), bordercolor=BORDER, lightcolor=FIELD, darkcolor=FIELD)
    style.map("TEntry", bordercolor=[("focus", ACCENT_SOFT)])
    style.configure("TCombobox", fieldbackground=FIELD, background=CONTROL, foreground=TEXT,
                    arrowcolor=MUTED, padding=(10, 8), bordercolor=BORDER, lightcolor=FIELD, darkcolor=FIELD)
    style.map("TCombobox", fieldbackground=[("readonly", FIELD)], bordercolor=[("focus", ACCENT_SOFT)])
    style.configure("TCheckbutton", font=body_font, foreground=TEXT, background=CARD, padding=(6, 6))
    style.configure("TButton", font=body_font, width=0, padding=(15, 9), foreground=TEXT,
                    background=CONTROL, bordercolor=BORDER, lightcolor=CONTROL, darkcolor=CONTROL)
    style.map("TButton", background=[("active", "#DBE7F6")], bordercolor=[("focus", ACCENT_SOFT)])
    style.configure("Primary.TButton", background=ACCENT, foreground="#FFFFFF", padding=(18, 9),
                    bordercolor=ACCENT, lightcolor=ACCENT, darkcolor=ACCENT)
    style.map("Primary.TButton", background=[("disabled", "#8FA6C4"), ("active", ACCENT_DARK)])
    style.configure("Treeview", background=CARD, fieldbackground=CARD, foreground=TEXT,
                    bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER, font=body_font,
                    rowheight=max(44, text_font.metrics("linespace") + 18))
    style.configure("Treeview.Heading", background=CONTROL, foreground=TEXT, relief="flat",
                    bordercolor=BORDER, lightcolor=CONTROL, darkcolor=CONTROL,
                    font=(FONT, BODY_SIZE, "bold"), padding=(9, 9))
    style.map("Treeview", background=[("selected", "#D9E9FF")], foreground=[("selected", "#143D6B")])
    style.configure("TNotebook", background=BG, bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER)
    style.configure("TNotebook.Tab", background=CONTROL, foreground=MUTED, bordercolor=BORDER,
                    lightcolor=CONTROL, darkcolor=CONTROL, padding=(16, 10), font=body_font)
    style.map("TNotebook.Tab", background=[("selected", CARD)], foreground=[("selected", ACCENT_DARK)],
              padding=[("selected", (16, 10))], expand=[("selected", (0, 0, 0, 0))])
    style.configure("Vertical.TScrollbar", background="#C2D1E2", troughcolor=FIELD,
                    bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER,
                    arrowcolor=MUTED, arrowsize=13)


def wrapping_label(parent: tk.Misc, **options) -> ttk.Label:
    label = ttk.Label(parent, anchor="w", justify="left", wraplength=420, **options)

    def resize(event: tk.Event) -> None:
        width = event.width - 2
        if width > 0 and width != int(label.cget("wraplength")):
            label.configure(wraplength=width)

    label.bind("<Configure>", resize, add="+")
    return label


def _pack_scrollable(widget: ttk.Treeview | tk.Text) -> None:
    scroll = ttk.Scrollbar(widget.master, orient="vertical", command=widget.yview)
    widget.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    widget.pack(side="left", fill="both", expand=True)


def reading_panel(parent: tk.Misc, *, background: str = CARD, state: str = "disabled") -> tk.Text:
    text = tk.Text(
        parent, width=1, height=1, background=background, foreground=TEXT,
        relief="flat", highlightthickness=0, font=(FONT, BODY_SIZE), wrap="word",
        padx=18, pady=14, spacing1=3, spacing2=4, spacing3=4, state=state,
    )
    _pack_scrollable(text)
    return text


def _number(value) -> str:
    return str(value) if type(value) is int else "—"


def _requirement_text(requirements: dict | None) -> str:
    if not requirements:
        return "无要求"
    fields = (("精", requirements.get("elite")), ("Lv", requirements.get("level")),
              ("技能", requirements.get("skill_level")),
              ("潜", requirements.get("potential", requirements.get("potentiality"))))
    parts = [f"{label}{value}" for label, value in fields if value not in (None, -1)]
    if required := module_requirement(requirements):
        branch, minimum = required
        parts.insert(0, f"{branch} 模组 ≥{minimum}级")
    elif requirements.get("module") == 0:
        parts.append("不带模组")
    elif requirements.get("module") not in (None, -1):
        parts.append("模组分支待核对")
    return " ".join(parts) or "无要求"


def _elite(value) -> str:
    return ("精零", "精一", "精二")[value] if type(value) is int and 0 <= value <= 2 else "—"


def _sort_key(row: dict) -> tuple[int, int, str]:
    elite, level = row.get("elite"), row.get("level")
    return (-(elite if type(elite) is int else -1), -(level if type(level) is int else -1), str(row["name"]))


class RosterPage(ttk.Frame):
    def __init__(
        self, root: tk.Misc, table_path: Path, box_path: Path, *,
        fallback_box_path: Path | None = None, app: object | None = None,
    ):
        super().__init__(root, style="Page.TFrame")
        self.root = self.winfo_toplevel()
        self.app = app
        self.table_path = table_path
        self.box_path = box_path
        self.fallback_box_path = fallback_box_path
        self.active_box_path: Path | None = None
        self.snapshot: dict | None = None
        self.operators: list[dict] = []
        self.results: SimpleQueue[tuple[dict | None, str | None]] = SimpleQueue()

        self.token = tk.StringVar(self)
        self.query = tk.StringVar(self)
        self.count = tk.StringVar(self)
        self.updated = tk.StringVar(self)
        self.status = tk.StringVar(self)
        self.selected_name = tk.StringVar(self)
        self.selected_id = tk.StringVar(self)
        self.selected_stats = tk.StringVar(self)
        self._configure_style()
        self._build()
        self._load_cached()

    def _configure_style(self) -> None:
        apply_theme(self.root)

    def _build(self) -> None:
        page = ttk.Frame(self, padding=PAGE_PADDING)
        page.pack(fill="both", expand=True)

        header = ttk.Frame(page)
        header.pack(fill="x", pady=(0, 16))
        left = ttk.Frame(header)
        left.pack(side="left", fill="x", expand=True)
        ttk.Label(left, text="干员练度", style="PageTitle.TLabel").pack(anchor="w")
        ttk.Label(left, textvariable=self.updated, style="Muted.TLabel").pack(anchor="w", pady=(4, 0))
        right = ttk.Frame(header)
        right.pack(side="right")
        ttk.Button(right, text="配置向导", command=self._open_wizard).pack(side="left", padx=(0, 12))
        ttk.Button(right, text="找作业", style="Primary.TButton", command=self._open_jobs).pack(side="left", padx=(0, 12))
        self.export_button = ttk.Button(right, text="另存 JSON", command=self._export, state="disabled")
        self.export_button.pack(side="left")

        login = ttk.Frame(page, style="Surface.TFrame", padding=CARD_PADDING)
        login.pack(fill="x", pady=(0, 16))
        login.columnconfigure(1, weight=1)
        ttk.Label(login, text="一图流只读 Token", style="Surface.TLabel").grid(row=0, column=0, padx=(0, 12))
        self.token_entry = ttk.Entry(login, textvariable=self.token, show="●", width=16)
        self.token_entry.grid(row=0, column=1, sticky="ew")
        self.token_entry.bind("<Return>", self._start_fetch)
        self.fetch_button = ttk.Button(login, text="获取干员", style="Primary.TButton", command=self._start_fetch)
        self.fetch_button.grid(row=0, column=2, padx=12)
        ttk.Button(login, text="获取只读 Token", command=lambda: webbrowser.open("https://ark.yituliu.cn/account/home")).grid(row=0, column=3)
        ttk.Button(login, text="导入账号", command=lambda: webbrowser.open("https://ark.yituliu.cn/survey/operators/")).grid(row=0, column=4, padx=(10, 0))

        main = ttk.Frame(page)
        main.pack(fill="both", expand=True)
        main.rowconfigure(0, weight=1)
        main.columnconfigure(0, weight=3)
        main.columnconfigure(1, weight=2, minsize=342)

        listing = ttk.Frame(main, style="Surface.TFrame", padding=CARD_PADDING)
        listing.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        tools = ttk.Frame(listing, style="Surface.TFrame")
        tools.pack(fill="x", pady=(0, 12))
        tools.columnconfigure(3, weight=1)
        ttk.Label(tools, text="干员列表", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(tools, textvariable=self.count, style="SurfaceMuted.TLabel").grid(
            row=0, column=1, padx=(10, 16),
        )
        ttk.Label(tools, text="搜索名称或 ID", style="Surface.TLabel").grid(row=0, column=2, padx=(0, 10))
        ttk.Entry(tools, textvariable=self.query, width=10).grid(row=0, column=3, sticky="ew")

        rows = ttk.Frame(listing, style="Surface.TFrame")
        rows.pack(fill="both", expand=True)
        columns = (("name", "干员", 178), ("elite", "精英化", 92), ("level", "等级", 72),
                   ("potential", "潜能", 72), ("mainSkillLevel", "技能等级", 116))
        self.tree = ttk.Treeview(rows, show="headings", columns=[key for key, _, _ in columns],
                                 height=8, selectmode="browse")
        for key, title, width in columns:
            self.tree.heading(key, text=title, anchor="w" if key == "name" else "center",
                              command=lambda k=key: self._sort_by(k))
            self.tree.column(key, width=width, minwidth=100 if key == "name" else width, stretch=key == "name",
                             anchor="w" if key == "name" else "center")
        _pack_scrollable(self.tree)
        self.tree.tag_configure("alternate", background="#F4F7FB")
        self.tree.bind("<<TreeviewSelect>>", self._show_details)
        self.query.trace_add("write", self._refresh_list)

        details = ttk.Frame(main, style="Surface.TFrame", padding=CARD_PADDING)
        details.grid(row=0, column=1, sticky="nsew")
        details.columnconfigure(0, weight=1)
        details.rowconfigure((3, 4), weight=1, uniform="details")
        wrapping_label(details, textvariable=self.selected_name, style="Oper.TLabel").grid(
            row=0, column=0, sticky="ew",
        )
        wrapping_label(details, textvariable=self.selected_id, style="SurfaceMuted.TLabel").grid(
            row=1, column=0, sticky="ew", pady=(4, 10),
        )
        wrapping_label(details, textvariable=self.selected_stats, style="Surface.TLabel").grid(
            row=2, column=0, sticky="ew", pady=(0, 16),
        )
        self.skills = self._detail_table(details, 3, "技能专精", "技能", "专精等级")
        self.equips = self._detail_table(details, 4, "模组", "模组分支", "等级")

        self.status_label = wrapping_label(page, textvariable=self.status, style="Muted.TLabel")
        self.status_label.pack(fill="x", pady=(12, 0))

    @staticmethod
    def _detail_table(parent: ttk.Frame, row: int, title: str, label: str, value_label: str) -> ttk.Treeview:
        section = ttk.Frame(parent, style="Surface.TFrame")
        section.grid(row=row, column=0, sticky="nsew", pady=(8, 0))
        ttk.Label(section, text=title, style="Section.TLabel").pack(anchor="w", pady=(0, 8))
        panel = ttk.Frame(section, style="Surface.TFrame")
        panel.pack(fill="both", expand=True)
        table = ttk.Treeview(panel, show="headings", columns=("label", "value"), height=3, selectmode="none")
        table.heading("label", text=label, anchor="w")
        table.heading("value", text=value_label)
        table.column("label", width=150, anchor="w")
        table.column("value", width=120, stretch=False, anchor="center")
        _pack_scrollable(table)
        return table

    def _set_status(self, text: str, *, error: bool = False) -> None:
        self.status.set(text)
        self.status_label.configure(style="Error.TLabel" if error else "Muted.TLabel")

    def _load_cached(self) -> None:
        self._refresh_list()
        path = self.box_path if self.box_path.is_file() else self.fallback_box_path
        if path is None or not path.is_file():
            self._set_status("先在一图流导入目标账号，再粘贴只读 Token 获取练度。")
            self.token_entry.focus_set()
            return
        try:
            snapshot = json.loads(path.read_text(encoding="utf-8-sig"))
            self._set_snapshot(snapshot)
        except (OSError, ValueError):
            self._set_status("本地快照无法读取，请输入只读 Token 重新获取。", error=True)
            return
        self.active_box_path = path
        source = "MAA 干员快照" if snapshot["source"] == "local" else "一图流干员快照"
        if len(self.operators) >= 380:
            self._set_status(
                f"已加载{source}，但记录有 {len(self.operators)} 名，可能包含未持有干员；"
                "请在「配置向导」重新识别 BOX，否则会误判为能抄。", error=True)
        else:
            self._set_status(f"已加载{source}。")

    def _set_snapshot(self, snapshot: dict) -> None:
        if (
            not isinstance(snapshot, dict) or snapshot.get("done") is not True
            or snapshot.get("source") not in ("yituliu", "local") or not isinstance(snapshot.get("own_opers"), list)
        ):
            raise ValueError("干员快照格式无效。")
        operators = [row for row in snapshot["own_opers"]
                     if isinstance(row, dict) and row.get("own") in (True, 1)
                     and row.get("id") and row.get("name")]
        self.operators = sorted(operators, key=_sort_key)
        self.snapshot = snapshot
        timestamp = snapshot.get("syncTime")
        self.updated.set("")
        if isinstance(timestamp, str):
            try:
                self.updated.set(datetime.fromisoformat(timestamp).astimezone().strftime("获取于 %Y-%m-%d %H:%M"))
            except ValueError:
                pass
        self.export_button.state(["!disabled"])
        self._refresh_list()

    def _sort_by(self, key: str) -> None:
        if getattr(self, "sort_key", None) == key:
            self.sort_desc = not getattr(self, "sort_desc", False)
        else:
            self.sort_key = key
            self.sort_desc = False
        for column, label, _width in (("name", "干员", 0), ("elite", "精英化", 0), ("level", "等级", 0),
                                      ("potential", "潜能", 0), ("mainSkillLevel", "技能等级", 0)):
            arrow = (" ↑" if not self.sort_desc else " ↓") if column == self.sort_key else ""
            self.tree.heading(column, text=label + arrow)
        self._refresh_list()

    def _refresh_list(self, *_args) -> None:
        previous = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        query = self.query.get().strip().casefold()
        rows = [(index, row) for index, row in enumerate(self.operators)
                if not query or query in str(row["name"]).casefold() or query in str(row["id"]).casefold()]
        key = getattr(self, "sort_key", None)
        if key:
            def sort_value(item):
                value = item[1].get(key)
                if key == "name":
                    return str(value).casefold()
                return value if type(value) is int else -1

            rows.sort(key=sort_value, reverse=self.sort_desc)
        for position, (index, row) in enumerate(rows):
            values = (row["name"], _elite(row.get("elite")), _number(row.get("level")),
                      _number(row.get("potential")), _number(row.get("mainSkillLevel")))
            self.tree.insert("", "end", iid=str(index), values=values,
                             tags=("alternate",) if position % 2 else ())
        shown = len(rows)
        self.count.set(f"{shown} / {len(self.operators)} 名" if query else f"{shown} 名")
        if shown:
            selected = previous[0] if previous and self.tree.exists(previous[0]) else self.tree.get_children()[0]
            self.tree.selection_set(selected)
            self.tree.see(selected)
        self._show_details()

    def _show_details(self, _event=None) -> None:
        self.skills.delete(*self.skills.get_children())
        self.equips.delete(*self.equips.get_children())
        selection = self.tree.selection()
        if not selection:
            self.selected_name.set("无搜索结果" if self.query.get().strip() else "干员详情")
            self.selected_id.set("")
            self.selected_stats.set("")
            return
        row = self.operators[int(selection[0])]
        self.selected_name.set(str(row["name"]))
        self.selected_id.set(str(row["id"]))
        self.selected_stats.set(f"{_elite(row.get('elite'))} {_number(row.get('level'))} 级  ·  "
                                f"潜能 {_number(row.get('potential'))}  ·  技能 {_number(row.get('mainSkillLevel'))} 级")
        skills = row.get("skills")
        if isinstance(skills, list):
            for index, skill in enumerate(skills, 1):
                if isinstance(skill, dict):
                    level = skill.get("level")
                    rank = "未专精" if level == 0 else _number(level)
                    self.skills.insert("", "end", values=(f"技能 {index}", rank))
        if not self.skills.get_children():
            self.skills.insert("", "end", values=("无技能记录", "—"))

        equips = row.get("equips")
        if isinstance(equips, list):
            for equip in equips:
                if isinstance(equip, dict):
                    name = f"{equip['type']} 模组" if equip.get("type") else equip.get("id", "模组")
                    level = equip.get("level")
                    self.equips.insert("", "end", values=(name, "未开启" if level == 0 else _number(level)))
        if not self.equips.get_children():
            self.equips.insert("", "end", values=("无模组记录", "—"))

    def _start_fetch(self, _event=None) -> None:
        if self.fetch_button.instate(["disabled"]):
            return
        token = self.token.get().strip()
        if not token:
            self._set_status("请粘贴一图流个人中心生成的只读 Token。", error=True)
            self.token_entry.focus_set()
            return
        self.token.set("")
        self.fetch_button.state(["disabled"])
        self.token_entry.state(["disabled"])
        self.fetch_button.configure(text="正在获取…")
        self._set_status("正在读取一图流练度。")
        Thread(target=self._fetch, args=(token,), daemon=True).start()
        self.root.after(75, self._receive)

    def _fetch(self, token: str) -> None:
        try:
            snapshot = fetch_yituliu_box(token, load_table(self.table_path), timeout=30)
            save_box(self.box_path, snapshot)
        except (OSError, HTTPException, RuntimeError, ValueError) as exc:
            self.results.put((None, str(exc).replace(token, "[已隐藏]")))
        else:
            self.results.put((snapshot, None))

    def _receive(self) -> None:
        try:
            snapshot, error = self.results.get_nowait()
        except Empty:
            self.root.after(75, self._receive)
            return
        self.fetch_button.configure(text="获取干员")
        self.fetch_button.state(["!disabled"])
        self.token_entry.state(["!disabled"])
        if snapshot is None:
            self._set_status(f"获取失败。{error}", error=True)
            self.token_entry.focus_set()
            return
        self._set_snapshot(snapshot)
        self.active_box_path = self.box_path
        self._set_status(f"已保存 {len(self.operators)} 名干员到 {self.box_path}")

    def _open_wizard(self) -> None:
        if self.app is not None:
            self.app.show("settings")
            return
        from .setup_wizard import SetupWizard

        SetupWizard(ROOT, self.root, on_saved=self._on_setup_saved)

    def _on_setup_saved(self) -> None:
        self._set_status("连接配置已保存，可以获取干员或让 MAA 执行作业了。")

    def _open_jobs(self) -> None:
        if self.active_box_path is None or not self.active_box_path.is_file():
            self._set_status("还没有可用的练度快照，请先获取干员。", error=True)
            return
        if self.app is not None:
            self.app.show("jobs")
            return
        JobWindow(self.root, self.active_box_path, self.table_path)

    def _export(self) -> None:
        if self.snapshot is None or self.active_box_path is None:
            return
        output = filedialog.asksaveasfilename(
            parent=self.root, title="另存干员练度", defaultextension=".json",
            filetypes=[("JSON 文件", "*.json")], initialfile=self.active_box_path.name,
        )
        if not output:
            return
        try:
            save_box(Path(output), self.snapshot)
        except OSError as exc:
            self._set_status(f"另存失败。{exc}", error=True)
        else:
            self._set_status(f"已另存到 {output}")


class JobsPage(ttk.Frame):
    """按当前 box 找"能直接抄"的作业，并一键交给 MAA。"""

    def __init__(self, master: tk.Misc, box_path: Path, table_path: Path, app: object | None = None):
        super().__init__(master, style="Page.TFrame")
        self.root = self.winfo_toplevel()
        self.window = self
        self.app = app
        self.box_path = box_path
        self.table_path = table_path
        self.stage = tk.StringVar(self, value="1-7")
        self.difficulty = tk.StringVar(self, value="普通")
        self.status = tk.StringVar(self, value="输入关卡代号，搜索能直接抄的作业。")
        self.tables: dict[str, dict[int, Candidate]] = {"direct": {}, "borrow": {}, "other": {}}
        self.trees: dict[str, ttk.Treeview] = {}
        self.found: JobSearch | None = None
        self.box_version: int | None = None
        self.include_unproven = tk.BooleanVar(self, value=False)
        self.search_results: SimpleQueue = SimpleQueue()
        self.run_results: SimpleQueue = SimpleQueue()
        self.stop_event = None
        self.busy = False
        self.generator = None
        self.campaign = False
        if app is None:
            apply_theme(self.root)
        self._build()
        self.stage.trace_add("write", self._invalidate_search)
        self.difficulty.trace_add("write", self._invalidate_search)
        self.include_unproven.trace_add("write", self._invalidate_search)

    def withdraw(self) -> None:  # 兼容旧的 Toplevel 用法
        self.pack_forget()

    def deiconify(self) -> None:
        self.pack(fill="both", expand=True)

    def set_box(self, box_path: Path) -> None:
        if box_path == self.box_path and (self.found is None or self._box_is_current()):
            return
        self.box_path = box_path
        self._invalidate_search()

    def _invalidate_search(self, *_args) -> None:
        self.box_version = None
        if self.found is None:
            return
        self.found = None
        self.campaign = False
        self.run_practice.configure(text="抄这份（演习）")
        self._refresh()
        if not self.busy:
            self._set_status("条件已更新，请重新搜索作业。")

    def _box_is_current(self) -> bool:
        try:
            return self.box_version == self.box_path.stat().st_mtime_ns
        except OSError:
            return False

    def _build(self) -> None:
        page = ttk.Frame(self, padding=PAGE_PADDING)
        page.pack(fill="both", expand=True)
        page.columnconfigure(0, weight=1)
        # 候选列表和干员要求平分剩余空间，避免高缩放下只剩表头。
        page.rowconfigure((2, 5), weight=1, uniform="tables")

        header = ttk.Frame(page)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(header, text="找作业", style="PageTitle.TLabel").pack(side="left")
        ttk.Button(header, text="AI 生成作业", command=self._open_generator).pack(side="right")

        filters = ttk.Frame(page, style="Surface.TFrame", padding=CARD_PADDING)
        filters.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        filters.columnconfigure(1, weight=1)
        ttk.Label(filters, text="关卡", style="Surface.TLabel").grid(row=0, column=0, padx=(0, 12))
        entry = ttk.Entry(filters, textvariable=self.stage, width=12)
        entry.grid(row=0, column=1, sticky="ew", padx=(0, 18))
        entry.bind("<Return>", lambda _e: self._search())
        ttk.Label(filters, text="难度", style="Surface.TLabel").grid(row=0, column=2, padx=(0, 10))
        ttk.Combobox(filters, textvariable=self.difficulty, values=("普通", "突袭/磨难"),
                     width=10, state="readonly").grid(row=0, column=3, padx=(0, 14))
        ttk.Checkbutton(filters, text="包含未验证作业", variable=self.include_unproven,
                        command=self._search).grid(row=0, column=4, padx=(0, 12))
        self.search_button = ttk.Button(filters, text="搜索作业", style="Primary.TButton", command=self._search)
        self.search_button.grid(row=0, column=5)

        self.notebook = ttk.Notebook(page)
        self.notebook.grid(row=2, column=0, sticky="nsew")
        common_columns = (("id", "ID", 90), ("squad", "编队", 64), ("missing", "缺员", 64),
                          ("under", "练度", 64), ("score", "评分", 64), ("diff", "难度", 98),
                          ("likes", "赞/踩", 102))
        for key, label in (("direct", "可直接抄"), ("borrow", "借 1 人"), ("other", "练度不足")):
            if key == "borrow":
                columns = (*common_columns, ("support", "助战候选", 152), ("title", "标题", 320))
            else:
                columns = (*common_columns, ("title", "标题", 388))
            tab = ttk.Frame(self.notebook, style="Surface.TFrame", padding=(14, 12))
            self.notebook.add(tab, text=label)
            tree = ttk.Treeview(tab, show="headings", columns=[c[0] for c in columns],
                                selectmode="browse", height=4)
            for col, title, width in columns:
                anchor = "w" if col in ("support", "title") else "center"
                tree.heading(col, text=title, anchor=anchor,
                             command=lambda c=col: self._sort_jobs(c))
                tree.column(col, width=width, minwidth=120 if col == "title" else width,
                            stretch=col == "title", anchor=anchor)
            _pack_scrollable(tree)
            tree.tag_configure("alternate", background="#F4F7FB")
            tree.bind("<<TreeviewSelect>>", self._show_job_detail)
            tree.bind("<Double-1>", self._open_selected)
            self.trees[key] = tree
        self.notebook.bind("<<NotebookTabChanged>>", self._show_job_detail)

        actions = ttk.Frame(page)
        actions.grid(row=3, column=0, sticky="ew", pady=(12, 0))
        self.run_practice = ttk.Button(actions, text="抄这份（演习）", style="Primary.TButton",
                                       command=lambda: self._run(False), state="disabled")
        self.run_practice.pack(side="left")
        self.run_normal = ttk.Button(actions, text="抄这份（正式·耗理智）",
                                     command=lambda: self._run(True), state="disabled")
        self.run_normal.pack(side="left", padx=(12, 0))
        self.stop_button = ttk.Button(actions, text="停止执行", command=self._stop, state="disabled")
        self.stop_button.pack(side="right")
        self.preview_button = ttk.Button(actions, text="预览作业", command=self._preview, state="disabled")
        self.preview_button.pack(side="left", padx=(12, 0))

        self.status_label = wrapping_label(page, textvariable=self.status, style="Muted.TLabel")
        self.status_label.grid(row=4, column=0, sticky="ew", pady=(8, 8))

        self.bottom = ttk.Notebook(page)
        self.bottom.grid(row=5, column=0, sticky="nsew")
        req_tab = ttk.Frame(self.bottom, style="Surface.TFrame", padding=(14, 12))
        self.bottom.add(req_tab, text="干员要求对比")
        req_columns = (("name", "干员", 170), ("req", "作业要求", 260),
                       ("actual", "你的练度", 290), ("status", "状态", 112))
        self.req_tree = ttk.Treeview(req_tab, show="headings", columns=[c[0] for c in req_columns],
                                     height=5, selectmode="none")
        for col, title, width in req_columns:
            self.req_tree.heading(col, text=title, anchor="w" if col != "status" else "center")
            self.req_tree.column(col, width=width, minwidth=width // 2,
                                 stretch=col in ("req", "actual"), anchor="w" if col != "status" else "center")
        _pack_scrollable(self.req_tree)
        self.req_tab_frame = req_tab

        result_tab = ttk.Frame(self.bottom, style="Surface.TFrame")
        self.bottom.add(result_tab, text="执行结果")
        self.result = reading_panel(result_tab)

    def _set_status(self, text: str, *, error: bool = False) -> None:
        self.status.set(text)
        self.status_label.configure(style="Error.TLabel" if error else "Muted.TLabel")

    def generation_target(self) -> tuple[str, str]:
        stage = self.stage.get().strip()
        difficulty = "突袭/磨难" if stage.endswith("#f#") else self.difficulty.get()
        return stage, difficulty

    def _open_generator(self) -> None:
        if self.app is not None:
            self.app.show("generate")
            return
        from .gui_generate import GenerateWindow

        stage, difficulty = self.generation_target()
        if self.generator is None or not self.generator.winfo_exists():
            self.generator = GenerateWindow(self.root, stage, self.box_path, self.table_path, STAGES, RUNTIME)
        self.generator.set_target(stage, difficulty)
        self.generator.deiconify()
        self.generator.lift()

    def _search_options(self) -> tuple[str, bool, str | None]:
        difficulty = "four_star" if self.difficulty.get().startswith("突袭") else None
        return self.stage.get().strip(), not self.include_unproven.get(), difficulty

    def _search(self) -> None:
        if self.busy:
            return
        self._invalidate_search()
        options = self._search_options()
        stage = options[0]
        if not stage:
            self._set_status("先填关卡代号，例如 1-7。", error=True)
            return
        self.busy = True
        self._update_buttons()
        self._set_status("正在查询作业站…")
        Thread(target=self._do_search, args=options, daemon=True).start()
        self.window.after(100, self._receive_search)

    def _do_search(self, stage: str, proven: bool = True, difficulty: str | None = None) -> None:
        from .stage_update import looks_like_new_stage, update_stages

        box = self.box_path
        options = (stage, proven, difficulty)

        def query() -> JobSearch:
            return search_jobs(stage, box, table_path=self.table_path, stages_path=STAGES,
                               proven=proven, difficulty=difficulty)

        try:
            version = box.stat().st_mtime_ns
            try:
                found = query()
            except ValueError as exc:
                if "找不到关卡" not in str(exc) or not looks_like_new_stage(stage):
                    raise
                update_stages(STAGES)
                found = query()
        except Exception as exc:  # 网络与格式错误都交给界面显示。
            self.search_results.put((options, box, None, None, str(exc)))
        else:
            self.search_results.put((options, box, version, found, None))

    def _receive_search(self) -> None:
        try:
            options, box, version, found, error = self.search_results.get_nowait()
        except Empty:
            self.window.after(100, self._receive_search)
            return
        self.busy = False
        self._update_buttons()
        if found is None:
            self._invalidate_search()
            self._set_status(f"搜索失败。{error}", error=True)
            return
        self.box_version = version
        if options != self._search_options() or box != self.box_path or not self._box_is_current():
            self._invalidate_search()
            self._set_status("关卡、难度或 BOX 已更新，请重新搜索作业。")
            return
        self.found = found
        self.campaign = found.stage.is_campaign
        self.run_practice.configure(text="抄这份（剿灭·耗理智）" if self.campaign else "抄这份（演习）")
        self._refresh()
        if not self._selected_candidate() and found.candidates:
            self.notebook.select(next(i for i, rows in enumerate(self.tables.values()) if rows))
            self._update_buttons()
        if found.direct or found.borrowable:
            self._set_status(
                f"{found.stage.describe()}：{found.total} 份候选，"
                f"可直接抄 {len(found.direct)} 份，借 1 人可抄 {len(found.borrowable)} 份，"
                f"练度不足 / 缺多人 {len(found.others)} 份。"
            )
        elif found.closest is not None:
            close = found.closest
            self._set_status(f"{found.stage.describe()}：没有能直接抄或借 1 人补齐的作业。"
                             f"最接近 #{close.summary.id}（{close.verdict()}）。", error=True)
        else:
            self._set_status("作业站没有返回这个关卡的候选。", error=True)

    def _active_key(self) -> str:
        return tuple(self.trees)[self.notebook.index("current")]

    def _selected_candidate(self) -> Candidate | None:
        key = self._active_key()
        selection = self.trees[key].selection()
        return self.tables[key].get(int(selection[0])) if selection else None

    def _update_buttons(self) -> None:
        candidate = self._selected_candidate()
        playable = not self.busy and candidate is not None and candidate.kind != "other"
        self.search_button.state(["disabled"] if self.busy else ["!disabled"])
        self.run_practice.state(["!disabled"] if playable else ["disabled"])
        self.run_normal.state(["!disabled"] if playable and not self.campaign else ["disabled"])
        self.preview_button.state(["!disabled"] if candidate is not None else ["disabled"])

    def _show_job_detail(self, event=None) -> None:
        if event is not None and event.widget not in (self.notebook, self.trees[self._active_key()]):
            return
        self._update_buttons()
        tree = self.req_tree
        tree.delete(*tree.get_children())
        cand = self._selected_candidate()
        if cand is None:
            if not self.busy and self.found is not None and self.found.candidates:
                self._set_status("当前页签没有选中的作业。")
            return

        roster = cand.analysis.roster
        if not getattr(tree, "_tags_ready", False):
            tree.tag_configure("ok", foreground="#1F6B3A")
            tree.tag_configure("missing", foreground="#9F2E30")
            tree.tag_configure("under", foreground="#A15C00")
            tree.tag_configure("unknown", foreground=MUTED)
            tree._tags_ready = True

        for oper in cand.summary.opers:
            name = str(oper.get("name") or "")
            requirements = oper.get("requirements") or {}
            owned = roster.get(name) if roster is not None else None
            if owned is None:
                status, tag, actual = "缺员", "missing", "未持有"
            else:
                result, notes = roster.meets(name, requirements, skill=oper.get("skill", 0))
                actual = owned.describe()
                if required := module_requirement(requirements):
                    branch, _ = required
                    level = (owned.module_levels or {}).get(branch)
                    state = "未知" if level is None else ("未开启" if level == 0 else f"{level}级")
                    actual = f"{branch} 模组{state}  {actual}"
                if result is True:
                    status, tag = "可", "ok"
                elif result is False:
                    status, tag = "练度不足", "under"
                    if notes:
                        actual = f"{actual}（{ '；'.join(notes) }）"
                else:
                    status, tag = "未知", "unknown"
            tree.insert("", "end", values=(name, _requirement_text(requirements), actual, status), tags=(tag,))

        for group in cand.summary.groups:
            name = str(group.get("name") or "可选组")
            opers = group.get("opers") or []
            satisfied: list[str] = []
            unknown: list[str] = []
            underleveled: list[str] = []
            owned_names: list[str] = []
            for oper in opers:
                op_name = str(oper.get("name") or "")
                if roster is None or op_name not in roster:
                    continue
                owned_names.append(op_name)
                result, _ = roster.meets(op_name, oper.get("requirements") or {},
                                         skill=oper.get("skill", 0))
                if result is True:
                    satisfied.append(op_name)
                elif result is None:
                    unknown.append(op_name)
                else:
                    underleveled.append(op_name)
            if satisfied:
                tree.insert("", "end", values=(f"可选组：{name}", "任选其一（满足）",
                                               "、".join(satisfied), "可"), tags=("ok",))
            elif unknown:
                tree.insert("", "end", values=(f"可选组：{name}", "任选其一",
                                               "、".join(unknown), "未知"), tags=("unknown",))
            elif underleveled:
                tree.insert("", "end", values=(f"可选组：{name}", "任选其一",
                                               "、".join(underleveled), "练度不足"), tags=("under",))
            else:
                tree.insert("", "end", values=(f"可选组：{name}", "任选其一",
                                               "候选：" + "、".join(str(op.get("name") or "") for op in opers),
                                               "缺组"), tags=("missing",))

        if self.busy:
            return
        self.bottom.select(0)
        analysis = cand.analysis
        parts = [f"#{cand.summary.id}"]
        if analysis.missing:
            parts.append("缺员：" + "、".join(item.name for item in analysis.missing))
        if analysis.underleveled:
            parts.append("练度不足：" + "、".join(item for item, _ in analysis.underleveled))
        if analysis.unknown:
            parts.append("信息未知：" + "、".join(item for item, _ in analysis.unknown))
        if not cand.problems and not cand.unknown:
            parts.append(f"编队可用（{len(analysis.available)} 人）")
        if cand.kind != "other":
            if self.campaign:
                parts.append("请手动进入剿灭编队页，剿灭没有演习。")
            elif self.found.stage.difficulty == "FOUR_STAR":
                parts.append("演习请先进入突袭或磨难编队页。")
        self._set_status("　".join(parts))

    def _sort_jobs(self, key: str) -> None:
        if getattr(self, "job_sort", None) == key:
            self.job_sort_desc = not getattr(self, "job_sort_desc", False)
        else:
            self.job_sort = key
            self.job_sort_desc = False
        self._refresh()

    @staticmethod
    def _job_value(cand, key: str):
        return {
            "id": cand.summary.id,
            "squad": cand.summary.squad_size,
            "missing": cand.missing,
            "under": cand.underleveled,
            "score": cand.summary.rating_level,
            "diff": cand.difficulty_label,
            "likes": cand.summary.like,
            "support": cand.problem_names(),
            "title": cand.summary.title,
        }.get(key, "")

    def _refresh(self) -> None:
        previous = {key: tree.selection() for key, tree in self.trees.items()}
        for key, tree in self.trees.items():
            tree.delete(*tree.get_children())
            self.tables[key].clear()
        found = self.found
        if found is None:
            self.req_tree.delete(*self.req_tree.get_children())
            for index, label in enumerate(("可直接抄", "借 1 人", "练度不足 / 缺多人")):
                self.notebook.tab(index, text=label)
            self._update_buttons()
            return
        sort_key = getattr(self, "job_sort", None)
        desc = getattr(self, "job_sort_desc", False)
        for key, rows in (("direct", found.direct), ("borrow", found.borrowable),
                          ("other", found.others)):
            tree = self.trees[key]
            ordered = list(rows)
            if sort_key:
                ordered.sort(key=lambda c: self._job_value(c, sort_key), reverse=desc)
            for index, cand in enumerate(ordered):
                job_id = cand.summary.id
                self.tables[key][job_id] = cand
                values = [job_id, cand.summary.squad_size, cand.missing, cand.underleveled,
                          cand.summary.rating_level, cand.difficulty_label,
                          f"{cand.summary.like}/{cand.summary.dislike}"]
                if key == "borrow":
                    values.append(cand.problem_names())
                values.append(("【待核对】" if cand.unknown else "") + (cand.summary.title or "（无标题）"))
                tree.insert("", "end", iid=str(job_id), values=values, tags=("alternate",) if index % 2 else ())
            if ordered:
                old = previous[key]
                selected = old[0] if old and tree.exists(old[0]) else tree.get_children()[0]
                tree.selection_set(selected)
                tree.see(selected)
        self.notebook.tab(0, text=f"可直接抄（{len(found.direct)}）")
        self.notebook.tab(1, text=f"借 1 人 · 需助战（{len(found.borrowable)}）")
        self.notebook.tab(2, text=f"练度不足 / 缺多人（{len(found.others)}）")
        self._update_buttons()

    def _run(self, navigate: bool) -> None:
        if self.busy:
            return
        cand = self._selected_candidate()
        if cand is None or self.found is None:
            self._set_status("先选一份作业。", error=True)
            return
        if not self._box_is_current():
            self._invalidate_search()
            self._set_status("BOX 已更新，请重新搜索作业。", error=True)
            return
        if cand.kind == "other":
            self._set_status("这份作业缺少多个编队项，助战补不齐。请查看干员要求对比。", error=True)
            return
        if self.campaign and navigate:
            self._set_status("剿灭不支持地图自动导航。请点「抄这份（剿灭·耗理智）」从编队页开始。", error=True)
            return
        self.busy = True
        self._update_buttons()
        self.stop_event = Event()
        self.stop_button.state(["!disabled"])
        borrow = cand.borrowable
        mode = "剿灭" if self.campaign else ("正式作战，消耗理智" if navigate else "演习")
        self._set_status(f"正在执行 #{cand.summary.id}（{mode}{'，借助战' if borrow else ''}）…")
        self._show_result(self.status.get())
        Thread(target=self._do_run, args=(cand, navigate, self.stop_event, self.found.stage),
               daemon=True).start()
        self.window.after(200, self._receive_run)

    def _open_selected(self, event=None) -> None:
        if event is not None:
            tree = self.trees[self._active_key()]
            if event.widget is not tree or tree.identify_region(event.x, event.y) != "cell":
                return
            item = tree.identify_row(event.y)
            if not item:
                return
            tree.selection_set(item)
        if self._active_key() == "other" or self.campaign:
            self._preview()
        else:
            self._run(False)

    def _preview(self) -> None:
        cand = self._selected_candidate()
        if cand is not None:
            JobPreview(self.root, cand)

    def _stop(self) -> None:
        if self.stop_event is not None and not self.stop_event.is_set():
            self.stop_event.set()
            self.stop_button.state(["disabled"])
            self._set_status("正在停止执行…（游戏里的战斗会继续进行，需要自己退出）")

    def _do_run(self, cand: Candidate, navigate: bool, stop_event: Event, stage: Stage) -> None:
        if not MAA_RUN_LOCK.acquire(blocking=False):
            self.run_results.put((None, "另一个窗口正在使用 MAA。"))
            return
        try:
            from .maa import resolve_maa_dir
            from .maa_run import run_copilot

            detail = download_job(cand, stage)
            path = RUNTIME / "auto" / f"{stage.stage_id}-{detail.id}-{uuid4().hex[:10]}.json"
            save_json(path, detail.content)
            report = run_copilot(
                path, resolve_maa_dir(ROOT, None), RUNTIME / "maa", 900,
                navigate=navigate, stop_event=stop_event,
                support_unit_usage=1 if cand.borrowable else 0, root=ROOT,
                force_raid=stage.difficulty == "FOUR_STAR",
            )
        except Exception as exc:  # noqa: BLE001
            self.run_results.put((None, str(exc)))
        else:
            self.run_results.put((report, None))
        finally:
            MAA_RUN_LOCK.release()

    def _show_result(self, text: str) -> None:
        self.bottom.select(1)
        self.result.configure(state="normal")
        self.result.delete("1.0", "end")
        self.result.insert("1.0", text)
        self.result.configure(state="disabled")

    def _receive_run(self) -> None:
        try:
            report, error = self.run_results.get_nowait()
        except Empty:
            self.window.after(200, self._receive_run)
            return
        self.busy = False
        self.stop_button.state(["disabled"])
        self.stop_event = None
        self._update_buttons()
        if report is None:
            self._set_status(f"执行失败。{error}", error=True)
            self._show_result(self.status.get())
            return
        self._show_result(json.dumps(report, ensure_ascii=False, indent=2))
        if report.get("error_hint"):
            self._set_status(f"执行失败。{report['error']}　提示：{report['error_hint']}", error=True)
            return
        outcome = {"cleared": "三星通关", "defeated": "未三星", "not_three": "不是三星"}.get(
            report.get("outcome"), "战果未知")
        status = {"completed": "执行完成", "failed": "执行失败", "timeout": "等待超时",
                  "stopped": "已停止"}.get(report.get("maa_status"), report.get("maa_status"))
        stars = report.get("stars")
        evidence = report.get("star_evidence") or {}
        source = report.get("star_source")
        if source == "StageDrops":
            source_text = "（结算回调）"
        elif source == "screenshot":
            source_text = "（截图识别）"
        elif source == "log" and evidence:
            source_text = f"（日志模板 {evidence.get('template')}，得分 {evidence.get('score')}）"
        else:
            source_text = ""
        self._set_status(
            f"MAA {status}：{outcome}"
            + (f"，{stars} 星" if stars and report.get("outcome") != "cleared" else "")
            + source_text
            + f"，动作 {len(report.get('actions') or [])} 步，耗时 {report.get('elapsed_seconds', '?')} 秒"
        )


class JobPreview(tk.Toplevel):
    """只读预览：不管这份作业能不能抄，都可以看完整编队和动作。"""

    def __init__(self, master: tk.Misc, cand) -> None:
        super().__init__(master)
        self.cand = cand
        summary = cand.summary
        self.title(f"作业预览 · #{summary.id}")
        self.geometry("880x680")
        self.minsize(720, 520)
        self.configure(background=BG)
        page = ttk.Frame(self, padding=PAGE_PADDING)
        page.pack(fill="both", expand=True)

        footer = ttk.Frame(page)
        footer.pack(side="bottom", fill="x", pady=(14, 0))
        ttk.Button(footer, text="关闭", command=self.destroy).pack(side="right")

        body = ttk.Frame(page, style="Surface.TFrame")
        body.pack(fill="both", expand=True)
        text = reading_panel(body, state="normal")
        text.tag_configure("title", font=(FONT, 20, "bold"), spacing3=8)
        text.tag_configure("meta", foreground=MUTED, spacing3=14)
        text.tag_configure("section", font=(FONT, 12, "bold"), spacing1=10, spacing3=6)
        text.insert("end", f"#{summary.id}　{summary.title or '（无标题）'}\n", "title")
        text.insert(
            "end",
            f"关卡 {summary.stage_name or '未知'}　难度 {cand.difficulty_label}　"
            f"评分 {summary.rating_level}　赞/踩 {summary.like}/{summary.dislike}　"
            f"作者 {summary.uploader or '未知'}\n",
            "meta",
        )

        lines = []
        if summary.opers:
            lines.append("【必选干员】")
            for oper in summary.opers:
                lines.append(
                    f"  {oper.get('name', '')}　技能{oper.get('skill', 0)}　"
                    f"{_requirement_text(oper.get('requirements'))}"
                )
        if summary.groups:
            lines.append("【可选组】")
            for group in summary.groups:
                names = "、".join(f"{op.get('name', '')}（{_requirement_text(op.get('requirements'))}）"
                                 for op in group.get("opers") or [])
                lines.append(f"  {group.get('name', '')}：{names}")
        actions = summary.content.get("actions") or []
        lines.append(f"【动作】共 {len(actions)} 步" if actions else "【动作】列表中没有动作明细，请查看完整作业 JSON。")
        for index, action in enumerate(actions, 1):
            kind = action.get("type") or "Deploy"
            name = action.get("name") or ""
            location = action.get("location")
            conditions = []
            for key, label in (("kills", "击杀"), ("costs", "费用"), ("cost_changes", "费用变化"),
                               ("elapsed_time", "计时")):
                if action.get(key) not in (None, 0):
                    conditions.append(f"{label} {action[key]}")
            lines.append(
                f"  {index:>2}. {kind} {name}"
                + (f" @{location}" if location else "")
                + (f"　（{'，'.join(conditions)}）" if conditions else "")
                + (f"　{action.get('doc')}" if action.get("doc") else "")
            )
        doc = summary.content.get("doc") or {}
        if doc.get("details"):
            lines.append("【说明】")
            lines.append(str(doc["details"]))
        for line in lines:
            text.insert("end", line + "\n", "section" if line.startswith("【") else ())
        text.configure(state="disabled")


class SettingsPage(ttk.Frame):
    """连接设置：自动检测 MAA / 模拟器，测试并保存。"""

    def __init__(self, master: tk.Misc, root_path: Path, app: object | None = None):
        super().__init__(master, style="Page.TFrame")
        self.root = self.winfo_toplevel()
        self.root_path = root_path
        self.app = app
        from .setup_wizard import CONNECTIONS, TOUCH_MODES, detect_environment, load_config

        config = load_config(root_path)
        detected = detect_environment(root_path)
        adb = config.get("adb") or detected["adb"] or ""
        address = config.get("address") or detected["address"] or ""
        if not address and adb and "MuMu" in adb:
            address = "127.0.0.1:16384"
        self.values = {
            "maa_dir": tk.StringVar(self, value=str(config.get("maa_dir") or detected["maa_dir"] or "")),
            "adb": tk.StringVar(self, value=adb),
            "address": tk.StringVar(self, value=address),
            "connection": tk.StringVar(self, value=config.get("connection") or "MuMuEmulator12"),
            "touch": tk.StringVar(self, value=config.get("touch") or "MaaTouch"),
        }
        self.status = tk.StringVar(self, value="；".join(detected["notes"]) or "点「测试连接」验证配置。")
        self.connections = CONNECTIONS
        self.touch_modes = TOUCH_MODES
        self.queue: SimpleQueue = SimpleQueue()
        self.preview = None
        self.test_button = None
        self._build()
        self.after(150, self._poll)

    def _build(self) -> None:
        page = ttk.Frame(self, padding=PAGE_PADDING)
        page.pack(fill="both", expand=True)

        header = ttk.Frame(page)
        header.pack(fill="x", pady=(0, 16))
        ttk.Label(header, text="设置", style="PageTitle.TLabel").pack(anchor="w")
        ttk.Label(header, text="连接 MAA 与模拟器", style="Muted.TLabel").pack(anchor="w", pady=(4, 0))

        card = ttk.Frame(page, style="Surface.TFrame", padding=CARD_PADDING)
        card.pack(fill="x")
        card.columnconfigure(1, weight=1)

        rows = (("MAA 目录", "maa_dir", True), ("ADB 路径", "adb", True), ("连接地址", "address", False))
        for row, (label, key, browse) in enumerate(rows):
            ttk.Label(card, text=label, style="Surface.TLabel").grid(
                row=row, column=0, sticky="w", padx=(0, 16), pady=(0, 12),
            )
            ttk.Entry(card, textvariable=self.values[key], width=36).grid(
                row=row, column=1, sticky="ew", pady=(0, 12), padx=(0, 12),
            )
            if browse:
                ttk.Button(card, text="浏览…", command=lambda k=key: self._browse(k)).grid(
                    row=row, column=2, sticky="ew", pady=(0, 12),
                )
        ttk.Label(card, text="连接配置", style="Surface.TLabel").grid(
            row=3, column=0, sticky="w", padx=(0, 16), pady=(0, 12),
        )
        ttk.Combobox(card, textvariable=self.values["connection"], values=self.connections,
                     width=24, state="readonly").grid(row=3, column=1, sticky="w", pady=(0, 12))
        ttk.Label(card, text="触控模式", style="Surface.TLabel").grid(row=4, column=0, sticky="w", padx=(0, 16))
        ttk.Combobox(card, textvariable=self.values["touch"], values=self.touch_modes,
                     width=24, state="readonly").grid(row=4, column=1, sticky="w")

        actions = ttk.Frame(card, style="Surface.TFrame")
        actions.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(18, 0))
        ttk.Button(actions, text="自动检测", command=self._detect).pack(side="left")
        self.test_button = ttk.Button(actions, text="测试连接", style="Primary.TButton", command=self._test)
        self.test_button.pack(side="left", padx=12)
        ttk.Button(actions, text="保存设置", command=self._save).pack(side="left")
        ttk.Button(actions, text="更新关卡索引", command=self._update_stages).pack(side="right")

        wrapping_label(page, textvariable=self.status, style="Muted.TLabel").pack(fill="x", pady=(16, 8))
        wrapping_label(
            page,
            text="测试连接前请关闭 MAA 窗口，避免两个程序抢同一个模拟器。\n"
                 "配置保存在 config/maa.local.json，只在本机生效。",
            style="Muted.TLabel",
        ).pack(fill="x", pady=(0, 8))
        self.preview_label = ttk.Label(page)
        self.preview_label.pack(anchor="w")

    def _browse(self, key: str) -> None:
        if key == "maa_dir":
            chosen = filedialog.askdirectory(parent=self, title="选择包含 MAA.exe 的目录")
        else:
            chosen = filedialog.askopenfilename(parent=self, title="选择 adb.exe",
                                                filetypes=[("adb", "adb.exe"), ("所有文件", "*.*")])
        if chosen:
            self.values[key].set(chosen)

    def _detect(self) -> None:
        from .setup_wizard import detect_environment

        detected = detect_environment(self.root_path)
        if detected["maa_dir"]:
            self.values["maa_dir"].set(str(detected["maa_dir"]))
        if detected["adb"]:
            self.values["adb"].set(detected["adb"])
        if detected["address"]:
            self.values["address"].set(detected["address"])
        self.status.set("；".join(detected["notes"]) or "已填入检测结果，请点「测试连接」。")

    def _test(self) -> None:
        from .setup_wizard import _absolute, probe_connection

        values = {key: var.get().strip() for key, var in self.values.items()}
        missing = [label for label, key in (("MAA 目录", "maa_dir"), ("ADB 路径", "adb"), ("连接地址", "address"))
                   if not values[key]]
        if missing:
            self.status.set("还缺：" + "、".join(missing))
            return
        maa_dir = _absolute(self.root_path, values["maa_dir"])
        if not (maa_dir / "MaaCore.dll").is_file():
            self.status.set("MAA 目录里没有 MaaCore.dll，请选包含 MAA.exe 的那一级。")
            return
        self.test_button.state(["disabled"])
        self.preview_label.configure(image="", text="")
        self.preview = None
        self.status.set("正在连接模拟器…（请先关闭 MAA 窗口）")

        def work() -> None:
            if not MAA_RUN_LOCK.acquire(blocking=False):
                self.queue.put((False, "MAA 正在执行作业，请结束后再测试连接。", None))
                return
            try:
                self.queue.put(probe_connection(
                    self.root_path, maa_dir, values["adb"], values["address"],
                    values["connection"], values["touch"],
                ))
            except Exception as exc:
                self.queue.put((False, f"测试连接失败。{exc}", None))
            finally:
                MAA_RUN_LOCK.release()

        Thread(target=work, daemon=True).start()

    def _update_stages(self) -> None:
        from .stage_update import update_stages

        self.status.set("正在下载关卡表并重建索引…")
        out = STAGES

        def work() -> None:
            try:
                count = update_stages(out)
            except Exception as exc:  # noqa: BLE001
                self.queue.put((False, f"更新关卡索引失败：{exc}", None))
            else:
                self.queue.put((False, f"关卡索引已更新：{count} 关。", None))

        Thread(target=work, daemon=True).start()

    def _poll(self) -> None:
        try:
            ok, message, png = self.queue.get_nowait()
        except Empty:
            self.after(150, self._poll)
            return
        self.test_button.state(["!disabled"])
        self.status.set(message)
        if ok and png:
            try:
                image = tk.PhotoImage(master=self, file=str(png))
                scale = max(1, (image.width() + 479) // 480, (image.height() + 189) // 190)
                self.preview = image.subsample(scale)
                self.preview_label.configure(image=self.preview, text="")
            except tk.TclError:
                self.preview_label.configure(image="", text="连接成功（截图预览不可用）")
        self.after(150, self._poll)

    def _save(self) -> None:
        from .setup_wizard import _absolute, save_config

        values = {key: var.get().strip() for key, var in self.values.items()}
        if not values["maa_dir"] or not (_absolute(self.root_path, values["maa_dir"]) / "MaaCore.dll").is_file():
            self.status.set("MAA 目录无效：里面需要 MaaCore.dll。")
            return
        if not values["adb"] or not values["address"]:
            self.status.set("ADB 路径和连接地址都不能为空。")
            return
        try:
            path = save_config(self.root_path, values)
        except OSError as exc:
            self.status.set(f"保存失败：{exc}")
            return
        self.status.set(f"已保存到 {path}。")
        if hasattr(self.app, "on_config_saved"):
            self.app.on_config_saved()


class App:
    """单窗口外壳：浅色侧栏 + 内容区 + 底部状态栏。"""

    def __init__(self, table_path: Path, box_path: Path, *, fallback_box_path: Path | None = None):
        _enable_dpi()
        self.table_path = table_path
        self.box_path = box_path
        self.root = tk.Tk()
        self.root.title("明日方舟 · 作业助手")
        self.root.configure(background=BG)
        self.root.minsize(*MIN_WINDOW_SIZE)
        geometry = self._load_geometry() or "1360x920"
        self.root.geometry(geometry)
        try:
            scale = self.root.winfo_fpixels("1i") / 72.0
            if scale > 1:
                self.root.tk.call("tk", "scaling", scale)
        except tk.TclError:
            pass
        apply_theme(self.root)
        self.pages: dict[str, ttk.Frame] = {}
        self.nav_buttons: dict[str, tk.Button] = {}
        self.active = ""
        self._build_shell()
        self.roster = RosterPage(self.host, table_path, box_path,
                                 fallback_box_path=fallback_box_path, app=self)
        self.pages["roster"] = self.roster
        self.show("roster")
        for index, name in enumerate(("roster", "jobs", "generate", "settings"), 1):
            self.root.bind(f"<Control-Key-{index}>", lambda _e, n=name: self.show(n))
        self.root.protocol("WM_DELETE_WINDOW", self._close)

    def _build_shell(self) -> None:
        sidebar = tk.Frame(self.root, bg=SIDEBAR, width=210,
                           highlightbackground=BORDER, highlightthickness=1)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        tk.Label(sidebar, text="明日方舟", bg=SIDEBAR, fg=ACCENT,
                 font=(FONT, 20, "bold"), anchor="w").pack(fill="x", padx=22, pady=(25, 0))
        tk.Label(sidebar, text="作业助手", bg=SIDEBAR, fg=SIDEBAR_MUTED,
                 font=(FONT, 10), anchor="w").pack(fill="x", padx=22, pady=(4, 0))
        tk.Frame(sidebar, bg=BORDER, height=1).pack(fill="x", padx=20, pady=(18, 14))

        for key, label in (("roster", "干员"), ("jobs", "找作业"), ("generate", "AI 生成"), ("settings", "设置")):
            button = tk.Button(
                sidebar, text=label, anchor="w", relief="flat", bd=0,
                bg=SIDEBAR, fg=SIDEBAR_TEXT, activebackground="#E3EEFB",
                activeforeground=ACCENT, font=(FONT, BODY_SIZE), padx=14, pady=12,
                cursor="hand2", command=lambda n=key: self.show(n),
            )
            button.pack(fill="x", padx=14, pady=(0, 5))
            self.nav_buttons[key] = button
        tk.Label(sidebar, text="v0.6", bg=SIDEBAR, fg=SIDEBAR_MUTED,
                 font=(FONT, 10), anchor="w").pack(side="bottom", fill="x", padx=22, pady=16)

        right = ttk.Frame(self.root, style="Page.TFrame")
        right.pack(side="left", fill="both", expand=True)
        bar = ttk.Frame(right, style="Surface.TFrame", padding=(20, 9))
        bar.pack(side="bottom", fill="x")
        bar.columnconfigure(0, weight=1)
        self.host = ttk.Frame(right, style="Page.TFrame")
        self.host.pack(fill="both", expand=True)
        self.connection = tk.StringVar(self.root)
        wrapping_label(bar, textvariable=self.connection, style="SurfaceMuted.TLabel").grid(
            row=0, column=0, sticky="ew", padx=(0, 16),
        )
        ttk.Label(bar, text="Ctrl+1～4 切换页面", style="SurfaceMuted.TLabel").grid(row=0, column=1, sticky="e")
        self._refresh_connection()

    def _refresh_connection(self) -> None:
        from .setup_wizard import load_config

        config = load_config(ROOT)
        if config.get("maa_dir"):
            self.connection.set(f"MAA：{config.get('maa_dir')}　·　{config.get('address') or '未填地址'}")
        else:
            self.connection.set("MAA：未配置　·　点「设置」运行配置向导")

    def on_config_saved(self) -> None:
        self._refresh_connection()

    def show(self, name: str) -> ttk.Frame | None:
        if name in ("jobs", "generate"):
            box = self.roster.active_box_path
            if box is None or not box.is_file():
                self.show("roster")
                self.roster._set_status("还没有可用的练度快照，请先获取干员。", error=True)
                return
            page = self.pages.get(name)
            if page is not None:
                page.set_box(box)
            if page is None:
                if name == "jobs":
                    page = JobsPage(self.host, box, self.table_path, app=self)
                else:
                    from .gui_generate import GeneratePage

                    page = GeneratePage(self.host, "1-7",
                                        box, self.table_path, STAGES, RUNTIME, app=self)
                self.pages[name] = page
            if name == "generate" and self.active == "jobs":
                page.set_target(*self.pages["jobs"].generation_target())
        elif name == "settings":
            page = self.pages.get("settings")
            if page is None:
                page = SettingsPage(self.host, ROOT, app=self)
                self.pages["settings"] = page
        else:
            page = self.pages.get(name)
        if page is None:
            return
        for candidate in self.pages.values():
            candidate.pack_forget()
        page.pack(fill="both", expand=True)
        self.active = name
        for key, button in self.nav_buttons.items():
            button.configure(bg="#E3EEFB" if key == name else SIDEBAR,
                             fg=ACCENT if key == name else SIDEBAR_TEXT)
        return page

    def _load_geometry(self) -> str | None:
        path = RUNTIME / "ui.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        geometry = data.get("geometry") if isinstance(data, dict) else None
        if isinstance(geometry, str):
            match = re.fullmatch(r"(\d+)x(\d+)(?:\+.*)?", geometry)
            if match and int(match.group(1)) >= MIN_WINDOW_SIZE[0] and int(match.group(2)) >= MIN_WINDOW_SIZE[1]:
                return geometry
        return None

    def _close(self) -> None:
        try:
            RUNTIME.mkdir(parents=True, exist_ok=True)
            (RUNTIME / "ui.json").write_text(
                json.dumps({"geometry": self.root.geometry()}, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
        self.root.destroy()


def run_gui(table_path: Path, box_path: Path, *, fallback_box_path: Path | None = None) -> None:
    try:
        app = App(table_path, box_path, fallback_box_path=fallback_box_path)
    except tk.TclError as exc:
        raise RuntimeError(str(exc)) from exc
    app.root.mainloop()


# 旧名字兼容：测试和外部脚本仍可 import RosterWindow / JobWindow。
RosterWindow = RosterPage
JobWindow = JobsPage
