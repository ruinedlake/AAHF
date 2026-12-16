"""用 MaaCore 演习生成的草稿并保存运行报告。"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from uuid import uuid4

from .box import save_json
from .generate import GeneratedJob, save_generated
from .maa_run import run_copilot


def run_generated_practice(result: GeneratedJob, runtime: Path, maa_dir: Path, stop_event: Event,
                           root: Path | None = None) -> dict:
    """保存本次演习的作业和结果，供之后核对。"""
    runtime = runtime.expanduser().resolve()
    started = datetime.now(timezone.utc)
    name = f"{started:%Y%m%dT%H%M%SZ}-{uuid4().hex}.json"
    job = save_generated(result, runtime / "generated" / name)
    path = runtime / "maa-runs" / name
    report = {
        "job": str(job),
        "report_path": str(path),
        "started_at": started.isoformat(),
        "stage_name": result.job.stage_name,
        "mode": "practice",
        "maa_status": "not_started",
        "outcome": "unknown",
        "stars": None,
        "actions": [],
        "error": None,
    }
    save_json(path, report)
    if stop_event.is_set():
        report.update(maa_status="stopped", error="用户停止了演习。")
    else:
        try:
            report.update(run_copilot(
                job, maa_dir, runtime / "maa", 900,
                navigate=False, formation=True, support_unit_usage=0, stop_event=stop_event,
                root=root,
            ))
        except (OSError, RuntimeError, ValueError, ImportError) as exc:
            report["error"] = str(exc)
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    try:
        save_json(path, report)
    except OSError as exc:
        report["report_error"] = f"结果报告写入失败。{exc}"
    return report
