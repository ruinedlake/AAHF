"""找作业与设置页共用的星级练度建议编辑器。"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import ttk

from .training import DEFAULTS, MAX_LEVELS, Standard, Standards, load_standards, save_standards


class TrainingDialog(tk.Toplevel):
    def __init__(self, parent: tk.Misc, root_path: Path, on_saved: Callable[[], None]):
        super().__init__(parent)
        self.withdraw()
        self.title("默认练度标准")
        self.transient(parent.winfo_toplevel())
        self.resizable(False, False)
        self.root_path = root_path
        self.on_saved = on_saved
        self.fields: dict[int, tuple[tk.StringVar, tk.StringVar, tk.StringVar]] = {}
        self.message = tk.StringVar(self)
        page = ttk.Frame(self, padding=(24, 20))
        page.pack(fill="both", expand=True)
        ttk.Label(page, text="按星级推荐练度", style="PageTitle.TLabel").pack(anchor="w")
        ttk.Label(
            page, text="作业未注明要求时使用。低于建议值仍可演习，不会因此借人。\n"
                       "作者要求和技能解锁条件优先。默认不要求专精或模组。",
            style="Muted.TLabel", justify="left",
        ).pack(anchor="w", pady=(6, 16))
        card = ttk.Frame(page, style="Surface.TFrame", padding=(14, 10))
        card.pack(fill="x")
        for col, label in enumerate(("星级", "精英阶段", "等级", "技能等级")):
            card.columnconfigure(col, weight=1)
            ttk.Label(card, text=label, style="Section.TLabel").grid(row=0, column=col, padx=10, pady=6)

        for row, stars in enumerate(DEFAULTS, 1):
            elite, level, skill = (tk.StringVar(self) for _ in range(3))
            self.fields[stars] = (elite, level, skill)
            ttk.Label(card, text=f"{stars} 星", style="Surface.TLabel").grid(row=row, column=0, padx=12)
            phases = ("精零", "精一", "精二")[:len(MAX_LEVELS[stars])]
            ttk.Combobox(card, textvariable=elite, values=phases, state="readonly", width=6).grid(
                row=row, column=1, padx=10, pady=7,
            )
            ttk.Entry(card, textvariable=level, width=6, justify="center").grid(
                row=row, column=2, padx=10, pady=7,
            )
            ttk.Combobox(card, textvariable=skill, values=tuple(range(1, 8)), width=5,
                         state="readonly", justify="center").grid(row=row, column=3, padx=10, pady=7)

        ttk.Label(page, textvariable=self.message, style="Error.TLabel", wraplength=480).pack(
            anchor="w", pady=(8, 6),
        )
        buttons = ttk.Frame(page)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="恢复默认", command=lambda: self._fill(DEFAULTS)).pack(side="left")
        ttk.Button(buttons, text="保存标准", command=self._save, style="Primary.TButton").pack(side="right")
        ttk.Button(buttons, text="取消", command=self.destroy).pack(side="right", padx=12)
        self.bind("<Escape>", lambda _event: self.destroy())
        try:
            self._fill(load_standards(root_path))
        except (OSError, ValueError):
            self._fill(DEFAULTS)
            self.message.set("无法读取本地设置，已填入默认值。保存后可重新搜索。")

        self.update_idletasks()
        owner = parent.winfo_toplevel()
        x = owner.winfo_rootx() + (owner.winfo_width() - self.winfo_reqwidth()) // 2
        y = owner.winfo_rooty() + (owner.winfo_height() - self.winfo_reqheight()) // 2
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        self.deiconify()
        self.grab_set()

    def _fill(self, standards: Standards) -> None:
        for stars, rule in standards.items():
            elite, level, skill = self.fields[stars]
            elite.set(("精零", "精一", "精二")[rule.elite])
            level.set(str(rule.level))
            skill.set(str(rule.skill_level))
        self.message.set("")

    def _save(self) -> None:
        try:
            rules = {
                stars: Standard(("精零", "精一", "精二").index(elite.get()), int(level.get()), int(skill.get()))
                for stars, (elite, level, skill) in self.fields.items()
            }
        except ValueError:
            self.message.set("请填写整数等级，并选择精英阶段和技能等级。")
            return
        try:
            save_standards(self.root_path, rules)
        except (OSError, ValueError) as exc:
            self.message.set(str(exc))
            return
        self.destroy()
        self.on_saved()
