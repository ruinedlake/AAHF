"""收集生成作业用的关卡、干员和参考动作。"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

from . import prts
from .candidates import rank, supports_difficulty
from .deployment import BUILDABLE, battle_profiles, local_tiles, raw_tiles, read_object
from .operators import OperatorTable, load_table
from .roster import Roster, load_roster
from .stages import DIFFICULTY_ALIASES, Stage, StageIndex, load_stages


GAMEDATA = "https://raw.githubusercontent.com/Kengxxiao/ArknightsGameData/master/zh_CN/gamedata"
MAX_REFERENCES = 3
MAX_REFERENCE_CHARS = 30_000
OPERATOR_FIELDS = (
    "name", "elite", "level", "potential", "skill_level", "mastery_by_skill",
    "modules", "profession", "sub_profession", "base_cost", "block", "position",
)
REFERENCE_OPER_FIELDS = ("name", "skill", "skill_usage", "skill_times", "requirements")
REQUIREMENT_FIELDS = ("elite", "level", "skill_level", "potential", "potentiality", "module", "module_level")
REFERENCE_ACTION_FIELDS = (
    "type", "name", "location", "direction", "kills", "costs", "cost_changes",
    "cooling", "time_elapsed", "elapsed_time", "pre_delay", "post_delay",
    "skill_usage", "skill_times", "skip_if_not_ready", "timeout", "distance",
)
STAGE_OPTION_FIELDS = (
    "characterLimit", "maxLifePoint", "initialCost", "maxCost", "costIncreaseTime",
    "moveMultiplier", "functionDisableMask", "configBlackBoard", "maxPlayTime",
)
SPAWN_FIELDS = (
    "actionType", "key", "count", "routeIndex", "preDelay", "interval", "blockFragment",
    "dontBlockWave", "hiddenGroup", "randomSpawnGroupKey", "randomSpawnGroupPackKey",
    "randomType", "refreshType", "weight", "forceBlockWaveInBranch",
    "isUnharmfulAndAlwaysCountAsKilled",
)


@dataclass
class GenerationContext:
    stage: Stage
    roster: Roster
    payload: dict
    warnings: list[str]
    tiles: list[list[dict]] | None
    positions: dict[str, str] = field(default_factory=dict)
    reference_ids: tuple[int, ...] = ()
    reference_jobs: dict[int, dict] = field(default_factory=dict)


def _pick(data: dict, fields: tuple[str, ...]) -> dict:
    return {key: data[key] for key in fields if data.get(key) is not None}


def _download(path: str) -> dict:
    request = Request(f"{GAMEDATA}/{path}", headers={"Accept": "application/json"})
    with urlopen(request, timeout=8) as response:
        body = response.read(8_000_001)
    if len(body) > 8_000_000:
        raise ValueError("公开关卡资料超过大小限制")
    raw = json.loads(body)
    if not isinstance(raw, dict):
        raise ValueError("公开关卡资料格式无效")
    return raw


@lru_cache(maxsize=1)
def _enemy_handbook() -> dict:
    return _download("excel/enemy_handbook_table.json").get("enemyData") or {}


def _operator_rows(
    roster: Roster, table: OperatorTable, maa_dir: Path,
) -> tuple[list[list], dict[str, str]]:
    profiles = battle_profiles(maa_dir)
    positions = {}
    rows = []
    for owned in roster:
        operator = table.by_name(owned.name)
        profile = profiles.get(operator.id, {}) if operator else {}
        position = profile.get("position")
        if position in ("MELEE", "RANGED", "ALL"):
            positions[owned.name] = position
        rows.append([
            owned.name, owned.elite, owned.level, owned.potential, owned.skill_level,
            owned.skill_mastery_levels or owned.masteries or None,
            [[key, level] for key, level in owned.module_levels.items()] if owned.module_levels is not None else None,
            operator.profession_cn if operator else None,
            operator.sub_profession if operator else None,
            operator.cost if operator else None, operator.block if operator else None, position,
        ])
    return rows, positions


def _tile_payload(tiles: list[list[dict]]) -> dict:
    fields = ("buildableType", "heightType", "tileKey", "isStart", "isEnd")
    legend: dict[tuple, int] = {}
    grid: list[list[int]] = []
    for row in tiles:
        grid.append([legend.setdefault(tuple(tile[key] for key in fields), len(legend)) for tile in row])
    return {
        "width": len(tiles[0]), "height": len(tiles),
        "coordinates": "MAA [x,y] 从左上 (0,0) 起，grid[y][x] 的值是 legend 的索引",
        "buildable_types": BUILDABLE,
        "legend_fields": fields, "legend": list(legend), "grid": grid,
    }


def _pack_route(route: dict, height: int | None) -> dict:
    def point(value: object) -> list[int] | None:
        if not isinstance(value, dict) or type(value.get("row")) is not int or type(value.get("col")) is not int:
            return None
        row = value["row"]
        return [value["col"], height - row - 1] if height is not None else [value["col"], row]

    return {
        "movement": route.get("motionMode"),
        "start": point(route.get("startPosition")), "end": point(route.get("endPosition")),
        "checkpoints": [
            [check.get("type"), point(check.get("position")), check.get("time")]
            for check in route.get("checkpoints") or [] if isinstance(check, dict)
        ],
    }


def _stage_payload(stage_data: dict, tiles: list[list[dict]] | None, *, lookup_enemies: bool) -> dict:
    stage = {}
    if tiles is not None:
        stage["map"] = _tile_payload(tiles)
    if isinstance(stage_data.get("options"), dict):
        stage["options"] = _pick(stage_data["options"], STAGE_OPTION_FIELDS)
    height = len(tiles) if tiles else None
    if any(stage_data.get(key) for key in ("routes", "extraRoutes")):
        stage["route_coordinates"] = "MAA [x,y]" if height is not None else "原始 [col,row]，起点在左下"
        for key in ("routes", "extraRoutes"):
            if isinstance(stage_data.get(key), list):
                stage[key] = [
                    _pack_route(route, height) if isinstance(route, dict) else None
                    for route in stage_data[key]
                ]

    if raw_enemies := stage_data.get("enemyDbRefs") or stage_data.get("enemy_refs"):
        try:
            handbook = _enemy_handbook() if lookup_enemies else {}
        except (URLError, OSError, ValueError):
            handbook = {}
        enemies = []
        for enemy in raw_enemies:
            if not isinstance(enemy, dict):
                continue
            details = handbook.get(enemy.get("id"), {})
            row = _pick(enemy, ("id", "level", "name", "description", "overwrittenData"))
            if isinstance(details, dict):
                row.update(_pick(details, ("name", "description")))
            enemies.append(row)
        stage["enemy_refs"] = enemies

    if waves := stage_data.get("waves"):
        stage["wave_time"] = "preDelay 和 interval 是原始相对秒数，波次还受结束条件及未击败敌人影响"
        stage["waves"] = [
            {
                **_pick(wave, ("preDelay", "postDelay", "maxTimeWaitingForNextWave", "advancedWaveTag")),
                "fragments": [
                    {
                        **_pick(fragment, ("preDelay",)),
                        "actions": [
                            _pick(action, SPAWN_FIELDS) for action in fragment.get("actions") or []
                            if isinstance(action, dict)
                        ],
                    }
                    for fragment in wave.get("fragments") or [] if isinstance(fragment, dict)
                ],
            }
            for wave in waves if isinstance(wave, dict)
        ]
    stage.update({
        key: stage_data[key]
        for key in ("features", "mechanics", "runes", "globalBuffs", "excludeCharIdList", "tilesDisallowToLocate")
        if stage_data.get(key)
    })
    if isinstance(stage_data.get("branches"), dict) and stage_data["branches"]:
        stage["branch_keys"] = list(stage_data["branches"])
    return stage


def _reference_stage(content: dict, stage: Stage, stages: StageIndex) -> bool:
    name = content.get("stage_name")
    if not isinstance(name, str) or not name:
        return False
    resolved = stages.resolve(name)
    bit = 2 if stage.difficulty == "FOUR_STAR" else 1
    difficulty = content.get("difficulty") or 0
    if type(difficulty) is not int or difficulty not in (0, 1, 2, 3):
        return False
    if difficulty and not difficulty & bit:
        return False
    if resolved == stage:
        return True
    if name == stage.prts_id and difficulty & bit:
        return True
    if stage.level_id and name.casefold() == stage.level_id.casefold():
        return stage.difficulty != "FOUR_STAR" or bool(difficulty & bit)
    if resolved and resolved.level_id and resolved.level_id == stage.level_id and difficulty & bit:
        return name.casefold() == resolved.code.casefold() or name == resolved.name
    return False


def _reference(content: dict, stage: Stage, stages: StageIndex, job_id: int | None, label: str) -> dict:
    if not _reference_stage(content, stage, stages):
        raise ValueError(f"参考作业 {label} 与目标关卡或难度不一致")
    actions = content.get("actions")
    if not isinstance(actions, list) or not actions or not all(isinstance(action, dict) for action in actions):
        raise ValueError(f"参考作业 {label} 缺少完整动作")

    def oper_rows(operators: list) -> list[dict]:
        rows = []
        for oper in operators:
            if isinstance(oper, dict):
                row = _pick(oper, REFERENCE_OPER_FIELDS)
                if isinstance(row.get("requirements"), dict):
                    row["requirements"] = _pick(row["requirements"], REQUIREMENT_FIELDS)
                rows.append(row)
        return rows

    reference = {
        "job_id": job_id, "opers": oper_rows(content.get("opers") or []),
        "groups": [
            {"name": group.get("name"), "opers": oper_rows(group.get("opers") or [])}
            for group in content.get("groups") or [] if isinstance(group, dict)
        ],
        "actions": [_pick(action, REFERENCE_ACTION_FIELDS) for action in actions],
    }
    if len(json.dumps(reference, ensure_ascii=False, separators=(",", ":"))) > MAX_REFERENCE_CHARS:
        raise ValueError(f"参考作业 {label} 动作资料过长，请选择更精简的参考作业")
    return reference


def _gather_references(
    stage: Stage, stages: StageIndex, roster: Roster, table: OperatorTable,
    reference_paths: tuple[Path, ...], reference_ids: tuple[int, ...], warnings: list[str],
) -> tuple[list[dict], dict[int, dict]]:
    paths = tuple(dict.fromkeys(reference_paths))
    ids = tuple(dict.fromkeys(reference_ids))
    if len(paths) + len(ids) > MAX_REFERENCES:
        raise ValueError(f"最多指定 {MAX_REFERENCES} 份参考作业")
    if any(type(job_id) is not int or job_id <= 0 for job_id in ids):
        raise ValueError("作业站参考 ID 必须是正整数")
    references = [_reference(read_object(path), stage, stages, None, path.name) for path in paths]
    reference_jobs: dict[int, dict] = {}

    def add_job(job_id: int, timeout: float) -> None:
        detail = prts.get(job_id, timeout=timeout)
        if detail.id != job_id:
            raise ValueError(f"作业站返回了与 #{job_id} 不匹配的详情")
        compact = _reference(detail.content, stage, stages, job_id, f"#{job_id}")
        references.append(compact)
        reference_jobs[job_id] = detail.content

    if paths or ids:
        for job_id in ids:
            add_job(job_id, timeout=8)
        return references, reference_jobs

    attempted: set[int] = set()
    for page_number in (1, 2):
        try:
            page = prts.query(stage.prts_id, page=page_number, timeout=8)
        except (prts.PrtsError, OSError, ValueError):
            warnings.append("暂时无法自动查询作业站。")
            break
        summaries = {
            job.id: job for job in page.items
            if job.id > 0 and job.id not in attempted and supports_difficulty(job.difficulty, stage.difficulty)
        }
        pool = [job for job in summaries.values() if not job.not_enough_rating]
        if not pool:
            pool = list(summaries.values())
            if pool:
                warnings.append("没有评分人数足够的参考作业，已回退到未验证作业。")
        # 参考作业优先看质量（评分/点赞/浏览），不看它能不能直接抄——模型会按 BOX 改写。
        candidates = rank(pool, roster, table)
        candidates.sort(key=lambda c: (-c.quality, c.problems))
        for candidate in candidates[:6]:
            job_id = candidate.summary.id
            attempted.add(job_id)
            try:
                add_job(job_id, timeout=5)
            except (prts.PrtsError, OSError, ValueError):
                continue
            if len(references) == MAX_REFERENCES:
                break
        if references or not page.has_next:
            break
    if not references:
        warnings.append("本次未取得同关卡、同难度且含完整动作的参考作业，将使用 BOX 和关卡资料生成。")
    return references, reference_jobs


def build_context(
    stage_text: str, box_path: Path, *, table_path: Path, stages_path: Path, maa_dir: Path,
    difficulty: str | None = None, stage_file: Path | None = None,
    reference_paths: tuple[Path, ...] = (), reference_ids: tuple[int, ...] = (),
) -> GenerationContext:
    """只提供白名单内的游戏资料，账号标识、快照头和凭据不进入模型请求。"""
    stages = load_stages(stages_path)
    wanted = DIFFICULTY_ALIASES.get(difficulty.strip().lower()) if difficulty else None
    if difficulty and wanted is None:
        raise ValueError(f"未知关卡难度：{difficulty}")
    stage = stages.resolve(stage_text, difficulty)
    if stage is None or (wanted and stage.difficulty != wanted):
        raise ValueError(f"找不到指定关卡或难度：{stage_text}")
    roster = load_roster(box_path)
    if not len(roster):
        raise ValueError("当前 BOX 没有持有干员")
    table = load_table(table_path)
    warnings: list[str] = []
    stage_data = {}
    level = stage.level_id.replace("\\", "/").lower()
    if stage_file is not None:
        stage_data = read_object(stage_file)
        identity = stage_data.get("stageId") or stage_data.get("stage_id")
        if identity and identity != stage.stage_id:
            raise ValueError("关卡资料 JSON 中的关卡 ID 与目标关卡不一致")
    elif re.fullmatch(r"[a-z0-9_-]+(?:/[a-z0-9_-]+)+", level):
        try:
            stage_data = _download(f"levels/{level}.json")
            if stage.difficulty == "FOUR_STAR":
                warnings.append("公开关卡文件可能与普通难度共用，突袭独有机制需要另外核对。")
        except (URLError, OSError, ValueError):
            warnings.append("公开关卡资料暂时无法读取。")
    tiles = raw_tiles(stage_data) if stage_file is not None else None
    tiles = tiles or local_tiles(maa_dir, stage) or raw_tiles(stage_data)
    details = _stage_payload(stage_data, tiles, lookup_enemies=stage_file is None)
    if tiles is None:
        warnings.append("缺少关卡地图，无法核对坐标或可部署地块。")
    if not details.get("waves"):
        warnings.append("缺少可用的敌人波次和出场时序。")
    if details.get("branch_keys"):
        warnings.append("关卡含脚本分支，波次信息可能无法覆盖分支事件。")
    if details.get("enemy_refs") and any(not row.get("name") for row in details["enemy_refs"]):
        warnings.append("部分敌人资料只包含游戏内部编号。")
    references, reference_jobs = _gather_references(stage, stages, roster, table, reference_paths, reference_ids, warnings)
    operators, positions = _operator_rows(roster, table, maa_dir)
    return GenerationContext(
        stage=stage, roster=roster, warnings=warnings, tiles=tiles, positions=positions,
        reference_ids=tuple(reference_jobs), reference_jobs=reference_jobs,
        payload={
            "stage": {**asdict(stage), **details},
            "operator_fields": OPERATOR_FIELDS, "operators": operators, "references": references,
            "missing_data": warnings,
        },
    )
