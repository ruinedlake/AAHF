"""作业候选排序：缺员最少 > 练度最稳 > 信息最全 > 评分最高。"""

from __future__ import annotations

from dataclasses import dataclass

from .analyze import Analysis, analyze
from .operators import OperatorTable
from .prts import JobSummary
from .roster import Roster
from .training import Standards


def supports_difficulty(flag: int | None, difficulty: str) -> bool:
    """作业 difficulty：1 普通、2 突袭、3 通用、0/None 未标（按通用处理）。"""
    if flag in (None, 0, 3):
        return True
    if difficulty == "FOUR_STAR":
        return flag == 2
    return flag == 1


@dataclass
class Candidate:
    summary: JobSummary
    analysis: Analysis

    @property
    def missing(self) -> int:
        return len(self.analysis.missing)

    @property
    def underleveled(self) -> int:
        return len(self.analysis.underleveled)

    @property
    def unknown(self) -> int:
        return len(self.analysis.unknown)

    @property
    def problems(self) -> int:
        """需要解决的编队项：缺员 + 练度不足。

        和 MAA 的口径一致：缺一个干员组、或一个干员练度不够，都算"一个问题"，
        都可能在编队时靠一个助战补上。
        """
        return self.missing + self.underleveled

    @property
    def kind(self) -> str:
        if self.problems == 0:
            return "direct"
        if self.problems == 1:
            return "borrow"
        return "other"

    @property
    def borrowable(self) -> bool:
        """MAA 的助战补“一个缺失/不可用的编组”，所以只有一个问题项时可借。"""
        return self.problems == 1

    @property
    def quality(self) -> float:
        """作业质量分：评分、好评率、点赞、浏览、评论都算上。

        `not_enough_rating`（票数不足）打三折——一个只有 1 个赞的"10 分"不该压过
        几百个赞的老作业。
        """
        summary = self.summary
        score = summary.rating_level * 10.0
        if summary.not_enough_rating:
            score *= 0.3
        score += summary.rating_ratio * 20.0
        score += min(summary.like, 100) * 0.5
        score -= min(summary.dislike, 30) * 1.5
        score += min(summary.views, 5000) / 500.0
        score += min(summary.comments_count, 10) * 2.0
        return round(score, 1)

    @property
    def proven(self) -> bool:
        """评分人数够了，质量分才算可信。"""
        return not self.summary.not_enough_rating

    @property
    def difficulty_label(self) -> str:
        return {1: "普通", 2: "突袭", 3: "通用"}.get(self.summary.difficulty, "未标")

    def supports(self, difficulty: str) -> bool:
        return supports_difficulty(self.summary.difficulty, difficulty)

    @property
    def sort_key(self) -> tuple:
        # 同等编队条件下优先推荐符合星级建议的作业，默认值不占助战位。
        return (self.problems, self.missing, self.underleveled, self.unknown,
                len(self.analysis.practice), len(self.analysis.verify),
                -self.quality, -self.summary.rating_level, -self.summary.views)

    @property
    def advice(self) -> str:
        if self.unknown:
            return "待核对练度"
        if self.analysis.practice:
            return self.analysis.practice_label
        if self.analysis.verify:
            return "默认待核对"
        return ""

    def verdict(self) -> str:
        if self.problems == 0:
            return self.advice or "可直抄"
        if self.borrowable:
            return f"借1人（{self.problem_names()}）" + (f" · {self.advice}" if self.advice else "")
        parts = []
        if self.missing:
            parts.append(f"缺{self.missing}")
        if self.underleveled:
            parts.append(f"练度{self.underleveled}")
        if self.unknown:
            parts.append(f"未知{self.unknown}")
        return "/".join(parts)

    def missing_names(self) -> str:
        return "、".join(item.name for item in self.analysis.missing)

    def problem_names(self) -> str:
        names = [item.name for item in self.analysis.missing]
        names.extend(name for name, _ in self.analysis.underleveled)
        return "、".join(names)


def rank(
    summaries: list[JobSummary], roster: Roster, table: OperatorTable, *, standards: Standards | None = None,
) -> list[Candidate]:
    candidates = [
        Candidate(summary=item, analysis=analyze(item.to_job(), roster, table, standards=standards))
        for item in summaries
    ]
    candidates.sort(key=lambda c: c.sort_key)
    return candidates
