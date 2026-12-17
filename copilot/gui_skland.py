"""森空岛扫码窗口。一次扫码、选择角色和读取练度共用一个后台会话。"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event, Thread
from tkinter import ttk
from urllib.parse import urlencode

from .operators import load_table
from .skland import SklandClient, SklandError


def login_qr(scan_id: str):
    import qrcode

    url = "hypergryph://scan_login?" + urlencode({"scanId": scan_id})
    return qrcode.make(url, box_size=6, border=4).get_image()


class ScanSession:
    """每次重新扫码都用独立的队列，过期响应不能进入下一次会话。"""

    def __init__(self, table_path: Path, timeout: int):
        self.table_path = table_path
        self.timeout = timeout
        self.stop = Event()
        self.events = SimpleQueue()
        self.choice: SimpleQueue[int | None] = SimpleQueue()

    def cancel(self) -> None:
        self.stop.set()
        self.choice.put(None)

    def run(self) -> None:
        client = SklandClient(self.stop)
        try:
            scan_id = client.create_login()
            self.events.put(("qr", login_qr(scan_id)))
            client.wait_for_login(scan_id, lambda: self.events.put(("scanned", None)), self.timeout)
            self.events.put(("loading", None))
            roles = client.roles()
            self.events.put(("roles", [role.label() for role in roles]))
            try:
                index = self.choice.get(timeout=300)
            except Empty:
                raise SklandError("选择角色已超时，请重新扫码。") from None
            if index is None or self.stop.is_set():
                return
            if not 0 <= index < len(roles):
                raise SklandError("请选择列表中的角色。")
            snapshot = client.fetch_box(roles[index], load_table(self.table_path))
            if not self.stop.is_set():
                self.events.put(("box", snapshot))
        except SklandError as exc:
            self.events.put(("error", str(exc)))
        except ImportError:
            self.events.put(("error", "缺少二维码依赖，请运行项目中的「一键配置.cmd」。"))
        except Exception:
            # 不转发原始响应、请求地址或可能包含授权信息的异常。
            self.events.put(("error", "读取失败，请检查网络和本地干员数据文件，再重新扫码。"))
        finally:
            client.close()


class SklandDialog(tk.Toplevel):
    def __init__(self, parent, table_path: Path, timeout: int = 120):
        from .gui import CARD, FONT, wrapping_label

        super().__init__(parent)
        self.title("森空岛扫码登录")
        self.resizable(False, False)
        owner = parent.winfo_toplevel()
        if owner.winfo_viewable():
            self.transient(owner)
        self.table_path = table_path
        self.timeout = timeout
        self.snapshot = None
        self.session: ScanSession | None = None
        self.timer = None
        self.photo = None
        self.status = tk.StringVar(self)
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<Escape>", lambda _: self.destroy())

        card = ttk.Frame(self, padding=(26, 22), style="Surface.TFrame")
        card.pack(fill="both", expand=True)
        card.columnconfigure(0, weight=1)
        ttk.Label(card, text="森空岛扫码登录", style="Surface.TLabel",
                  font=(FONT, 16, "bold")).grid(row=0, column=0, sticky="w")
        wrapping_label(card, textvariable=self.status, style="Surface.TLabel").grid(
            row=1, column=0, sticky="ew", pady=(10, 12))
        self.qr = tk.Label(card, bg=CARD, borderwidth=0)
        self.qr.grid(row=2, column=0)
        self.roles = ttk.Combobox(card, state="readonly", width=38)
        self.roles.grid(row=3, column=0, sticky="ew", pady=(0, 12))
        wrapping_label(card, style="SurfaceMuted.TLabel",
                       text="只保存所选角色的干员练度。登录凭证仅用于这次同步。").grid(
                           row=4, column=0, sticky="ew", pady=(10, 18))
        actions = ttk.Frame(card, style="Surface.TFrame")
        actions.grid(row=5, column=0, sticky="ew")
        self.refresh = ttk.Button(actions, text="换个二维码", command=self.start)
        self.refresh.pack(side="left")
        ttk.Button(actions, text="取消", command=self.destroy).pack(side="right")
        self.confirm = ttk.Button(actions, text="同步干员", style="Primary.TButton", command=self.select)
        self.confirm.pack(side="right", padx=(12, 10))
        self.start()

    def _clear_qr(self) -> None:
        self.qr.configure(image="")
        self.qr.grid_remove()
        self.photo = None

    def _cancel(self) -> None:
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None
        if self.session is not None:
            self.session.cancel()
            self.session = None

    def destroy(self) -> None:
        self._cancel()
        self.photo = None
        super().destroy()

    def start(self) -> None:
        self._cancel()
        self._clear_qr()
        self.roles.set("")
        self.roles.configure(values=(), state="readonly")
        self.roles.grid_remove()
        self.confirm.state(["disabled"])
        self.refresh.state(["disabled"])
        self.status.set("正在向鹰角申请二维码…")
        self.session = ScanSession(self.table_path, self.timeout)
        Thread(target=self.session.run, daemon=True).start()
        self.timer = self.after(60, self._poll)

    def select(self) -> None:
        index = self.roles.current()
        if self.session is None or index < 0 or self.confirm.instate(["disabled"]):
            return
        self.roles.configure(state="disabled")
        self.confirm.state(["disabled"])
        self.refresh.state(["disabled"])
        self.status.set("正在读取所选角色的干员练度…")
        self.session.choice.put(index)

    def _poll(self) -> None:
        self.timer = None
        try:
            event, data = self.session.events.get_nowait()
        except Empty:
            self.timer = self.after(100, self._poll)
            return
        if event == "qr":
            try:
                from PIL import ImageTk

                self.photo = ImageTk.PhotoImage(data, master=self)
            except (ImportError, tk.TclError):
                event, data = "error", "二维码显示失败，请运行「一键配置.cmd」后重试。"
            else:
                self.qr.configure(image=self.photo)
                self.qr.grid()
                self.status.set("请用森空岛 App 扫码，并在手机上确认登录。")
                self.refresh.state(["!disabled"])
        if event == "scanned":
            self._clear_qr()
            self.status.set("已扫码，请在手机上确认登录。")
        elif event == "loading":
            self._clear_qr()
            self.status.set("登录成功，正在读取绑定角色…")
        elif event == "roles":
            self.roles.configure(values=data)
            self.roles.current(0)
            self.roles.grid()
            self.confirm.state(["!disabled"])
            self.status.set("请选择要同步的《明日方舟》角色，再点「同步干员」。")
        elif event == "box":
            self.snapshot = data
            self.destroy()
            return
        elif event == "error":
            self._cancel()
            self._clear_qr()
            self.roles.grid_remove()
            self.confirm.state(["disabled"])
            self.refresh.state(["!disabled"])
            self.status.set(data)
            return
        self.timer = self.after(50, self._poll)


def ask_skland_box(parent, table_path: Path, timeout: int = 120) -> dict | None:
    """桌面和命令行共用扫码窗口。返回成功快照或取消，调用方负责原子保存。"""
    dialog = SklandDialog(parent, table_path, timeout)
    dialog.update_idletasks()
    dialog.grab_set()
    dialog.wait_window()
    return dialog.snapshot


def fetch_with_window(table_path: Path, timeout: int) -> dict:
    from .gui import _enable_dpi, apply_theme

    _enable_dpi()
    try:
        root = tk.Tk()
    except tk.TclError:
        raise SklandError("森空岛扫码需要可用的桌面环境。") from None
    root.withdraw()
    try:
        apply_theme(root)
        snapshot = ask_skland_box(root, table_path, timeout)
    finally:
        root.destroy()
    if snapshot is None:
        raise SklandError("已取消森空岛同步。")
    return snapshot
