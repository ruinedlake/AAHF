"""保存干员数据来源共用的 box JSON。"""

import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any


def skland_box_path(yituliu: Path) -> Path:
    return yituliu.with_name("OperBoxData.skland.json")


def cached_boxes(yituliu: Path, maa: Path | None) -> list[Path]:
    """优先上次同步的在线快照，缺少在线快照时仍可使用 MAA。"""
    available = []
    for path in (skland_box_path(yituliu), yituliu):
        try:
            available.append((path.stat().st_mtime_ns, path))
        except OSError:
            continue
    paths = [path for _, path in sorted(available, key=lambda entry: entry[0], reverse=True)]
    if maa is not None and maa.is_file():
        paths.append(maa)
    return paths


def create_box(operators: Any, source: str) -> dict:
    if not isinstance(operators, list) or not operators:
        raise RuntimeError("没有取到干员记录，请确认账号和数据来源。")
    if any(not isinstance(op, dict) or not op.get("id") or not op.get("name") for op in operators):
        raise RuntimeError("干员记录缺少 ID 或名称，无法保存。")
    if not any(op.get("own") is True for op in operators):
        raise RuntimeError("结果中没有识别到已持有的干员。")
    return {
        "done": True,
        "own_opers": operators,
        "source": source,
        "syncTime": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def save_json(path: Path, data: dict) -> None:
    """在同一目录写好完整 JSON 后再替换目标文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def save_box(path: Path, snapshot: dict) -> None:
    save_json(path, snapshot)
