"""未注明练度时使用的本地推荐标准，只影响作业分析，不改作业内容。"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from .box import save_json


@dataclass(frozen=True)
class Standard:
    elite: int
    level: int
    skill_level: int

    def describe(self) -> str:
        return f"精{self.elite} Lv{self.level} 技能{self.skill_level}"


Standards = dict[int, Standard]
DEFAULTS: Standards = {
    3: Standard(1, 55, 7),
    4: Standard(2, 1, 7),
    5: Standard(2, 40, 7),
    6: Standard(2, 60, 7),
}
MAX_LEVELS = {3: (40, 55), 4: (45, 60, 70), 5: (50, 70, 80), 6: (50, 80, 90)}
CONFIG = Path("config") / "training.local.json"


def validate_standards(standards: Standards) -> None:
    if standards.keys() != DEFAULTS.keys():
        raise ValueError("请填写三星至六星的练度标准。")
    for stars, rule in standards.items():
        levels = MAX_LEVELS[stars]
        if type(rule.elite) is not int or not 0 <= rule.elite < len(levels):
            raise ValueError(f"{stars} 星干员的精英阶段无效。")
        maximum = levels[rule.elite]
        if type(rule.level) is not int or not 1 <= rule.level <= maximum:
            raise ValueError(f"{stars} 星精{rule.elite}的等级须在 1 到 {maximum} 之间。")
        skill_max = 4 if rule.elite == 0 else 7
        if type(rule.skill_level) is not int or not 1 <= rule.skill_level <= skill_max:
            raise ValueError(f"{stars} 星精{rule.elite}的技能等级须在 1 到 {skill_max} 之间。")


def load_standards(root: Path) -> Standards:
    path = root / CONFIG
    if not path.is_file():
        return DEFAULTS.copy()
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        standards = {stars: Standard(**raw[str(stars)]) for stars in DEFAULTS}
        validate_standards(standards)
        return standards
    except (TypeError, KeyError, ValueError) as exc:
        raise ValueError("本地练度标准格式无效，请在「练度标准」中恢复默认并保存。") from exc


def save_standards(root: Path, standards: Standards) -> None:
    validate_standards(standards)
    save_json(root / CONFIG, {str(stars): asdict(rule) for stars, rule in standards.items()})
