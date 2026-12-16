"""在参考作业上生成单人替换草稿。"""

from copy import deepcopy
from typing import Any

from .model import norm_action_type
from .operators import OperatorTable


NAMED_ACTIONS = {"Deploy", "Skill", "SkillUsage", "Retreat", "BulletTime", "SetUnitLocation"}


def replace_operator(
    reference: dict[str, Any], old_name: str, new_name: str, skill: int, table: OperatorTable,
) -> dict[str, Any]:
    """只改编队中的一个干员及其具名动作，保留原始 JSON 字段。"""
    required = [oper.get("name") for oper in reference.get("opers", [])]
    groups = reference.get("groups", [])
    group_names = {group.get("name") for group in groups}
    group_members = {oper.get("name") for group in groups for oper in group.get("opers", [])}
    if required.count(old_name) != 1 or old_name in group_names or old_name in group_members:
        raise ValueError("原干员必须是编队中唯一一条独立的必选项。")
    if new_name in required or new_name in group_names or new_name in group_members:
        raise ValueError(f"替代干员 {new_name} 已在编队中或与组名重复。")

    original = table.by_name(old_name)
    replacement = table.by_name(new_name)
    if original is None or replacement is None or original.profession != replacement.profession:
        raise ValueError("单人替换需要主数据中同职业的干员。")
    if not 0 <= skill <= 3:
        raise ValueError("技能序号必须在 0 到 3 之间。")

    draft = deepcopy(reference)
    oper = draft["opers"][required.index(old_name)]
    oper["name"] = new_name
    oper["skill"] = skill
    oper.pop("requirements", None)
    for action in draft["actions"]:
        if action.get("name") == old_name and norm_action_type(action.get("type")) in NAMED_ACTIONS:
            action["name"] = new_name

    doc = draft.get("doc") or {}
    details = doc.get("details", "")
    note = (
        f"方案一改写草稿（未演习）。{old_name} → {new_name}，技能序号 {skill}。"
        "请核对替代干员的练度、技能用法及原作业的触发条件。"
    )
    doc["details"] = f"{details}\n\n{note}" if details else note
    draft["doc"] = doc
    return draft
