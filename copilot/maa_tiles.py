"""按需补齐 MAA 的关卡地图：tile JSON + overview.json 条目。"""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from pathlib import Path

from .stages import Stage, load_stages

URLS = (
    "https://gcore.jsdelivr.net/gh/MaaAssistantArknights/MaaAssistantArknights@dev-v2/resource/Arknights-Tile-Pos/",
    "https://cdn.jsdelivr.net/gh/MaaAssistantArknights/MaaAssistantArknights@dev-v2/resource/Arknights-Tile-Pos/",
)


def tile_filename(stage: Stage) -> str:
    level = stage.level_id.lower().replace("/", "-")
    return f"{stage.stage_id}-{level}.json"


def overview_key(stage: Stage) -> str:
    return f"{stage.stage_id}-{stage.level_id.lower()}"


def _overview_path(maa_dir: Path) -> Path:
    return Path(maa_dir) / "resource" / "Arknights-Tile-Pos" / "overview.json"


def _load_overview(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_overview(path: Path, data: dict) -> None:
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(temp, path)


def _download(url: str, target: Path, timeout: float) -> bool:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read()
        if not payload:
            return False
        target.write_bytes(payload)
        return True
    except Exception:  # noqa: BLE001 - 404/网络失败都换镜像
        return False


def ensure_stage_tile(maa_dir: Path, stage_id: str, stages_path: Path,
                      timeout: float = 60.0) -> tuple[bool, str]:
    """确保 MAA 能识别这个 stage_id；缺失时从 MAA dev-v2 补 tile 和 overview。"""
    maa_dir = Path(maa_dir)
    index = load_stages(stages_path)
    stage = index.get(stage_id)
    if stage is None:
        return False, f"关卡索引里没有 {stage_id}"

    overview_path = _overview_path(maa_dir)
    overview = _load_overview(overview_path)
    if any(item.get("stageId") == stage_id for item in overview.values() if isinstance(item, dict)):
        return True, "已存在"

    folder = overview_path.parent
    folder.mkdir(parents=True, exist_ok=True)
    filename = tile_filename(stage)
    tile_path = folder / filename
    if not tile_path.is_file():
        quoted = urllib.parse.quote(filename, safe="")
        for base in URLS:
            if _download(base + quoted, tile_path, timeout):
                break
        else:
            return False, f"MAA dev-v2 里没有 {stage_id} 的地图（{filename}）"

    try:
        meta = json.loads(tile_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"下载到的地图文件无法解析：{exc}"

    level_id = str(meta.get("levelId") or stage.level_id).lower()
    overview[overview_key(stage)] = {
        "code": meta.get("code", stage.code),
        "filename": filename,
        "height": meta.get("height"),
        "levelId": level_id,
        "name": meta.get("name", stage.name),
        "stageId": meta.get("stageId", stage_id),
        "width": meta.get("width"),
    }
    _save_overview(overview_path, overview)
    return True, f"已补充 {stage_id} 的地图"


def sync_stages(maa_dir: Path, stage_ids: list[str], stages_path: Path) -> list[tuple[str, bool, str]]:
    results = []
    for stage_id in stage_ids:
        ok, message = ensure_stage_tile(maa_dir, stage_id, stages_path)
        results.append((stage_id, ok, message))
    return results
