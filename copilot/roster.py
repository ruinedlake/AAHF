"""box（干员持有与练度）的读取与匹配。

数据来源可以是：
1. MAA「干员识别」导出的 JSON（字段名各版本略有差异，这里做宽松解析）；
2. 森空岛扫码或一图流同步的练度数据；
3. 手写的简化格式：`[{"name": "桃金娘", "elite": 2, "level": 60}]`。

原则：**宁可标"未知"，也不要猜**。缺失的字段一律当作未知，不参与判定，
避免"看起来能抄、实际抄不了"。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

# MAA 的 module 是分支编号，顺序与游戏数据中的 sortId 不同。
# https://docs.maa.plus/zh-cn/protocol/copilot-schema.html
MODULE_BRANCHES = {1: "X", 2: "Y", 3: "A", 4: "D", 5: "B"}
_GREEK_BRANCHES = {"Χ": "X", "Υ": "Y", "Γ": "Y", "Α": "A", "Δ": "D", "Β": "B"}


def module_requirement(requirements: dict) -> tuple[str, int] | None:
    """指定分支时默认要求已开启。0 为不带模组，-1 为不作要求。"""
    number = requirements.get("module")
    if type(number) is not int or number not in MODULE_BRANCHES:
        return None
    level = requirements.get("module_level")
    if level is not None and (type(level) is not int or not -1 <= level <= 3):
        return None
    return MODULE_BRANCHES[number], max(1, level or 1)


def _module_levels(item: dict) -> dict[str, int] | None:
    equips = item.get("equips")
    if not isinstance(equips, list):
        # 手填 BOX 只有同时写明分支和等级时，才能匹配指定分支。
        branch, level = item.get("module"), item.get("module_level")
        if type(branch) is int and branch in MODULE_BRANCHES and type(level) is int and 0 <= level <= 3:
            return {MODULE_BRANCHES[branch]: level}
        return None
    levels = {}
    for equip in equips:
        if not isinstance(equip, dict):
            continue
        key, level = equip.get("type") or equip.get("id"), equip.get("level")
        if not isinstance(key, str) or type(level) is not int or not 0 <= level <= 3:
            continue
        key = key.strip()
        if len(key) == 1:
            key = _GREEK_BRANCHES.get(key.upper(), key.upper())
        # 仅有 ID 时保留可用信息供生成参考，不能按 ID 序号猜测分支。
        if key in MODULE_BRANCHES.values() or re.fullmatch(r"Z|uniequip_[a-zA-Z0-9_]+", key):
            levels[key] = level
    return levels


@dataclass
class Owned:
    name: str
    elite: int | None = None
    level: int | None = None
    potential: int | None = None
    skill_level: int | None = None
    masteries: dict[str, int] = field(default_factory=dict)
    module: int | None = None
    skill_mastery_levels: tuple[int | None, ...] | None = None
    module_levels: dict[str, int] | None = None
    rarity: int | None = None

    def describe(self) -> str:
        parts = []
        if self.elite is not None:
            parts.append(f"精{self.elite}")
        if self.level is not None:
            parts.append(f"Lv{self.level}")
        if self.potential is not None:
            parts.append(f"潜{self.potential}")
        if self.skill_level is not None:
            parts.append(f"技能{self.skill_level}")
        return " ".join(parts) or "练度未知"


class Roster:
    def __init__(self, operators: Iterable[Owned] = ()):
        self._ops: dict[str, Owned] = {}
        for op in operators:
            if op.name:
                self._ops[op.name] = op

    def __contains__(self, name: str) -> bool:
        return name in self._ops

    def __len__(self) -> int:
        return len(self._ops)

    def __iter__(self):
        return iter(self._ops.values())

    def get(self, name: str) -> Owned | None:
        return self._ops.get(name)

    @property
    def names(self) -> set[str]:
        return set(self._ops)

    def meets(
        self, name: str, requirements: dict[str, Any] | None, *, skill: int = 0,
    ) -> tuple[bool | None, list[str]]:
        """检查是否满足作业的练度要求。

        返回 (是否满足, 说明)。None 表示"信息不足，无法判断"。
        """
        owned = self._ops.get(name)
        if owned is None:
            return False, ["未持有"]

        requirements = requirements or {}
        notes: list[str] = []
        unknown = False

        # 技能槽的解锁条件独立于作者填写的等级，也不改变比较等级时所对应的阶段。
        if skill in (2, 3):
            if owned.elite is None:
                unknown = True
                notes.append(f"精英阶段未知，无法确认技能 {skill} 是否解锁")
            elif owned.elite < skill - 1:
                return False, [f"技能 {skill} 需要精{skill - 1}"]

        elite_need = requirements.get("elite")
        level_need = requirements.get("level")
        # 晋升后等级从 1 重新计算。作业指定阶段时，仅在同一阶段比较等级。
        if elite_need in (0, 1, 2) and owned.elite != elite_need:
            # 精零本身没有门槛。阶段未知且等级偏低时，干员也可能已经晋升。
            if owned.elite is None and elite_need == 0 and (level_need or 0) > (owned.level or 0):
                unknown = True
                notes.append(f"精英阶段未知，无法确认是否满足精零 {level_need} 级")
            level_need = None

        skill_need = requirements.get("skill_level")
        skill_level = owned.skill_level
        mastery_levels = owned.skill_mastery_levels
        if mastery_levels is not None and skill_need and skill_need > 7:
            mastery = mastery_levels[skill - 1] if 0 < skill <= len(mastery_levels) else None
            skill_level = skill_level + mastery if skill_level is not None and mastery is not None else None

        checks = (
            ("elite", owned.elite, elite_need),
            ("level", owned.level, level_need),
            ("potential", owned.potential, requirements.get("potential", requirements.get("potentiality"))),
            ("skill_level", skill_level, skill_need),
        )
        for label, have, need in checks:
            if need in (None, 0, -1):
                continue
            if have is None:
                unknown = True
                notes.append(f"{label} 未知（要求 {need}）")
                continue
            if have < need:
                return False, notes + [f"{label} 不足：{have} < {need}"]

        required = module_requirement(requirements)
        if required:
            branch, minimum = required
            level = (owned.module_levels or {}).get(branch)
            if level is None:
                unknown = True
                notes.append(f"{branch} 模组未知（要求至少 {minimum} 级）")
            elif level < minimum:
                actual = "未开启" if level == 0 else f"只有 {level} 级"
                return False, notes + [f"{branch} 模组{actual}，要求至少 {minimum} 级"]
        elif requirements.get("module") not in (None, 0, -1):
            unknown = True
            notes.append("无法识别作业要求的模组分支或等级")

        return (None if unknown else True), notes


def _pick(d: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in d and d[key] not in ("", None):
            return d[key]
    return None


def _to_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _parse_one(item: Any) -> Owned | None:
    if isinstance(item, str):
        return Owned(name=item.strip())
    if not isinstance(item, dict):
        return None
    if "own" in item:
        own = item.get("own")
        if own is False or own == 0 or (
            isinstance(own, str) and own.strip().lower() in ("0", "false", "no", "未持有")
        ):
            return None
    name = _pick(item, "name", "char_name", "charName", "oper_name", "operator", "干员", "名称")
    if not name:
        return None
    masteries = _pick(item, "masteries", "skills", "专精") or {}
    if isinstance(masteries, list):
        masteries = {
            str(m.get("skill", m.get("name", m.get("id", i)))): _to_int(m.get("level", m.get("mastery"))) or 0
            for i, m in enumerate(masteries)
            if isinstance(m, dict)
        }
    if not isinstance(masteries, dict):
        masteries = {}
    maa_masteries = None
    if "mainSkillLevel" in item:
        skills = item.get("skills")
        maa_masteries = () if not isinstance(skills, list) else tuple(
            _to_int(entry.get("level")) if isinstance(entry, dict) else None for entry in skills
        )
    return Owned(
        name=str(name).strip(),
        elite=_to_int(_pick(item, "elite", "evolve", "phase", "elite_level", "精英化")),
        level=_to_int(_pick(item, "level", "lv", "等级")),
        potential=_to_int(_pick(item, "potential", "pot", "潜能")),
        skill_level=_to_int(_pick(item, "skill_level", "mainSkillLevel", "skillLevel", "技能等级")),
        masteries={str(k): _to_int(v) or 0 for k, v in masteries.items()},
        module=_to_int(_pick(item, "module", "module_level", "模组")),
        skill_mastery_levels=maa_masteries,
        module_levels=_module_levels(item),
        rarity=_to_int(item.get("rarity")),
    )


def load_roster(path: str | Path) -> Roster:
    raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))

    if isinstance(raw, dict):
        if isinstance(raw.get("own_opers"), list) and raw.get("done") is False:
            raise ValueError(f"MAA 干员识别尚未完成：{path}")
        for key in ("own_opers", "operators", "chars", "data", "operBox", "oper_box", "list"):
            if isinstance(raw.get(key), list):
                raw = raw[key]
                break
        else:
            # 兜底：{"桃金娘": {...}} 形式
            if all(isinstance(v, dict) for v in raw.values()) and raw:
                items = []
                for name, value in raw.items():
                    value = dict(value)
                    value.setdefault("name", name)
                    items.append(value)
                raw = items
            else:
                raise ValueError(f"无法识别的 box 格式：{path}")

    if not isinstance(raw, list):
        raise ValueError(f"无法识别的 box 格式：{path}")

    ops = [op for op in (_parse_one(item) for item in raw) if op is not None]
    return Roster(ops)
