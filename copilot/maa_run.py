"""把 Copilot 作业交给 MaaCore 执行，并把回调整理成可保存的结果。

任务状态和战果分别记录。优先使用 StageDrops 回调，缺少星级时再从本次
运行的日志增量和截图补充证据。单凭任务链中断不能推断战果。
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from queue import Empty, Queue
from time import monotonic
from typing import Any

from . import maa
from .stages import job_difficulty, load_stages

DEFAULT_STAGES = Path(__file__).resolve().parent.parent / "data" / "stages.json"

STAGE_ERRORS = {
    "UnsupportedLevel",
    "CopilotStageNotSupported",
    "CopilotListLoadTaskFileFailed",
    "OperboxDataParseFailed",
}

# 例：[...] match_templ | StageDrops-Stars-3.png [opencv] score: 0.993839 rect: ...
STAR_LINE = re.compile(r"match_templ \| (StageDrops-Stars-[A-Za-z0-9-]+)\.png \[opencv\] score: ([\d.]+)")
STAR_THRESHOLD = 0.8


def normalize_stage(
    stage_name: str, stages_path: Path = DEFAULT_STAGES, *, difficulty: str | None = None,
) -> tuple[str, str | None, bool]:
    """把作业里的 stage_name 归一成 (内部 ID, 导航代号, 是否突袭)。"""
    text = (stage_name or "").strip()
    fallback_raid = difficulty == "FOUR_STAR" if difficulty else text.endswith("#f#")
    if not text or not Path(stages_path).is_file():
        return text, None, fallback_raid
    try:
        index = load_stages(stages_path)
    except (OSError, ValueError):
        return text, None, fallback_raid
    stage = index.resolve(text, difficulty)
    if stage is None:
        return text, None, fallback_raid
    return stage.stage_id, stage.code or None, stage.difficulty == "FOUR_STAR"


def build_params(
    job_path: Path,
    *,
    formation: bool,
    navigate: bool,
    nav_name: str | None = None,
    is_raid: bool = False,
    support_unit_usage: int = 0,
    ignore_requirements: bool = False,
) -> dict[str, Any]:
    common: dict[str, Any] = {
        "formation": formation,
        "add_trust": False,
        "ignore_requirements": formation and ignore_requirements,
    }
    if formation and support_unit_usage:
        common["support_unit_usage"] = int(support_unit_usage)
    if not navigate:
        return {"filename": str(job_path), **common}

    entry: dict[str, Any] = {"id": 1, "filename": str(job_path)}
    if nav_name:
        entry["nav_name_override"] = nav_name
    if is_raid:
        entry["is_raid"] = True
    return {"copilot_list": [entry], **common}


def _task_result(status: str, error: str | None, actions: list[dict], elapsed: float) -> dict[str, Any]:
    return {
        "maa_status": status,
        "outcome": "unknown",
        "stars": None,
        "star_check": "unknown",
        "stage_results": [],
        "actions": actions,
        "last_action": actions[-1] if actions else None,
        "error": error,
        "elapsed_seconds": round(elapsed, 1),
    }


def _record_stars(result: dict[str, Any], stars: int | None, source: str) -> None:
    """按结算回调、日志模板、截图的顺序补充星级。已有明确结果时保留原值。"""
    if result.get("stars") is not None or type(stars) is not int or stars not in (1, 2, 3):
        return
    result["stars"] = stars
    result["star_source"] = source
    result["star_check"] = {1: "one", 2: "two", 3: "three"}[stars]
    result["outcome"] = "cleared" if stars == 3 else "defeated"


def collect(callbacks: Queue, message: Any, timeout: float, started: float, stop_event: Any = None) -> dict[str, Any]:
    """消费 MaaCore 回调，直到单关任务链结束、超时或被要求停止。"""
    deadline = started + timeout
    actions: list[dict[str, Any]] = []
    stage_code: str | None = None
    stage_results: list[dict[str, Any]] = []
    formation_issues: list[dict[str, str]] = []

    def finish(status: str, error: str | None = None) -> dict[str, Any]:
        result = _task_result(status, error, actions, monotonic() - started)
        result.update(stage_code=stage_code, stage_results=stage_results, formation_issues=formation_issues)
        for stage in reversed(stage_results):
            _record_stars(result, stage["stars"], "StageDrops")
        return result

    while True:
        now = monotonic()
        remaining = deadline - now
        if stop_event is not None and stop_event.is_set():
            return finish("stopped", "用户停止了执行。")
        if remaining <= 0:
            return finish("timeout", f"MAA 执行超过 {timeout:.0f} 秒。")
        try:
            # 分段取，保证等待回调时能及时响应停止按钮。
            kind, raw = callbacks.get(timeout=min(remaining, 0.5))
        except Empty:
            continue

        data: dict[str, Any] = {}
        if raw:
            try:
                data = json.loads(raw)
            except (TypeError, ValueError):
                data = {}
        if not isinstance(data, dict):
            continue
        details = data.get("details")
        if not isinstance(details, dict):
            details = {}

        if kind == message.SubTaskExtraInfo.value:
            what = data.get("what")
            if what == "CopilotAction":
                actions.append({
                    "action": details.get("action"),
                    "target": details.get("target"),
                    "elapsed_time": details.get("elapsed_time"),
                    "doc": details.get("doc"),
                })
            elif what == "BattleFormationOperUnavailable":
                requirement = details.get("requirement_type")
                label = {"level": "等级", "elite": "精英阶段", "skill_level": "技能等级或专精",
                         "module": "模组"}.get(requirement, "练度")
                issue = {"name": str(details.get("oper_name") or "未知干员"), "requirement": label}
                if issue not in formation_issues:
                    formation_issues.append(issue)
            elif what == "StageDrops":
                stage = details.get("stage")
                if not isinstance(stage, dict):
                    stage = {}
                stars = details.get("stars", stage.get("stars"))
                stage_code = stage.get("stageCode") or stage.get("stageId")
                stage_results.append({
                    "stage_code": stage_code,
                    "stars": stars,
                    "stage_id": stage.get("stageId"),
                })
            elif what == "CopilotListLoadTaskFileSuccess":
                stage_code = details.get("stage_name") or stage_code
            elif what in STAGE_ERRORS:
                return finish("failed", f"MAA 报错：{what}")
            continue

        if kind in (message.TaskChainError.value, message.TaskChainStopped.value,
                    message.InternalError.value, message.InitFailed.value):
            reason = data.get("why") or data.get("what") or details.get("error") or data.get("taskchain") or kind
            return finish("failed", f"MAA 任务链中断：{reason}")

        if kind == message.TaskChainCompleted.value and data.get("taskchain") == "Copilot":
            break
        if kind == message.AllTasksCompleted.value:
            break

    return finish("completed")


def log_offset(log_path: Path) -> int:
    try:
        return log_path.stat().st_size
    except OSError:
        return 0


def read_star_evidence(log_path: Path, offset: int) -> dict[str, Any] | None:
    """从 MAA 日志增量里找本次运行的星级模板匹配记录。"""
    try:
        with open(log_path, "rb") as handle:
            handle.seek(offset)
            text = handle.read().decode("utf-8", errors="ignore")
    except OSError:
        return None

    best: dict[str, Any] | None = None
    for match in STAR_LINE.finditer(text):
        template, score = match.group(1), float(match.group(2))
        if best is None or score > best["score"]:
            best = {"template": template, "score": round(score, 3)}
    return best


def stars_from_evidence(evidence: dict[str, Any] | None) -> int | None:
    if not evidence or evidence["score"] < STAR_THRESHOLD:
        return None
    template = evidence["template"]
    if template.endswith("Stars-3") or template.endswith("Adverse"):
        return 3
    if template.endswith("Stars-2"):
        return 2
    return None


def run_copilot(
    job_path: Path,
    maa_dir: Path,
    user_dir: Path,
    timeout: int,
    *,
    adb: str | None = None,
    address: str | None = None,
    connection: str | None = None,
    formation: bool = True,
    navigate: bool = False,
    support_unit_usage: int = 0,
    ignore_requirements: bool = False,
    stop_event: Any = None,
    root: Path | None = None,
    force_raid: bool | None = None,
) -> dict[str, Any]:
    if stop_event is not None and stop_event.is_set():
        return _task_result("stopped", "用户停止了执行。", [], 0)
    job_path = Path(job_path).expanduser().resolve()
    if not job_path.is_file():
        raise ValueError(f"作业文件不存在：{job_path}")
    payload = json.loads(job_path.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict):
        raise ValueError("作业必须是 JSON 对象。")
    stage_name = str(payload.get("stage_name") or "").strip()
    if not stage_name:
        raise ValueError("作业缺少 stage_name，MAA 无法定位关卡。")

    override = None if force_raid is None else ("FOUR_STAR" if force_raid else "NORMAL")
    difficulty = job_difficulty(payload.get("difficulty"), override)
    stage_id, nav_name, is_raid = normalize_stage(stage_name, difficulty=difficulty)
    if stage_id.startswith("camp_") and navigate:
        raise ValueError("剿灭关卡没有地图自动导航，请手动进入关卡编队页后执行。")
    if not maa.stage_supported(maa_dir, stage_id):
        from .maa_tiles import ensure_stage_tile

        ok, message = ensure_stage_tile(maa_dir, stage_id, DEFAULT_STAGES)
        if not ok or not maa.stage_supported(maa_dir, stage_id):
            raise ValueError(
                f"MAA 资源里没有这张地图（{stage_id}）。自动补充失败：{message}。"
                "请更新 MAA 或 MAA 的 resource 后再执行。"
            )
    params = build_params(
        job_path, formation=formation, navigate=navigate, nav_name=nav_name,
        is_raid=is_raid, support_unit_usage=support_unit_usage, ignore_requirements=ignore_requirements,
    )

    user_dir.mkdir(parents=True, exist_ok=True)
    log_path = user_dir / "debug" / "asst.log"
    offset = log_offset(log_path)

    settings, performance, client_type = maa._gui_settings(maa_dir, root)
    Asst, InstanceOptionType, Message, StaticOptionType = maa._sdk(maa_dir)

    callbacks: Queue[tuple[int, bytes | None]] = Queue()

    @Asst.CallBackType
    def callback(message: int, details: bytes | None, _argument: Any) -> None:
        callbacks.put((message, details))

    assistant = maa._connect(
        Asst, InstanceOptionType, StaticOptionType, callback, maa_dir, user_dir,
        settings, performance, client_type, adb, address, connection,
    )
    started = monotonic()
    try:
        task_id = assistant.append_task("Copilot", params)
        if not task_id:
            raise RuntimeError("MAA 拒绝了这个作业：关卡不受支持或作业格式有问题。")
        if stop_event is not None and stop_event.is_set():
            return _task_result("stopped", "用户停止了执行。", [], monotonic() - started)
        if not assistant.start():
            raise RuntimeError("MAA 任务启动失败。")

        result = collect(callbacks, Message, timeout, started, stop_event)
        _apply_star_evidence(result, read_star_evidence(log_path, offset))
        if result["maa_status"] == "failed":
            failure = read_failure(log_path, offset, support_unit_usage=params.get("support_unit_usage", 0))
            if failure:
                result["error_detail"] = failure
                if failure["hint"]:
                    result["error"] = f"{result['error']}（{failure['task']}）"
                    result["error_hint"] = failure["hint"]
            if result.get("formation_issues"):
                summary = "、".join(f"{i['name']}（{i['requirement']}）" for i in result["formation_issues"])
                result["error_hint"] = f"请核对{summary}。{result.get('error_hint', '')}"

        if result["maa_status"] == "failed" and result["actions"]:
            # 任务链也可能在战斗中中断，只有拿到结算证据才判断星级。
            try:
                screenshot = _inspect_settlement(assistant, maa_dir, user_dir)
                _record_stars(result, screenshot.pop("stars", None), "screenshot")
                result.update(screenshot)
            except Exception as exc:  # 截图失败仍须保留原始 MAA 错误和动作记录。
                result["screenshot_error"] = str(exc)

        result.update({
            "stage_name": stage_name,
            "stage_id": stage_id,
            "navigate": navigate,
            "formation": formation,
            "ignore_requirements": params["ignore_requirements"],
            "support_unit_usage": params.get("support_unit_usage", 0),
            "job": str(job_path),
        })
        return result
    finally:
        if assistant.running():
            assistant.stop()
        del assistant


# 例：[...] SubTaskError {"class":"asst::ProcessTask","details":{},"first":["BattleStartAll"],...}
FAIL_LINE = re.compile(r'SubTaskError .*?"first":\["([^"]+)"\]')

HINTS = {
    "BattleStartAll": "没有找到开战按钮。演习模式要先进入关卡编队页、点『演习』，停在『开始演习』按钮那页；正式作战请用「抄这份（正式）」从地图导航。",
    "BattleStartPre": "不在编队界面。请先进入关卡编队页再开始。",
    "BattleFormation": "自动编队失败：检查作业要求的干员是否持有、练度是否满足。",
    "CopilotStageNotSupported": "MAA 不支持这个关卡。",
    "OperboxDataParseFailed": "干员数据解析失败，重新获取一次 box。",
}


def _missing_names(text: str) -> list[str]:
    match = re.search(r'"why"\s*:\s*"OperatorMissing".*?"opers"\s*:\s*\[(.*?)\]', text, re.S)
    if not match:
        return []
    names = re.findall(r'"name"\s*:\s*"([^"]+)"', match.group(1))
    return list(dict.fromkeys(names))


def read_failure(log_path: Path, offset: int, *, support_unit_usage: int = 0) -> dict[str, Any] | None:
    """从日志增量里找出失败在哪个子任务，并给出可操作提示。"""
    try:
        with open(log_path, "rb") as handle:
            handle.seek(offset)
            text = handle.read().decode("utf-8", errors="ignore")
    except OSError:
        return None
    if re.search(r'"why"\s*:\s*"OperatorMissing"', text):
        names = _missing_names(text)
        hint = f"未能编入{'、'.join(names)}。" if names else "MAA 未能凑齐编队。"
        hint += "请核对游戏内实际持有的干员和练度。"
        if support_unit_usage:
            hint += "已允许借助战，最多补 1 人。"
        else:
            hint += "本次未开启助战。实际只差 1 人时可开启助战重试。"
        return {"task": "OperatorMissing", "hint": hint}
    matches = FAIL_LINE.findall(text)
    if not matches:
        return None
    task = matches[-1]
    hint = HINTS.get(task.split("@")[0], "")
    return {"task": task, "hint": hint}


def _apply_star_evidence(result: dict[str, Any], evidence: dict[str, Any] | None) -> None:
    if evidence:
        result["star_evidence"] = evidence
        _record_stars(result, stars_from_evidence(evidence), "log")


def _inspect_settlement(assistant: Any, maa_dir: Path, user_dir: Path) -> dict[str, Any]:
    """失败时保存缓存截图，用现有模板检查低星结算。"""
    from . import vision

    raw = assistant.get_image(6 * 1024 * 1024)
    if not raw:
        return {}
    name = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-settle.png"
    path = user_dir.parent / "maa-runs" / name
    saved = vision.save_png(raw, path)
    stars, score = vision.match_stars(raw, maa_dir / "resource" / "template" / "Battle" / "StageDrops")
    update: dict[str, Any] = {
        "settle_screenshot": str(path) if saved else None,
        "star_score": round(score, 3),
    }
    if stars in (1, 2):
        update["stars"] = stars
    return update
