"""关卡代号解析：把「1-7」这种东西变成 prts.plus 认识的内部 ID。

关卡的坑：
- 显示代号不唯一：`1-7` 同时有普通（NORMAL）和突袭/磨难（FOUR_STAR），
  内部 ID 分别是 `main_01-07` 和 `main_01-07#f#`；
- 作业站只认内部 ID，且 `levelKeyword` 传错会返回**全部**关卡，必须校验。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

DIFFICULTY_ALIASES = {
    "normal": "NORMAL",
    "普通": "NORMAL",
    "标准": "NORMAL",
    "four_star": "FOUR_STAR",
    "突袭": "FOUR_STAR",
    "磨难": "FOUR_STAR",
    "hard": "FOUR_STAR",
}


def job_difficulty(flag: object, override: str | None = None) -> str | None:
    """显式难度优先。仅突袭作业常用普通关卡 ID，通用作业则按关卡本身解析。"""
    if override:
        difficulty = DIFFICULTY_ALIASES.get(override.strip().lower())
        if difficulty is None:
            raise ValueError("未知难度，请使用 normal 或 four_star。")
        return difficulty
    return "FOUR_STAR" if flag == 2 else None


@dataclass(frozen=True)
class Stage:
    stage_id: str
    code: str
    name: str
    difficulty: str
    zone_id: str = ""
    level_id: str = ""
    stage_type: str = ""

    def describe(self) -> str:
        diff = "突袭/磨难" if self.difficulty == "FOUR_STAR" else "普通"
        if self.is_campaign:
            return f"剿灭「{self.name}」（{self.stage_id}）"
        return f"{self.code}「{self.name}」{diff}（{self.stage_id}）"

    @property
    def is_campaign(self) -> bool:
        return self.stage_type == "CAMPAIGN" or self.stage_id.startswith("camp_")

    @property
    def prts_id(self) -> str:
        """作业站的普通和突袭作业共用普通关卡 ID。"""
        return self.stage_id.removesuffix("#f#")


class StageIndex:
    def __init__(self, stages: list[Stage]):
        self._stages = stages
        self._by_id = {stage.stage_id: stage for stage in stages}
        self._by_code: dict[str, list[Stage]] = {}
        self._by_name: dict[str, list[Stage]] = {}
        for stage in stages:
            self._by_code.setdefault(stage.code.upper(), []).append(stage)
            self._by_name.setdefault(stage.name, []).append(stage)

    def __len__(self) -> int:
        return len(self._stages)

    def resolve(self, text: str, difficulty: str | None = None) -> Stage | None:
        """按内部 ID / 显示代号 / 中文名解析。返回 None 表示找不到或存在歧义。"""
        query = (text or "").strip()
        if not query:
            return None
        want = DIFFICULTY_ALIASES.get(str(difficulty).strip().lower()) if difficulty else None
        if difficulty and want is None:
            return None

        if query in self._by_id:
            stage = self._by_id[query]
            if not want or stage.difficulty == want:
                return stage
            target_id = stage.prts_id + ("#f#" if want == "FOUR_STAR" else "")
            target = self._by_id.get(target_id)
            return target if target and target.difficulty == want else None

        pool = self._by_code.get(query.upper()) or self._by_name.get(query) or []
        if not pool:
            return None
        if want:
            for stage in pool:
                if stage.difficulty == want:
                    return stage
            return None
        if len(pool) == 1:
            return pool[0]
        for stage in pool:
            if stage.difficulty == "NORMAL":
                return stage
        return None

    def options(self, text: str) -> list[Stage]:
        query = (text or "").strip()
        return self._by_id.get(query) and [self._by_id[query]] or (
            self._by_code.get(query.upper()) or self._by_name.get(query) or []
        )

    def get(self, stage_id: str) -> Stage | None:
        return self._by_id.get(stage_id)

    def all(self) -> list[Stage]:
        return list(self._stages)

    def campaigns(self) -> list[Stage]:
        """全部剿灭关卡，按 zoneId、stageId 排序。"""
        return sorted(
            (stage for stage in self._stages if stage.is_campaign),
            key=lambda stage: (stage.zone_id, stage.stage_id),
        )


def load_stages(path: str | Path) -> StageIndex:
    raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    stages = [
        Stage(
            stage_id=str(item.get("stageId", "")),
            code=str(item.get("code") or ""),
            name=str(item.get("name") or ""),
            difficulty=str(item.get("difficulty") or "NORMAL"),
            zone_id=str(item.get("zoneId") or ""),
            level_id=str(item.get("levelId") or ""),
            stage_type=str(item.get("stageType") or ""),
        )
        for item in raw
        if item.get("stageId")
    ]
    return StageIndex(stages)
