"""只为本次下载、原样执行且确认三星的社区作业点赞。"""

from __future__ import annotations

import json
from pathlib import Path

from . import prts
from .box import save_json
from .maa_run import stars_from_evidence
from .stages import Stage


def _confirmed(report: dict, stage: Stage) -> bool:
    if (report.get("maa_status") != "completed" or report.get("error")
            or report.get("outcome") != "cleared" or report.get("stars") != 3):
        return False
    # 只认本次结算，不凭任务链结束或文件名判断。不同难度可共享普通关卡 ID。
    expected = {stage.stage_id, stage.prts_id, stage.code, stage.name} - {""}
    for result in report.get("stage_results") or []:
        if result.get("stars") not in (None, 3):
            return False
        if any(result.get(k) and result[k] not in expected for k in ("stage_id", "stage_code")):
            return False
    if any(report.get(k) and report[k] not in expected for k in ("stage_id", "stage_code")):
        return False
    if report.get("star_source") == "StageDrops":
        return True
    return report.get("star_source") == "log" and stars_from_evidence(report.get("star_evidence")) == 3


def _like_once(job_id: int, runtime: Path) -> tuple[str, str]:
    # GUI 和 CLI 可以同时启动。先独占创建标记，防止并发重复提交或超时后重复投票。
    marker = runtime / "prts-likes" / f"{job_id}.json"
    marker.parent.mkdir(parents=True, exist_ok=True)
    try:
        with marker.open("x", encoding="utf-8") as handle:
            json.dump({"status": "pending"}, handle)
    except FileExistsError:
        if json.loads(marker.read_text(encoding="utf-8")).get("status") == "liked":
            return "already_liked", "本机已点赞，未重复提交"
        return "unconfirmed", "本机已尝试点赞，结果未确认，未重复提交"
    try:
        prts.like(job_id)
    except prts.PrtsError as exc:
        return "unconfirmed", f"点赞未确认，{exc}。未自动重试"
    save_json(marker, {"status": "liked"})
    return "liked", "已为作业点赞"


def community_feedback(report: dict, detail: prts.JobSummary, stage: Stage, job_path: Path,
                       runtime: Path, *, enabled: bool) -> dict:
    """调用方只传 download_job 核验过的详情。任何反馈异常都不改变执行结果。"""
    job_id = detail.id
    try:
        if not enabled:
            status, message = "disabled", "自动点赞已关闭"
        elif not _confirmed(report, stage):
            status, message = "skipped", "本关未确认三星，未点赞"
        elif (type(job_id) is not int or job_id <= 0 or detail.stage_name not in (stage.stage_id, stage.prts_id)
              or json.loads(job_path.read_text(encoding="utf-8-sig")) != detail.content):
            status, message = "skipped", "无法确认作业来源或内容已变化，未点赞"
        else:
            status, message = _like_once(job_id, runtime)
    except Exception:  # 记录文件不可写、回执异常等都不应使已完成的战斗变成失败。
        status, message = "unconfirmed", "点赞或本地记录未确认，未自动重试"
    return {"job_id": job_id, "status": status, "message": message}
