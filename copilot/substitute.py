"""缺员替代建议。

不是"同职业就换"，而是按分支、阻挡、费用、稀有度做一个粗排，
并明确写出匹配点和风险点——最终仍然要靠演习验证。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .operators import Operator, OperatorTable
from .roster import Roster


@dataclass
class Candidate:
    operator: Operator
    score: int
    reasons: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)

    def describe(self) -> str:
        parts = [self.operator.describe(), "、".join(self.reasons) or "无明显匹配点"]
        if self.risks:
            parts.append("风险：" + "、".join(self.risks))
        return "；".join(parts)


def _score(target: Operator, other: Operator) -> tuple[int, list[str], list[str]]:
    score = 0
    reasons: list[str] = []
    risks: list[str] = []

    if other.sub_profession and other.sub_profession == target.sub_profession:
        score += 60
        reasons.append("同分支")
    elif other.profession == target.profession:
        score += 25
        reasons.append("同职业")
    else:
        return -1, [], []

    if other.block == target.block:
        score += 10
        reasons.append("阻挡一致")
    elif abs(other.block - target.block) == 1:
        score += 3
        risks.append(f"阻挡 {target.block}→{other.block}")
    else:
        risks.append(f"阻挡差异大 {target.block}→{other.block}")

    cost_delta = other.cost - target.cost
    score += max(0, 12 - 3 * abs(cost_delta))
    if cost_delta:
        reasons.append(f"费用{cost_delta:+d}")

    rarity_delta = other.rarity - target.rarity
    score += max(0, 6 - 2 * abs(rarity_delta))

    if other.range_id and target.range_id and other.range_id != target.range_id:
        risks.append("攻击范围不同")

    return score, reasons, risks


def find_substitutes(
    target_name: str,
    roster: Roster,
    table: OperatorTable,
    top_n: int = 3,
    min_score: int = 40,
) -> list[Candidate]:
    target = table.by_name(target_name)
    if target is None:
        return []

    results: list[Candidate] = []
    for name in roster.names:
        other = table.by_name(name)
        if other is None or other.name == target.name:
            continue
        score, reasons, risks = _score(target, other)
        if score < min_score:
            continue
        results.append(Candidate(other, score, reasons, risks))

    results.sort(key=lambda c: (-c.score, c.operator.cost, c.operator.name))
    return results[:top_n]
