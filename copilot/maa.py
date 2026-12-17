"""MaaCore 的公共装配：找目录、加载资源、连接模拟器。

`fetch_maa_box`（干员识别）和 `maa_run.run_copilot`（执行作业）共用这里的连接逻辑，
区别只在追加什么任务、等什么回调。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from ctypes import c_bool, c_char_p
from pathlib import Path
from queue import Empty, Queue
from time import monotonic
from typing import Any

from .box import create_box


def resolve_maa_dir(root: Path, override: Path | None = None) -> Path:
    """按 --maa-dir > MAA_DIR > config/maa.local.json > tools/MAA 的顺序定位 MAA。"""
    if override:
        return Path(override).expanduser().resolve()
    env = os.environ.get("MAA_DIR")
    if env:
        return Path(env).expanduser().resolve()
    local = Path(root) / "config" / "maa.local.json"
    if local.is_file():
        settings = json.loads(local.read_text(encoding="utf-8-sig"))
        if isinstance(settings, dict) and isinstance(settings.get("maa_dir"), str):
            return (Path(root) / Path(settings["maa_dir"]).expanduser()).resolve()
    return (Path(root) / "tools" / "MAA").resolve()


def local_settings(root: Path | None) -> dict:
    """读取项目本地的 config/maa.local.json；没有或格式不对时返回空字典。"""
    if root is None:
        return {}
    path = Path(root) / "config" / "maa.local.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _gui_settings(maa_dir: Path, root: Path | None = None) -> tuple[dict, dict, str]:
    settings: dict = {}
    performance: dict = {}
    client_type = "Official"
    path = maa_dir / "config" / "gui.new.json"
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        try:
            profile = data["Configurations"][data["Current"]]["Gui"]
            settings = profile["ConnectSettings"]
        except (KeyError, TypeError) as exc:
            raise RuntimeError(f"无法读取当前 MAA 档案的连接设置：{path}") from exc
        if not isinstance(settings, dict):
            raise RuntimeError(f"MAA 档案的连接设置格式无效：{path}")
        performance = data.get("Gui", {}).get("Performance", {})
        client_type = profile.get("RuntimeSettings", {}).get("ClientType") or "Official"

    # 项目本地配置优先于 MAA 自己的连接设置：配置向导写的就是这一份。
    local = local_settings(root)
    for field, key in (("adb", "AdbPath"), ("address", "Address"),
                       ("connection", "Config"), ("touch", "TouchMode")):
        value = local.get(field)
        if isinstance(value, str) and value.strip():
            settings[key] = value.strip()
    return settings, performance, client_type


def _load_operbox_tasks(maa_dir: Path, user_dir: Path) -> None:
    from ctypes import WinDLL

    overlay = user_dir / "operbox-resources"
    tasks = overlay / "resource" / "tasks.json"
    tasks.parent.mkdir(parents=True, exist_ok=True)
    tasks.write_text(json.dumps({
        "CopilotOperBoxHome": {
            "algorithm": "JustReturn",
            "next": ["Home", "CopilotOperBoxHome@QuickSwitch@ToHome#next", "CopilotOperBoxHome@ReturnButtons#next"],
        },
        # 缩短翻页距离，让相邻画面多保留几张相同干员卡片。
        "OperBoxSlowlySwipeToTheRight": {
            "baseTask": "SlowlySwipeToTheRight",
            "specificRect": [1090, 350, 20, 20],
            "rectMove": [360, 350, 20, 20],
        },
    }), encoding="utf-8")
    # Python SDK 只接收一个增量目录。先加载 MAA 的缓存，再叠加本项目的任务设置。
    load_resource = WinDLL(str(maa_dir / "MaaCore.dll")).AsstLoadResource
    load_resource.argtypes = (c_char_p,)
    load_resource.restype = c_bool
    if not load_resource(str(overlay).encode("utf-8")):
        raise RuntimeError(f"无法加载干员识别的补充任务，日志目录：{user_dir}")


def _sdk_path(maa_dir: Path) -> Path:
    sdk_path = maa_dir / "Python"
    if not (maa_dir / "MaaCore.dll").is_file() or not (sdk_path / "asst" / "asst.py").is_file():
        raise RuntimeError(f"找不到 MAA Core 或随附的 Python SDK，请检查 --maa-dir：{maa_dir}")
    return sdk_path


def _sdk(maa_dir: Path) -> tuple[Any, Any, Any, Any]:
    sdk_path = _sdk_path(maa_dir)
    sys.path.insert(0, str(sdk_path))
    try:
        from asst.asst import Asst
        from asst.utils import InstanceOptionType, Message, StaticOptionType
    finally:
        sys.path.pop(0)
    return Asst, InstanceOptionType, Message, StaticOptionType


def _connection_target(settings: dict, adb: str | None, address: str | None) -> tuple[str, str]:
    adb = adb or settings.get("AdbPath") or shutil.which("adb")
    device = address or settings.get("Address")
    if not isinstance(adb, str) or not adb.strip() or not isinstance(device, str) or not device.strip():
        raise RuntimeError("缺少 MAA 的 ADB 路径或地址。请到「设置」自动检测并保存。")
    return adb.strip(), device.strip()


def check_configuration(maa_dir: Path, root: Path, adb: str | None, address: str | None) -> None:
    """预检只读取文件和配置，不导入 SDK，也不启动 ADB。"""
    _sdk_path(maa_dir)
    settings, _, _ = _gui_settings(maa_dir, root)
    adb, _ = _connection_target(settings, adb, address)
    if not Path(adb).is_file() and not shutil.which(adb):
        raise RuntimeError(f"找不到 ADB 程序，请检查路径：{adb}")


def run_adb(adb: str, command: str, *, runtime: Path, timeout: float = 8.0) -> subprocess.CompletedProcess:
    """只为 ADB 子进程指定可写的日志目录，避免影响 GUI 和其他后台任务。"""
    env = None
    flags = 0
    if sys.platform == "win32":
        temp = (runtime / "adb").resolve()
        temp.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "TMP": str(temp), "TEMP": str(temp)}
        flags = subprocess.CREATE_NO_WINDOW
    return subprocess.run([adb, command], capture_output=True, text=True, errors="replace",
                          timeout=timeout, creationflags=flags, env=env)


def _start_adb_server(adb: str, runtime: Path) -> None:
    if sys.platform != "win32":
        return
    # MaaCore 直接启动 ADB 会沿用 GUI 的临时目录。先以独立环境启动，已有服务可复用。
    try:
        result = run_adb(adb, "start-server", runtime=runtime)
    except subprocess.TimeoutExpired:
        raise RuntimeError("启动 ADB 服务超时，请检查模拟器和 ADB 路径。") from None
    except OSError as exc:
        raise RuntimeError(f"无法启动 ADB 服务，请检查程序路径和临时目录权限。{exc}") from exc
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        if "permission denied" in detail.lower():
            raise RuntimeError(f"ADB 没有写入权限，请检查日志目录 {runtime / 'adb'}。")
        raise RuntimeError(f"ADB 服务启动失败（退出码 {result.returncode}），请检查 ADB 路径和服务端口。")


def _connect(
    Asst: Any,
    InstanceOptionType: Any,
    StaticOptionType: Any,
    callback: Any,
    maa_dir: Path,
    user_dir: Path,
    settings: dict,
    performance: dict,
    client_type: str,
    adb: str | None,
    address: str | None,
    connection: str | None,
    after_load: Any = None,
) -> Any:
    adb, device = _connection_target(settings, adb, address)
    connection = connection or settings.get("Config") or "General"

    cache = maa_dir / "cache"
    incremental = cache if (cache / "resource").is_dir() else None
    if not Asst.load(path=maa_dir, incremental_path=incremental, user_dir=user_dir):
        raise RuntimeError(f"MAA 资源加载失败，日志目录：{user_dir}")
    if after_load is not None:
        after_load()

    if performance.get("UseGpu") is True:
        Asst.set_static_option(StaticOptionType.gpu_ocr, "0")

    touch = settings.get("TouchMode") or "MaaTouch"
    mumu = settings.get("Extras", {}).get("MuMuEmulator12", {})
    if connection == "MuMuEmulator12" and mumu.get("IsEnabled") and mumu.get("EmulatorPath"):
        extras = {"path": mumu["EmulatorPath"], "client_type": client_type, "touch": touch.lower() == "mumuextras"}
        if mumu.get("EnableBridgeConnection") and address is None:
            extras["index"] = mumu["InstanceIndex"]
        Asst.set_connection_extras(connection, extras)

    assistant = Asst(callback=callback)
    if not assistant.set_instance_option(InstanceOptionType.touch_type, touch.lower()):
        raise RuntimeError(f"MaaCore 不支持当前触控模式：{touch}")
    _start_adb_server(adb, user_dir.parent)
    if not assistant.connect(adb, device, connection):
        raise RuntimeError(f"MAA 未能连接 {device}，请确认模拟器已启动。日志目录：{user_dir}")
    return assistant


def stage_supported(maa_dir: Path, stage_id: str) -> bool:
    """检查 MAA 的 tile overview 里有没有这张地图；缺少时 Copilot 会被拒绝。"""
    path = Path(maa_dir) / "resource" / "Arknights-Tile-Pos" / "overview.json"
    if not path.is_file():
        return True
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return True
    return any(isinstance(item, dict) and item.get("stageId") == stage_id for item in data.values())


def fetch_maa_box(
    maa_dir: Path,
    user_dir: Path,
    timeout: int,
    *,
    adb: str | None = None,
    address: str | None = None,
    connection: str | None = None,
    root: Path | None = None,
) -> dict:
    """通过 Windows 版 MaaCore 扫描模拟器中当前游戏账号的干员列表。"""
    if os.name != "nt":
        raise RuntimeError("当前 MaaCore 扫描入口需要 Windows 版 MAA。")
    import msvcrt

    user_dir.mkdir(parents=True, exist_ok=True)
    with (user_dir / "operbox.lock").open("a+b") as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError("项目已经有一项 MAA 干员识别在运行。") from exc
        return _scan(maa_dir, user_dir, timeout, adb, address, connection, root)


def _scan(
    maa_dir: Path,
    user_dir: Path,
    timeout: int,
    adb: str | None,
    address: str | None,
    connection: str | None,
    root: Path | None = None,
) -> dict:
    settings, performance, client_type = _gui_settings(maa_dir, root)
    Asst, InstanceOptionType, Message, StaticOptionType = _sdk(maa_dir)
    user_dir.mkdir(parents=True, exist_ok=True)

    callbacks: Queue[tuple[int, bytes | None]] = Queue()

    @Asst.CallBackType
    def callback(message: int, details: bytes | None, _argument: Any) -> None:
        callbacks.put((message, details))

    assistant = _connect(
        Asst, InstanceOptionType, StaticOptionType, callback, maa_dir, user_dir,
        settings, performance, client_type, adb, address, connection,
        after_load=lambda: _load_operbox_tasks(maa_dir, user_dir),
    )
    try:
        if not assistant.append_task("Custom", {"task_names": ["CopilotOperBoxHome"]}):
            raise RuntimeError("MAA 未能添加返回游戏主界面的任务。")
        if not assistant.append_task("OperBox", {"enable": True}) or not assistant.start():
            raise RuntimeError("MAA 未能启动 OperBox 干员识别任务。")
        return _wait_for_operbox(callbacks, Message, timeout)
    finally:
        if assistant.running():
            assistant.stop()
        del assistant


def _wait_for_operbox(callbacks: Queue, message: Any, timeout: int) -> dict:
    deadline = monotonic() + timeout
    final_rows = None
    errors = {
        message.TaskChainError.value, message.TaskChainStopped.value,
        message.InternalError.value, message.InitFailed.value,
    }
    while True:
        try:
            kind, raw = callbacks.get(timeout=max(0, deadline - monotonic()))
        except Empty as exc:
            raise RuntimeError(f"MAA 干员识别超过 {timeout} 秒。") from exc
        if kind in errors:
            raise RuntimeError("MAA 干员识别失败，请将已登录的游戏停在主界面后重试。")
        if kind == message.SubTaskExtraInfo.value and raw:
            result = json.loads(raw)
            details = result.get("details", {})
            if result.get("what") == "OperBoxInfo" and details.get("done") is True:
                final_rows = details.get("own_opers")
        if kind == message.TaskChainCompleted.value and raw and json.loads(raw).get("taskchain") == "Custom":
            continue
        if kind in (message.TaskChainCompleted.value, message.AllTasksCompleted.value):
            if final_rows is None:
                raise RuntimeError("MAA 任务已结束，但没有收到完成的 OperBoxInfo 回调。")
            return create_box(final_rows, "local")
        if monotonic() >= deadline:
            raise RuntimeError(f"MAA 干员识别超过 {timeout} 秒。")
