"""作业静态校验：不依赖游戏、不依赖模拟器，先把明显写错的地方挡掉。"""

from __future__ import annotations

from pathlib import Path

from .deployment import battle_profiles, check_deployment, check_location, local_tiles, raw_tiles, read_object
from .model import ACTION_TYPES, Job
from .stages import job_difficulty, load_stages


def validate_local(
    job: Job, *, maa_dir: Path, stages_path: Path,
    stage_file: Path | None = None, difficulty: str | None = None,
) -> tuple[list[str], list[str]]:
    """用当前难度的本地地图补充校验，不下载资源，不连接游戏。"""
    difficulty = job_difficulty(job.extra.get("difficulty"), difficulty)
    if not any(action.type == "Deploy" or action.location is not None for action in job.actions):
        return validate(job)
    stage = load_stages(stages_path).resolve(job.stage_name, difficulty) if stages_path.is_file() else None
    if stage_file is not None:
        data = read_object(stage_file)
        identity = data.get("stageId") or data.get("stage_id")
        if identity and identity != (stage.stage_id if stage else job.stage_name):
            raise ValueError("关卡资料 JSON 中的关卡 ID 与作业不一致。")
        tiles = raw_tiles(data)
        if tiles is None:
            raise ValueError("指定的关卡资料缺少有效地图，请检查 tiles 或 mapData。")
    else:
        tiles = local_tiles(maa_dir, stage) if stage else None
    if tiles is None:
        errors, warnings = validate(job)
        warnings.append("缺少对应关卡的本地地图，未核对坐标边界和可部署地块。")
        return errors, warnings

    positions = {
        row["name"]: row["position"] for row in battle_profiles(maa_dir).values()
        if isinstance(row, dict) and row.get("name") and row.get("position") in ("MELEE", "RANGED", "ALL")
    }
    for group in job.groups:
        # 同组可能有不同部署类型，只有全组一致时才确定地块限制。
        types = {positions.get(oper.name) for oper in group.opers}
        if len(types) == 1 and None not in types:
            positions[group.name] = types.pop()
        else:
            positions.pop(group.name, None)
    return validate(job, tiles=tiles, positions=positions)


def validate(
    job: Job, *, tiles: list[list[dict]] | None = None, positions: dict[str, str] | None = None,
) -> tuple[list[str], list[str]]:
    """返回 (errors, warnings)。errors 会让作业无法执行。"""
    errors: list[str] = []
    warnings: list[str] = []
    unknown_positions: set[str] = set()

    if not job.stage_name.strip():
        errors.append("stage_name 为空：MAA 无法定位关卡")
    if not job.actions:
        errors.append("actions 为空：没有可执行的动作")

    declared = {o.name for o in job.opers}
    for group in job.groups:
        declared |= {o.name for o in group.opers}

    for index, action in enumerate(job.actions):
        where = f"actions[{index}]"
        if action.type not in ACTION_TYPES:
            errors.append(f"{where}: 未知动作类型 {action.type!r}")
            continue

        if action.type == "Deploy":
            if not action.name:
                errors.append(f"{where}: Deploy 缺少 name")
            position = positions.get(action.name) if positions and action.name else None
            try:
                x, y = check_deployment(action.location, action.name or "", where,
                                        tiles=tiles, position=position)
                if tiles is not None and tiles[y][x]["buildableType"] in (1, 2) and action.name and not position:
                    unknown_positions.add(action.name)
            except ValueError as exc:
                errors.append(str(exc))
            if action.direction not in ("Left", "Right", "Up", "Down", "None"):
                errors.append(f"{where} 的部署朝向 direction 缺失或无效。")
        elif action.type in {"Skill", "Retreat", "SkillUsage", "SetUnitLocation"}:
            if action.type == "SetUnitLocation" and not action.name:
                errors.append(f"{where} 的 SetUnitLocation 缺少 name。")
            if action.location is not None or action.type == "SetUnitLocation":
                try:
                    check_location(action.location, where, tiles)
                except ValueError as exc:
                    errors.append(str(exc))
            elif not action.name:
                errors.append(f"{where} 的 {action.type} 需要 name 或 location。")

        if action.name and action.type in {"Deploy", "Skill", "Retreat"} and action.name not in declared:
            warnings.append(
                f"{where}: {action.name!r} 不在 opers/groups 中，"
                "MAA 会按场上单位名匹配，注意同名/召唤物"
            )

        if action.type == "Deploy" and all(
            getattr(action, key) is None
            for key in ("costs", "kills", "cost_changes", "elapsed_time")
        ):
            warnings.append(
                f"{where}: 没有显式触发条件。MAA 会在费用足够时部署，请核对是否符合预期时机"
            )

        if action.costs is not None and action.costs >= 100:
            warnings.append(f"{where}: costs={action.costs} 三位数识别不稳，建议改 cost_changes")

    if unknown_positions:
        warnings.append("未能确定以下单位的地面或高台部署类型，请手动核对。" + "、".join(sorted(unknown_positions)))

    for oper in job.opers:
        if not oper.name:
            errors.append("opers 中存在空的 name")
        if not 0 <= oper.skill <= 3:
            errors.append(f"{oper.name}: skill 必须在 0..3")
        if not 0 <= oper.skill_usage <= 3:
            errors.append(f"{oper.name}: skill_usage 必须在 0..3")
    for group in job.groups:
        if not group.name:
            errors.append("groups 中存在空的 name")
        if not group.opers:
            warnings.append(f"groups[{group.name}]: 没有任何候选干员")

    if len(job.opers) + len(job.groups) > 12:
        warnings.append("编队超过 12 人（不含助战），游戏内可能放不下")

    return errors, warnings
