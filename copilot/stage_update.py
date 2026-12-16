"""下载最新的 stage_table.json 并重建 data/stages.json。"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from pathlib import Path

URLS = (
    "https://gcore.jsdelivr.net/gh/Kengxxiao/ArknightsGameData@master/zh_CN/gamedata/excel/stage_table.json",
    "https://cdn.jsdelivr.net/gh/Kengxxiao/ArknightsGameData@master/zh_CN/gamedata/excel/stage_table.json",
)
KEEP = ("stageId", "code", "name", "difficulty", "zoneId", "levelId", "stageType")


def looks_like_new_stage(text: str) -> bool:
    """只有看起来像关卡代号时才触发自动更新，避免打错字也去下载 20 MB。"""
    value = (text or "").strip().upper()
    if not value:
        return False
    if value.startswith("ACT"):
        return True
    if re.fullmatch(r"[A-Z]{1,5}\d{1,2}-\d{1,2}", value):
        return True
    if re.fullmatch(r"\d{1,2}-\d{1,2}", value):
        return True
    return bool(re.fullmatch(r"[A-Z]{2,6}(?:-EX)?-\d{1,3}(?:-[A-Z]{1,3})?", value))


def trim_stage_table(raw: object) -> list[dict]:
    stages = raw.get("stages") if isinstance(raw, dict) else None
    if not isinstance(stages, dict):
        raise ValueError("stage_table.json 缺少 stages 字典")
    rows = []
    for stage_id, item in stages.items():
        if not isinstance(item, dict):
            continue
        code = (item.get("code") or "").strip()
        if not code:
            continue
        row = {"stageId": stage_id}
        for key in KEEP[1:]:
            row[key] = item.get(key)
        rows.append(row)
    rows.sort(key=lambda r: (r.get("zoneId") or "", r.get("code") or ""))
    return rows


def update_stages(out_path: Path, timeout: float = 180.0) -> int:
    """下载并重建索引，返回关卡数。失败时保留旧文件。"""
    out_path = Path(out_path)
    last_error: Exception | None = None
    for url in URLS:
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = json.loads(response.read())
            rows = trim_stage_table(raw)
            if not rows:
                raise ValueError("下载到的关卡表为空")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            temp = out_path.with_name(out_path.name + ".tmp")
            temp.write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            os.replace(temp, out_path)
            return len(rows)
        except Exception as exc:  # noqa: BLE001 - 换镜像继续
            last_error = exc
    raise RuntimeError(f"更新关卡索引失败：{last_error}")
