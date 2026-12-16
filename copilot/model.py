"""MAA Copilot 作业数据模型。

对齐 https://prts.plus 与 MAA `docs/zh-cn/protocol/copilot-schema.md`。
只覆盖作业生成/改写需要的最小字段集，未知字段原样保留在 `extra` 里。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# 中英文动作名 -> 规范英文名
ACTION_ALIASES = {
    "部署": "Deploy",
    "技能": "Skill",
    "撤退": "Retreat",
    "二倍速": "SpeedUp",
    "子弹时间": "BulletTime",
    "技能用法": "SkillUsage",
    "打印": "Output",
    "摆完挂机": "SkillDaemon",
    "移动镜头": "MoveCamera",
    "重置全局计时器": "ResetStopwatch",
    "点击": "Click",
    "滑动": "Swipe",
    "设置单位坐标": "SetUnitLocation",
}

ACTION_TYPES = set(ACTION_ALIASES.values())

DIRECTION_ALIASES = {
    "右": "Right",
    "向右": "Right",
    "right": "Right",
    "左": "Left",
    "向左": "Left",
    "left": "Left",
    "上": "Up",
    "向上": "Up",
    "up": "Up",
    "下": "Down",
    "向下": "Down",
    "down": "Down",
}


def norm_action_type(value: str | None) -> str:
    if not value:
        return "Deploy"
    return ACTION_ALIASES.get(value, value)


def norm_direction(value: str | None) -> str | None:
    if value is None:
        return None
    return DIRECTION_ALIASES.get(value.strip().lower(), DIRECTION_ALIASES.get(value.strip(), value))


@dataclass
class Oper:
    name: str
    skill: int = 0
    skill_usage: int = 0
    skill_times: int = 1
    requirements: dict[str, Any] | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Oper":
        known = {"name", "skill", "skill_usage", "skill_times", "requirements"}
        return cls(
            name=d.get("name", ""),
            skill=int(d.get("skill", 0) or 0),
            skill_usage=int(d.get("skill_usage", 0) or 0),
            skill_times=int(d.get("skill_times", 1) or 1),
            requirements=d.get("requirements"),
            extra={k: v for k, v in d.items() if k not in known},
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"name": self.name}
        if self.skill:
            out["skill"] = self.skill
        if self.skill_usage:
            out["skill_usage"] = self.skill_usage
        if self.skill_usage == 2:
            out["skill_times"] = self.skill_times
        if self.requirements:
            out["requirements"] = self.requirements
        out.update(self.extra)
        return out


@dataclass
class Group:
    name: str
    opers: list[Oper] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Group":
        return cls(name=d.get("name", ""), opers=[Oper.from_dict(o) for o in d.get("opers", [])])

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "opers": [o.to_dict() for o in self.opers]}


@dataclass
class Action:
    type: str = "Deploy"
    name: str | None = None
    location: list[int] | None = None
    direction: str | None = None
    costs: int | None = None
    kills: int | None = None
    cost_changes: int | None = None
    elapsed_time: int | None = None
    timeout: int | None = None
    doc: str | None = None
    distance: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Action":
        known = {
            "type", "name", "location", "direction", "costs", "kills",
            "cost_changes", "elapsed_time", "timeout", "doc", "distance",
        }
        loc = d.get("location")
        return cls(
            type=norm_action_type(d.get("type")),
            name=d.get("name"),
            location=list(loc) if isinstance(loc, (list, tuple)) else None,
            direction=norm_direction(d.get("direction")),
            costs=d.get("costs"),
            kills=d.get("kills"),
            cost_changes=d.get("cost_changes"),
            elapsed_time=d.get("elapsed_time"),
            timeout=d.get("timeout"),
            doc=d.get("doc"),
            distance=d.get("distance"),
            extra={k: v for k, v in d.items() if k not in known},
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"type": self.type}
        for key in ("name", "location", "direction", "costs", "kills",
                    "cost_changes", "elapsed_time", "timeout", "doc", "distance"):
            value = getattr(self, key)
            if value is not None:
                out[key] = value
        out.update(self.extra)
        return out


@dataclass
class Job:
    stage_name: str
    opers: list[Oper] = field(default_factory=list)
    groups: list[Group] = field(default_factory=list)
    actions: list[Action] = field(default_factory=list)
    doc: dict[str, Any] | None = None
    minimum_required: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Job":
        known = {"stage_name", "opers", "groups", "actions", "doc", "minimum_required"}
        return cls(
            stage_name=d.get("stage_name", ""),
            opers=[Oper.from_dict(o) for o in d.get("opers", [])],
            groups=[Group.from_dict(g) for g in d.get("groups", [])],
            actions=[Action.from_dict(a) for a in d.get("actions", [])],
            doc=d.get("doc"),
            minimum_required=d.get("minimum_required"),
            extra={k: v for k, v in d.items() if k not in known},
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "stage_name": self.stage_name,
            "opers": [o.to_dict() for o in self.opers],
        }
        if self.groups:
            out["groups"] = [g.to_dict() for g in self.groups]
        out["actions"] = [a.to_dict() for a in self.actions]
        if self.doc:
            out["doc"] = self.doc
        if self.minimum_required:
            out["minimum_required"] = self.minimum_required
        out.update(self.extra)
        return out

    @property
    def duration_note(self) -> str:
        """粗略描述轴的触发方式，便于报告里说明。"""
        kinds = {a.type for a in self.actions}
        if "ResetStopwatch" in kinds:
            return "绝对时间轴（elapsed_time）"
        if any(a.cost_changes is not None for a in self.actions):
            return "费用变化轴（cost_changes）"
        if any(a.costs is not None for a in self.actions):
            return "费用轴（costs）"
        if any(a.kills is not None for a in self.actions):
            return "击杀轴（kills）"
        return "无等待条件（立即执行）"


def load_job(path: str | Path) -> Job:
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    return Job.from_dict(data)


def save_job(job: Job, path: str | Path) -> None:
    Path(path).write_text(
        json.dumps(job.to_dict(), ensure_ascii=False, indent=4),
        encoding="utf-8",
    )
