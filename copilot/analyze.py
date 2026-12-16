"""把一份作业和一份 box 对起来：能抄 / 缺谁 / 换谁 / 哪里不确定。"""

from __future__ import annotations

from dataclasses import dataclass, field

from .model import Job, Oper
from .operators import OperatorTable
from .roster import Roster
from .substitute import Candidate, find_substitutes


@dataclass
class Missing:
    name: str
    kind: str  # "oper"（必选干员）| "group"（整组都没有）
    group_name: str | None = None
    note: str = ""
    alternatives: list[Candidate] = field(default_factory=list)


@dataclass
class Analysis:
    job: Job
    roster: Roster | None = None
    available: list[str] = field(default_factory=list)
    missing: list[Missing] = field(default_factory=list)
    underleveled: list[tuple[str, list[str]]] = field(default_factory=list)
    unknown: list[tuple[str, list[str]]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def playable(self) -> bool:
        """所有编队项均有足够的练度信息，并且满足已知要求。"""
        return not (self.missing or self.underleveled or self.unknown)

    def summary(self) -> str:
        return (
            f"可用 {len(self.available)} 人，缺员 {len(self.missing)} 处，"
            f"练度不足 {len(self.underleveled)} 人，信息未知 {len(self.unknown)} 人"
        )


def _check_oper(
    oper: Oper,
    roster: Roster,
    table: OperatorTable,
    analysis: Analysis,
    kind: str = "oper",
    group_name: str | None = None,
) -> None:
    if oper.name not in roster:
        analysis.missing.append(
            Missing(
                name=oper.name,
                kind=kind,
                group_name=group_name,
                note="未持有",
                alternatives=find_substitutes(oper.name, roster, table),
            )
        )
        return

    status, notes = roster.meets(oper.name, oper.requirements, skill=oper.skill)
    if status is False:
        analysis.underleveled.append((oper.name, notes))
    elif status is None:
        analysis.unknown.append((oper.name, notes))
        analysis.available.append(oper.name)
    else:
        analysis.available.append(oper.name)


def analyze(job: Job, roster: Roster, table: OperatorTable) -> Analysis:
    analysis = Analysis(job=job, roster=roster)

    for oper in job.opers:
        _check_oper(oper, roster, table, analysis)

    for group in job.groups:
        satisfied: list[str] = []
        unknown: list[tuple[str, list[str]]] = []
        underleveled: list[tuple[str, list[str]]] = []
        owned_names: list[str] = []
        for oper in group.opers:
            if oper.name not in roster:
                continue
            owned_names.append(oper.name)
            status, notes = roster.meets(oper.name, oper.requirements, skill=oper.skill)
            if status is True:
                satisfied.append(oper.name)
            elif status is None:
                unknown.append((oper.name, notes))
            else:
                underleveled.append((oper.name, notes))

        if satisfied:
            analysis.available.append(f"{satisfied[0]}（可选组「{group.name}」）")
            for other in satisfied[1:]:
                analysis.notes.append(
                    f"可选组「{group.name}」还有 {other} 可用，失败时可换"
                )
        elif unknown:
            analysis.unknown.append((group.name, [f"候选缺少练度信息：{'、'.join(n for n, _ in unknown)}"]))
            analysis.available.append(f"{unknown[0][0]}（可选组「{group.name}」，练度未知）")
        elif underleveled:
            detail = "；".join(f"{name}：{'、'.join(notes)}" if notes else name
                              for name, notes in underleveled)
            analysis.underleveled.append((group.name, [detail]))
        else:
            missing = Missing(
                name="、".join(op.name for op in group.opers) or group.name,
                kind="group",
                group_name=group.name,
                note="该组候选均未持有",
            )
            seen: set[str] = set()
            for op in group.opers:
                for cand in find_substitutes(op.name, roster, table):
                    if cand.operator.name not in seen:
                        seen.add(cand.operator.name)
                        missing.alternatives.append(cand)
            missing.alternatives.sort(key=lambda c: -c.score)
            analysis.missing.append(missing)

    if analysis.missing:
        analysis.notes.append("存在缺员：直接执行会失败，先按替代建议改作业，再用演习验证")
    if analysis.underleveled:
        analysis.notes.append("练度不足：即使干员对得上，也可能因为面板/技能等级失败")
    if analysis.unknown:
        analysis.notes.append("box 缺少技能/模组信息：建议用一图流同步后重新分析")

    return analysis
