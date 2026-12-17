"""对比作业与 BOX。缺员和明确的练度要求决定助战，星级建议只用于提示和排序。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .model import Job, Oper
from .operators import OperatorTable
from .roster import Roster
from .substitute import Candidate, find_substitutes
from .training import DEFAULTS, Standard, Standards


@dataclass
class Missing:
    name: str
    kind: str  # "oper"（必选干员）| "group"（整组都没有）
    group_name: str | None = None
    note: str = ""
    alternatives: list[Candidate] = field(default_factory=list)


# 可选组优先选符合要求的成员。只有整个组都无法满足明确条件时才考虑助战。
_PREFERENCE = ("ok", "verify", "practice", "unknown", "under", "missing")
STATUS_LABELS = {
    "ok": "可", "verify": "待核对", "practice": "建议演习",
    "unknown": "未知", "under": "练度不足", "missing": "缺员",
}


@dataclass
class OperCheck:
    oper: Oper
    status: str
    notes: list[str]
    standard: Standard | None = None


@dataclass
class Slot:
    name: str
    group: bool
    choices: list[OperCheck]

    @property
    def best(self) -> OperCheck | None:
        return min(self.choices, key=lambda c: _PREFERENCE.index(c.status), default=None)


@dataclass
class Analysis:
    job: Job
    roster: Roster | None = None
    available: list[str] = field(default_factory=list)
    missing: list[Missing] = field(default_factory=list)
    underleveled: list[tuple[str, list[str]]] = field(default_factory=list)
    unknown: list[tuple[str, list[str]]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    slots: list[Slot] = field(default_factory=list)
    practice: list[str] = field(default_factory=list)
    verify: list[str] = field(default_factory=list)

    @property
    def is_campaign(self) -> bool:
        return str(self.job.stage_name).startswith("camp_")

    @property
    def practice_label(self) -> str:
        return "低于建议" if self.is_campaign else STATUS_LABELS["practice"]

    def label(self, check: OperCheck) -> str:
        if check.status == "ok" and check.standard:
            return "符合建议"
        if check.status == "practice":
            return self.practice_label
        return STATUS_LABELS[check.status]

    @property
    def playable(self) -> bool:
        """只判断能否满足明确要求。按星级估计的建议不阻止演习。"""
        return not (self.missing or self.underleveled or self.unknown)

    def summary(self) -> str:
        return (
            f"可用 {len(self.available)} 人，缺员 {len(self.missing)} 处，"
            f"练度不足 {len(self.underleveled)} 人，信息未知 {len(self.unknown)} 人，"
            f"{self.practice_label} {len(self.practice)} 处，默认练度待核对 {len(self.verify)} 处"
        )


def _check_oper(oper: Oper, roster: Roster, table: OperatorTable, standards: Standards) -> OperCheck:
    owned = roster.get(oper.name)
    standard = None
    # 部分填写也以作者为准。精零和不带模组是有意义的 0，其他数值项的 0 表示不限。
    requirements = oper.requirements or {}
    if not any(value not in (None, -1) and (value != 0 or key in ("elite", "module"))
               for key, value in requirements.items()):
        info = table.by_name(oper.name)
        rarity = (info.rarity if info else 0) or (owned.rarity if owned else None)
        standard = standards.get(rarity)
    if owned is None:
        return OperCheck(oper, "missing", ["未持有"], standard)

    # 即使没有 requirements，也要先确认所选技能能解锁。
    met, notes = roster.meets(oper.name, oper.requirements, skill=oper.skill)
    if met is not True:
        return OperCheck(oper, "unknown" if met is None else "under", notes, standard)
    if standard:
        met, notes = roster.meets(oper.name, asdict(standard))
        if met is not True:
            return OperCheck(oper, "verify" if met is None else "practice", notes, standard)
    return OperCheck(oper, "ok", [], standard)


def _missing(slot: Slot, roster: Roster, table: OperatorTable) -> Missing:
    if not slot.group:
        return Missing(slot.name, "oper", note="未持有", alternatives=find_substitutes(slot.name, roster, table))

    names = [check.oper.name for check in slot.choices]
    missing = Missing("、".join(names) or slot.name, "group", slot.name, "该组候选均未持有")
    seen = set()
    for name in names:
        for cand in find_substitutes(name, roster, table):
            if cand.operator.name not in seen:
                seen.add(cand.operator.name)
                missing.alternatives.append(cand)
    missing.alternatives.sort(key=lambda c: -c.score)
    return missing


def analyze(job: Job, roster: Roster, table: OperatorTable, *, standards: Standards | None = None) -> Analysis:
    analysis = Analysis(job=job, roster=roster)
    rules = DEFAULTS if standards is None else standards
    for op in job.opers:
        analysis.slots.append(Slot(op.name, False, [_check_oper(op, roster, table, rules)]))
    for group in job.groups:
        analysis.slots.append(Slot(group.name, True, [_check_oper(op, roster, table, rules) for op in group.opers]))

    for slot in analysis.slots:
        best = slot.best
        if best is None or best.status == "missing":
            analysis.missing.append(_missing(slot, roster, table))
            continue
        if best.status in ("under", "unknown"):
            notes = best.notes
            if slot.group:
                notes = [f"{c.oper.name}：{'、'.join(c.notes)}" for c in slot.choices if c.status == best.status]
            if best.status == "under":
                analysis.underleveled.append((slot.name, notes))
                continue
            analysis.unknown.append((slot.name, notes))

        name = best.oper.name
        if slot.group:
            name += f"（可选组「{slot.name}」）"
            for other in slot.choices:
                if other is not best and other.status == "ok":
                    analysis.notes.append(f"可选组「{slot.name}」还有 {other.oper.name} 可用，失败时可换")
        analysis.available.append(name)
        if best.status == "practice":
            analysis.practice.append(name)
        elif best.status == "verify":
            analysis.verify.append(name)

    if analysis.missing:
        analysis.notes.append("有干员缺失，请先核对助战或替代方案。")
    if analysis.underleveled:
        analysis.notes.append("练度不足：即使干员对得上，也可能因为面板/技能等级失败")
    if analysis.unknown:
        analysis.notes.append("BOX 缺少作业要求的练度信息，建议同步后重新分析")
    return analysis
