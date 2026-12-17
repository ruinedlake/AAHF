"""配置向导：自动找 MAA / 模拟器 ADB，测试连接并写入 config/maa.local.json。"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
from pathlib import Path
from queue import Queue
from typing import Any

from .gui_tasks import run_setting_task
from .maa import run_adb

_DRIVES = ("C:", "D:", "E:")
_PROGRAM_DIRS = (r"C:\Program Files", r"C:\Program Files (x86)", r"D:\Program Files")

ADB_CANDIDATES = tuple(
    [f"{drive}\\MuMuPlayer\\nx_main\\adb.exe" for drive in _DRIVES]
    + [f"{base}\\Netease\\MuMuPlayer-12.0\\nx_main\\adb.exe" for base in _PROGRAM_DIRS]
    + [f"{base}\\Netease\\MuMuPlayer-12.0\\shell\\adb.exe" for base in _PROGRAM_DIRS]
    + [f"{drive}\\LDPlayer\\LDPlayer9\\adb.exe" for drive in _DRIVES]
    + [f"{drive}\\LDPlayer\\LDPlayer64\\adb.exe" for drive in _DRIVES]
    + [f"{base}\\Nox\\bin\\adb.exe" for base in _PROGRAM_DIRS]
    + [f"{base}\\BlueStacks_nxt\\HD-Adb.exe" for base in _PROGRAM_DIRS]
)

PORTS = (16384, 16385, 16386, 5555, 62001, 7555, 21503)

CONNECTIONS = ("MuMuEmulator12", "General", "LDPlayer", "Nox", "BlueStacks")
TOUCH_MODES = ("MaaTouch", "MiniTouch", "MuMuExtras", "Adb")


def detect_adb() -> str | None:
    for candidate in ADB_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    found = shutil.which("adb")
    return found or None


def adb_devices(adb: str, timeout: float = 8.0, *, root: Path | None = None) -> tuple[list[str], str]:
    """返回 (在线设备地址, 诊断信息)。"""
    try:
        runtime = (root or Path(__file__).resolve().parents[1]) / ".runtime"
        result = run_adb(adb, "devices", runtime=runtime, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return [], f"运行 adb 失败：{exc}"
    devices = []
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            devices.append(parts[0])
    note = result.stderr.strip() or ""
    return devices, note


def detect_address(adb: str | None, timeout: float = 8.0, *, root: Path | None = None) -> str | None:
    if adb:
        devices, _ = adb_devices(adb, timeout, root=root)
        for device in devices:
            if not device.startswith("emulator-"):
                return device
        if devices:
            return devices[0]
    for port in PORTS:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.35):
                return f"127.0.0.1:{port}"
        except OSError:
            continue
    return None


def detect_maa(root: Path) -> Path | None:
    candidates = []
    env = os.environ.get("MAA_DIR")
    if env:
        candidates.append(Path(env))
    candidates.append(Path(root) / "tools" / "MAA")
    candidates.append(Path(root) / "MAA")
    config = load_config(root).get("maa_dir")
    if isinstance(config, str) and config.strip():
        candidates.insert(0, Path(root) / config)
    for candidate in candidates:
        if (candidate / "MaaCore.dll").is_file() and (candidate / "Python" / "asst" / "asst.py").is_file():
            return candidate.resolve()
    return None


def detect_environment(root: Path) -> dict[str, Any]:
    adb = detect_adb()
    address = detect_address(adb, root=root)
    maa_dir = detect_maa(root)
    notes = []
    if maa_dir is None:
        notes.append("没有找到 MAA：请把 MAA 解压到 tools\\MAA。")
    if adb is None:
        notes.append("没有找到 adb：请手动选择模拟器目录里的 adb.exe。")
    if address is None:
        notes.append("adb 没有发现在线设备：先启动模拟器，或在 MAA 里确认端口。")
    return {"maa_dir": maa_dir, "adb": adb, "address": address, "notes": notes}


def load_config(root: Path) -> dict:
    path = Path(root) / "config" / "maa.local.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _absolute(root: Path, text: str) -> Path:
    path = Path(text).expanduser()
    return path if path.is_absolute() else Path(root) / path


def _portable_maa_dir(root: Path, maa_dir: Path) -> str:
    try:
        return _absolute(root, str(maa_dir)).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return str(maa_dir)


def save_config(root: Path, values: dict[str, str]) -> Path:
    path = Path(root) / "config" / "maa.local.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = load_config(root)
    data["maa_dir"] = _portable_maa_dir(root, Path(values["maa_dir"]))
    for key in ("adb", "address", "connection", "touch"):
        value = values.get(key)
        if value:
            data[key] = value
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def probe_connection(
    root: Path, maa_dir: Path, adb: str, address: str, connection: str, touch: str,
) -> tuple[bool, str, Path | None]:
    """真实加载 MaaCore、连接并截一张图，返回 (是否成功, 说明, 截图路径)。"""
    from . import maa

    user_dir = Path(root) / ".runtime" / "setup"
    user_dir.mkdir(parents=True, exist_ok=True)
    assistant = None
    try:
        Asst, _instance, _message, _static = maa._sdk(Path(maa_dir))
        callbacks: Queue = Queue()

        @Asst.CallBackType
        def callback(message: int, details: bytes | None, _argument: Any) -> None:
            callbacks.put((message, details))

        settings = {"TouchMode": touch}
        assistant = maa._connect(
            Asst, _instance, _static, callback, Path(maa_dir), user_dir,
            settings, {}, "Official", adb, address, connection,
        )
        raw = assistant.get_image(6 * 1024 * 1024)
        png = user_dir / "screen.png"
        png.write_bytes(raw)
        return True, f"连接成功，截图 {len(raw) // 1024} KB。", png
    except Exception as exc:  # noqa: BLE001 - 把底层错误原样显示给用户
        return False, f"连接失败：{exc}", None
    finally:
        if assistant is not None:
            try:
                if assistant.running():
                    assistant.stop()
            finally:
                del assistant


def connection_fields(master, root: Path) -> dict:
    import tkinter as tk

    config = load_config(root)
    defaults = {"maa_dir": "", "adb": "", "address": "", "connection": "MuMuEmulator12", "touch": "MaaTouch"}
    return {key: tk.StringVar(master, value=config.get(key) or default) for key, default in defaults.items()}


def detect_into(root: Path, values: dict, status, button, *, initial: bool = False) -> None:
    before = {key: values[key].get() for key in ("maa_dir", "adb", "address")}
    if button.instate(["disabled"]) or (initial and all(value.strip() for value in before.values())):
        return
    prompt = "正在后台检测 MAA 和模拟器，可以继续填写设置…"
    status.set(prompt)

    def finish(detected, error) -> None:
        # 用户可能已手填、测试或保存。检测回调不能覆盖较新的操作。
        if status.get() != prompt:
            return
        if error is not None:
            status.set(f"自动检测失败。{error}")
            return
        if initial and not detected["address"] and "MuMu" in (before["adb"] or detected["adb"] or ""):
            detected["address"] = "127.0.0.1:16384"
        for key, old in before.items():
            if detected[key] and values[key].get() == old and not (initial and old.strip()):
                values[key].set(str(detected[key]))
        status.set("；".join(detected["notes"]) or "已完成检测，请点「测试连接」。")

    run_setting_task(button, lambda: detect_environment(root), finish)


def open_wizard(root: Path, master: Any, on_saved: Any = None) -> Any:
    return SetupWizard(root, master, on_saved)


class SetupWizard:
    """Tk 对话框；只在调用时导入 tkinter，方便命令行环境使用检测函数。"""

    def __init__(self, root: Path, master: Any, on_saved: Any = None):
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk

        from .gui import apply_theme

        self.tk = tk
        self.ttk = ttk
        self.filedialog = filedialog
        self.messagebox = messagebox
        self.root = Path(root)
        self.on_saved = on_saved
        self.window = tk.Toplevel(master)
        self.window.title("配置向导 · MAA 与模拟器")
        self.window.geometry("740x660")
        self.window.minsize(620, 500)
        apply_theme(self.window)
        self.values = connection_fields(self.window, self.root)
        self.status = tk.StringVar(self.window, value="点「自动检测」或直接填写，然后点「测试连接」。")
        self.preview = None
        self._build()
        detect_into(self.root, self.values, self.status, self.detect_button, initial=True)

    def _build(self) -> None:
        from .gui import PAGE_PADDING, wrapping_label

        ttk = self.ttk
        page = ttk.Frame(self.window, padding=PAGE_PADDING)
        page.pack(fill="both", expand=True)
        rows = (
            ("MAA 目录", "maa_dir", True),
            ("ADB 路径", "adb", True),
            ("连接地址", "address", False),
        )
        for row, (label, key, browse) in enumerate(rows):
            ttk.Label(page, text=label).grid(row=row, column=0, sticky="w", padx=(0, 16), pady=(0, 12))
            ttk.Entry(page, textvariable=self.values[key], width=36).grid(row=row, column=1, sticky="ew", pady=(0, 12))
            if browse:
                ttk.Button(page, text="浏览…", command=lambda k=key: self._browse(k)).grid(
                    row=row, column=2, padx=(12, 0), pady=(0, 12),
                )
        ttk.Label(page, text="连接配置").grid(row=3, column=0, sticky="w", padx=(0, 16), pady=(0, 12))
        ttk.Combobox(page, textvariable=self.values["connection"], values=CONNECTIONS, width=24).grid(
            row=3, column=1, sticky="w", pady=(0, 12),
        )
        ttk.Label(page, text="触控模式").grid(row=4, column=0, sticky="w", padx=(0, 16))
        ttk.Combobox(page, textvariable=self.values["touch"], values=TOUCH_MODES, width=24).grid(
            row=4, column=1, sticky="w",
        )
        page.columnconfigure(1, weight=1)

        buttons = ttk.Frame(page)
        buttons.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(18, 12))
        self.detect_button = ttk.Button(buttons, text="自动检测", command=self._detect)
        self.detect_button.pack(side="left")
        self.test_button = ttk.Button(buttons, text="测试连接", command=self._test)
        self.test_button.pack(side="left", padx=12)
        ttk.Button(buttons, text="保存", command=self._save).pack(side="right")
        ttk.Button(buttons, text="关闭", command=self.window.destroy).pack(side="right", padx=(0, 12))

        wrapping_label(page, textvariable=self.status, style="Muted.TLabel").grid(
            row=6, column=0, columnspan=3, sticky="ew",
        )
        self.preview_label = ttk.Label(page)
        self.preview_label.grid(row=7, column=0, columnspan=3, pady=8)

    def _browse(self, key: str) -> None:
        if key == "maa_dir":
            chosen = self.filedialog.askdirectory(title="选择包含 MAA.exe 的目录")
        else:
            chosen = self.filedialog.askopenfilename(title="选择 adb.exe", filetypes=[("adb", "adb.exe"), ("所有文件", "*.*")])
        if chosen:
            self.values[key].set(chosen)

    def _detect(self) -> None:
        detect_into(self.root, self.values, self.status, self.detect_button)

    def _test(self) -> None:
        values = {key: var.get().strip() for key, var in self.values.items()}
        missing = [label for label, key in (("MAA 目录", "maa_dir"), ("ADB 路径", "adb"), ("连接地址", "address"))
                   if not values[key]]
        if missing:
            self.status.set("还缺：" + "、".join(missing))
            return
        maa_dir = _absolute(self.root, values["maa_dir"])
        if not (maa_dir / "MaaCore.dll").is_file():
            self.status.set("MAA 目录里没有 MaaCore.dll，请选包含 MAA.exe 的那一级。")
            return
        self.status.set("正在连接模拟器…（请先关闭 MAA 窗口）")

        def work():
            return probe_connection(
                self.root, maa_dir, values["adb"], values["address"],
                values["connection"], values["touch"],
            )

        run_setting_task(self.test_button, work, self._show_test)

    def _show_test(self, result, error) -> None:
        if error is not None:
            self.status.set(f"测试连接失败。{error}")
            return
        ok, message, png = result
        self.status.set(message)
        if ok and png:
            try:
                image = self.tk.PhotoImage(file=str(png))
                self.preview = image
                self.preview_label.configure(image=image)
            except Exception:  # noqa: BLE001
                self.preview_label.configure(text="连接成功（截图预览不可用）")

    def _save(self) -> None:
        values = {key: var.get().strip() for key, var in self.values.items()}
        if not values["maa_dir"] or not (_absolute(self.root, values["maa_dir"]) / "MaaCore.dll").is_file():
            self.status.set("MAA 目录无效：里面需要 MaaCore.dll。")
            return
        if not values["adb"] or not values["address"]:
            self.status.set("ADB 路径和连接地址都不能为空。")
            return
        try:
            path = save_config(self.root, values)
        except OSError as exc:
            self.status.set(f"保存失败：{exc}")
            return
        self.status.set(f"已保存到 {path}。下次执行会使用这套连接。")
        if self.on_saved is not None:
            self.on_saved()
