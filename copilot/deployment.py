"""复用 MAA 本地资源和公开关卡文件，检查部署坐标及地块类型。"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .stages import Stage

BUILDABLE = {"NONE": 0, "MELEE": 1, "RANGED": 2, "ALL": 3}
HEIGHT = {"LOWLAND": 0, "HIGHLAND": 1}
TILE_POSITION = {"MELEE": 1, "RANGED": 2}


def read_object(path: Path) -> dict:
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError(f"应为 JSON 对象：{path.name}")
    return raw


def _resources(maa_dir: Path) -> tuple[Path, Path]:
    return maa_dir / "cache" / "resource", maa_dir / "resource"


def battle_profiles(maa_dir: Path) -> dict:
    profiles: dict = {}
    for root in reversed(_resources(maa_dir)):
        try:
            chars = read_object(root / "battle_data.json").get("chars")
            if isinstance(chars, dict):
                profiles.update(chars)
        except (OSError, ValueError):
            continue
    return profiles


def _normalize_tiles(rows: object) -> list[list[dict]] | None:
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], list) or not rows[0]:
        return None
    width = len(rows[0])
    tiles = []
    for row in rows:
        if not isinstance(row, list) or len(row) != width:
            return None
        out = []
        for tile in row:
            if not isinstance(tile, dict):
                return None
            buildable = tile.get("buildableType")
            height = tile.get("heightType")
            if isinstance(buildable, str):
                buildable = BUILDABLE.get(buildable)
            if isinstance(height, str):
                height = HEIGHT.get(height)
            if type(buildable) is not int or buildable not in BUILDABLE.values():
                return None
            tile_key = tile.get("tileKey")
            out.append({
                "buildableType": buildable, "heightType": height if type(height) is int else None,
                "tileKey": tile_key if isinstance(tile_key, str) else "",
                "isStart": tile.get("isStart") is True, "isEnd": tile.get("isEnd") is True,
            })
        tiles.append(out)
    return tiles


def raw_tiles(data: dict) -> list[list[dict]] | None:
    board = data.get("mapData")
    if not isinstance(board, dict):
        board = data.get("map")
        return _normalize_tiles(board.get("tiles") if isinstance(board, dict) else data.get("tiles"))
    palette, grid = board.get("tiles"), board.get("map")
    if not isinstance(palette, list) or not isinstance(grid, list):
        return None
    try:
        return _normalize_tiles([[palette[index] if type(index) is int and index >= 0 else None
                                  for index in row] for row in grid])
    except (IndexError, TypeError):
        return None


def local_tiles(maa_dir: Path, stage: Stage) -> list[list[dict]] | None:
    if not re.fullmatch(r"[a-zA-Z0-9_#.+-]+", stage.stage_id):
        return None
    for root in _resources(maa_dir):
        for path in sorted((root / "Arknights-Tile-Pos").glob(f"{stage.stage_id}-*.json")):
            try:
                data = read_object(path)
                if data.get("stageId") == stage.stage_id and (tiles := _normalize_tiles(data.get("tiles"))):
                    return tiles
            except (OSError, ValueError):
                continue
    return None


def check_location(location: object, label: str, tiles: list[list[dict]] | None) -> tuple[int, int]:
    if not isinstance(location, list) or len(location) != 2 or any(
        type(value) is not int or value < 0 for value in location
    ):
        raise ValueError(f"{label} 的 location 必须是两个非负整数 [x, y]。")
    x, y = location
    if tiles is not None and (y >= len(tiles) or x >= len(tiles[y])):
        raise ValueError(f"{label} 的坐标 {location} 超出地图范围。")
    return x, y


def check_deployment(
    location: object, name: str, label: str, *,
    tiles: list[list[dict]] | None = None, position: str | None = None,
) -> tuple[int, int]:
    x, y = check_location(location, label, tiles)
    if tiles is not None:
        tile = tiles[y][x]
        buildable = tile.get("buildableType")
        if buildable == 0:
            raise ValueError(f"{label} 的坐标 {location} 禁止部署。")
        expected = TILE_POSITION.get(position)
        if expected is not None and buildable in (1, 2) and buildable != expected:
            raise ValueError(f"{label} 的坐标 {location} 与 {name} 的部署类型不符。")
    return x, y
