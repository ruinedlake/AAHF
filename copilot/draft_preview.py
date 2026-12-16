"""把生成资料、作业草稿和演习回调整理成窗口可读的文本。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .model import ACTION_ALIASES, Action
from .roster import module_requirement

if TYPE_CHECKING:
    from .generate import GeneratedJob
    from .generation_context import GenerationContext


ACTION_LABELS = {action: label for label, action in ACTION_ALIASES.items()}
DIRECTIONS = {"Left": "左", "Right": "右", "Up": "上", "Down": "下", "None": "无"}
PRACTICE_STATUS = {
    "completed": "任务链执行完成",
    "failed": "任务链执行失败",
    "timeout": "等待超时",
    "stopped": "已停止",
    "not_started": "未开始",
}


def format_context(context: GenerationContext) -> str:
    stage = context.payload["stage"]
    map_data = stage.get("map")
    lines = [
        context.stage.describe(),
        f"BOX · {len(context.roster)} 名已持有干员",
        f"地图 · {map_data['width']} × {map_data['height']}" if map_data else "地图 · 未获取",
    ]
    for field, label, unit in (
        ("enemy_refs", "敌人资料", "条"),
        ("waves", "出怪波次", "波"),
        ("routes", "路线", "条"),
        ("extraRoutes", "额外路线", "条"),
    ):
        if field == "extraRoutes" and field not in stage:
            continue
        value = f"{len(stage[field])} {unit}" if field in stage else "未获取"
        lines.append(f"{label} · {value}")

    references = context.payload["references"]
    if references:
        entries = [f"#{row['job_id']}" if row["job_id"] is not None else "本地 JSON" for row in references]
        lines.append(f"参考作业 · {len(references)} 份（{'、'.join(entries)}）")
    else:
        lines.append("参考作业 · 未取得")
    if context.warnings:
        lines.extend(("", "资料提示", *[f"• {warning}" for warning in context.warnings]))
    return "\n".join(lines)


def _skill_mode(usage: int, times: int) -> str:
    if usage == 2:
        return f"自动使用 {times} 次"
    return {0: "按动作使用", 1: "技能就绪时自动使用", 3: "自动判断时机（待 MAA 支持）"}.get(
        usage, f"用法 {usage}",
    )


def _action_text(action: Action) -> str:
    parts = [ACTION_LABELS.get(action.type, action.type)]
    if action.name:
        parts.append(action.name)
    if action.location:
        parts.append(f"[{', '.join(map(str, action.location))}]")
    if action.direction:
        parts.append(f"朝向 {DIRECTIONS.get(action.direction, action.direction)}")
    if action.type == "SkillUsage":
        parts.append(_skill_mode(action.extra.get("skill_usage", 0), action.extra.get("skill_times", 1)))
    conditions = []
    for value, pattern in (
        (action.costs, "费用 ≥ {}"),
        (action.kills, "击杀 ≥ {}"),
        (action.cost_changes, "费用变化 {:+}"),
        (action.elapsed_time, "计时 ≥ {} ms"),
        (action.extra.get("pre_delay"), "前置延时 {} ms"),
        (action.extra.get("post_delay"), "后置延时 {} ms"),
    ):
        if value:
            conditions.append(pattern.format(value))
    if action.timeout == 0:
        conditions.append("仅检查一次")
    elif action.timeout is not None and action.timeout > 0:
        conditions.append(f"超时 {action.timeout} ms")
    if conditions:
        parts.append("／".join(conditions))
    return " · ".join(parts)


def format_draft(result: GeneratedJob) -> str:
    job = result.job
    lines = [result.stage.describe(), f"草稿 · {len(job.opers)} 人 · {len(job.actions)} 个动作"]
    if result.reference_ids:
        lines.append("作业站参考 · " + "、".join(f"#{job_id}" for job_id in result.reference_ids))
    if result.warnings:
        lines.extend(("", "校验提示", *[f"• {warning}" for warning in result.warnings]))
    lines.extend(("", "编队与技能"))
    for oper in job.opers:
        skill = f"技能 {oper.skill}" if oper.skill else "技能未指定"
        module = module_requirement(oper.requirements or {})
        suffix = f" · {module[0]} 模组 ≥{module[1]}级" if module else ""
        lines.append(f"• {oper.name} · {skill} · {_skill_mode(oper.skill_usage, oper.skill_times)}{suffix}")
    lines.extend(("", "部署与动作"))
    lines.extend(f"{index}. {_action_text(action)}" for index, action in enumerate(job.actions, 1))
    if job.doc and job.doc.get("details"):
        lines.extend(("", "作业说明", job.doc["details"]))
    return "\n".join(lines)


def format_practice(report: dict) -> str:
    status = report.get("maa_status")
    lines = [f"MAA · {PRACTICE_STATUS.get(status, '状态未知')}"]
    stars = report.get("stars")
    if type(stars) is int and 0 <= stars <= 3:
        lines.append(f"结算 · {stars} 星")
    elif status == "completed":
        lines.append("结算 · 星级待确认，请查看游戏画面。")
    actions = report.get("actions") or []
    lines.append(f"动作回调 · {len(actions)} 条")
    if actions:
        last = actions[-1]
        name = last.get("action") or "动作未标注"
        target = last.get("target")
        lines.append(f"最后回调 · {ACTION_LABELS.get(name, name)}" + (f" · {target}" if target else ""))
    elapsed = report.get("elapsed_seconds")
    if elapsed is not None:
        lines.append(f"耗时 · {elapsed} 秒")
    for field, label in (
        ("error", "错误"), ("error_hint", "提示"), ("settle_screenshot", "截图路径"),
        ("job", "草稿路径"), ("report_path", "报告路径"), ("report_error", "报告写入错误"),
    ):
        if value := report.get(field):
            lines.append(f"{label} · {value}")
    return "\n".join(lines)
