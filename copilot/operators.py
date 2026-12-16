"""干员主数据（职业、分支、阻挡、费用、稀有度）。

数据来自 Kengxxiao/ArknightsGameData 的 `character_table.json`，
用 `scripts/trim_operators.py` 裁剪成 `data/operators.json`，避免把 10MB 原始表塞进仓库。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

PROFESSION_CN = {
    "PIONEER": "先锋",
    "WARRIOR": "近卫",
    "TANK": "重装",
    "SNIPER": "狙击",
    "CASTER": "术师",
    "MEDIC": "医疗",
    "SUPPORT": "辅助",
    "SPECIAL": "特种",
}


@dataclass(frozen=True)
class Operator:
    id: str
    name: str
    profession: str
    sub_profession: str
    rarity: int
    block: int
    cost: int
    range_id: str = ""
    trait: str = ""

    @property
    def profession_cn(self) -> str:
        return PROFESSION_CN.get(self.profession, self.profession)

    def describe(self) -> str:
        return f"{self.name}（{self.profession_cn} {self.rarity}★ 费用{self.cost} 阻挡{self.block}）"


class OperatorTable:
    def __init__(self, operators: list[Operator]):
        self._by_name = {op.name: op for op in operators}
        self._by_id = {op.id: op for op in operators}

    def __len__(self) -> int:
        return len(self._by_name)

    def __iter__(self) -> Iterator[Operator]:
        return iter(self._by_name.values())

    def by_name(self, name: str) -> Operator | None:
        return self._by_name.get(name)

    def by_id(self, char_id: str) -> Operator | None:
        return self._by_id.get(char_id)


def _rarity(value: Any) -> int:
    if isinstance(value, int):
        return value + 1
    text = str(value or "").upper().replace("TIER_", "")
    try:
        return int(text)
    except ValueError:
        return 0


def _trait(item: dict[str, Any]) -> str:
    candidates = (item.get("trait") or {}).get("candidates") or []
    if candidates and isinstance(candidates[0], dict):
        return str(candidates[0].get("description") or "").strip()
    return ""


def _from_trimmed(item: dict[str, Any]) -> Operator | None:
    name = item.get("name")
    if not name:
        return None
    return Operator(
        id=str(item.get("id", "")),
        name=str(name),
        profession=str(item.get("profession", "")),
        sub_profession=str(item.get("sub_profession", "")),
        rarity=int(item.get("rarity", 0) or 0),
        block=int(item.get("block", 0) or 0),
        cost=int(item.get("cost", 0) or 0),
        range_id=str(item.get("range_id", "")),
        trait=str(item.get("trait", "")),
    )


def _from_raw(char_id: str, item: dict[str, Any]) -> Operator | None:
    name = item.get("name")
    if not name or item.get("isNotObtainable"):
        return None
    return Operator(
        id=char_id,
        name=str(name),
        profession=str(item.get("profession", "")),
        sub_profession=str(item.get("subProfessionId", "")),
        rarity=_rarity(item.get("rarity")),
        block=int(item.get("block", 0) or 0),
        cost=int(item.get("cost", 0) or 0),
        range_id=str(item.get("rangeId", "") or ""),
        trait=_trait(item),
    )


def load_table(path: str | Path) -> OperatorTable:
    raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    ops: list[Operator] = []
    if isinstance(raw, list):
        ops = [op for op in (_from_trimmed(item) for item in raw) if op]
    elif isinstance(raw, dict):
        ops = [op for op in (_from_raw(cid, item) for cid, item in raw.items()) if op]
    else:
        raise ValueError(f"无法识别的干员表格式：{path}")
    return OperatorTable(ops)
