"""按 box 找"能直接抄"的作业。CLI 与 GUI 共用同一套逻辑。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import prts
from .candidates import Candidate, rank, supports_difficulty
from .operators import OperatorTable, load_table
from .prts import query
from .roster import Roster, load_roster
from .stages import Stage, load_stages
from .training import Standards


@dataclass
class JobSearch:
    stage: Stage
    total: int
    candidates: list[Candidate]
    fetched: int = 0
    hidden_unproven: int = 0

    @property
    def direct(self) -> list[Candidate]:
        """无明确缺口，不需要借人。仍可能有建议演习或需要核对的候选。"""
        return [c for c in self.candidates if c.problems == 0]

    @property
    def direct_label(self) -> str:
        return "无需助战" if any(c.advice for c in self.direct) else "可直接抄"

    @property
    def borrowable(self) -> list[Candidate]:
        """只有一个编队项缺失或练度不足，可尝试借助战补齐。"""
        return [c for c in self.candidates if c.borrowable]

    @property
    def others(self) -> list[Candidate]:
        """存在多个待补齐的编队项。"""
        return [c for c in self.candidates if c.kind == "other"]

    @property
    def closest(self) -> Candidate | None:
        return self.candidates[0] if self.candidates else None


def download_job(candidate: Candidate, stage: Stage) -> prts.JobSummary:
    """执行或保存前核对作业站详情，避免搜索后作业变更导致选错关卡。"""
    job_id = candidate.summary.id
    detail = prts.get(job_id)
    if detail.id != job_id or detail.stage_name not in (stage.prts_id, stage.stage_id):
        raise prts.PrtsError(f"作业 #{job_id} 的详情与所选作业或关卡不一致，请重新搜索。")
    if not supports_difficulty(detail.difficulty, stage.difficulty):
        raise prts.PrtsError(f"作业 #{job_id} 不支持所选难度，请重新搜索。")
    actions = detail.content.get("actions")
    if not isinstance(actions, list) or not actions:
        raise prts.PrtsError(f"作业 #{job_id} 缺少动作，请选择其他作业。")
    return detail


def search_jobs(
    stage_text: str,
    box_path: str | Path,
    *,
    table_path: str | Path,
    stages_path: str | Path,
    difficulty: str | None = None,
    pages: int = 1,
    limit: int = 20,
    timeout: float = 30.0,
    proven: bool = True,
    standards: Standards | None = None,
) -> JobSearch:
    index = load_stages(stages_path)
    stage = index.resolve(stage_text, difficulty)
    if stage is None:
        raise ValueError(f"找不到关卡：{stage_text}" + (f"（难度 {difficulty}）" if difficulty else ""))

    roster = load_roster(box_path)
    table = load_table(table_path)
    return search_stage(stage, roster, table, pages=pages, limit=limit, timeout=timeout,
                        proven=proven, standards=standards)


def search_stage(
    stage: Stage, roster: Roster, table: OperatorTable, *,
    pages: int = 1, limit: int = 20, timeout: float = 30.0, proven: bool = True,
    standards: Standards | None = None,
) -> JobSearch:
    """各入口共用分页、去重、难度过滤和编队排序。"""
    summaries = []
    total = 0
    for page in range(1, max(1, pages) + 1):
        result = query(stage.prts_id, page=page, limit=max(1, limit), timeout=timeout)
        total = result.total or total
        summaries.extend(result.items)
        if not result.has_next:
            break

    seen: set[int] = set()
    unique = []
    hidden = 0
    for item in summaries:
        if item.id in seen:
            continue
        seen.add(item.id)
        if proven and item.not_enough_rating:
            hidden += 1
        elif supports_difficulty(item.difficulty, stage.difficulty):
            unique.append(item)
    candidates = rank(unique, roster, table, standards=standards)
    return JobSearch(stage=stage, total=total, candidates=candidates,
                     fetched=len(seen) - hidden, hidden_unproven=hidden)
