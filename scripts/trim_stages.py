"""把 stage_table.json 裁剪成 data/stages.json（只保留有显示代号的关卡）。

用法：
    python scripts/trim_stages.py <stage_table.json> [out.json]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "data" / "stages.json"

KEEP = ("stageId", "code", "name", "difficulty", "zoneId", "levelId", "stageType")


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    src = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_OUT

    raw = json.loads(src.read_text(encoding="utf-8"))
    stages = raw.get("stages") if isinstance(raw, dict) else None
    if not isinstance(stages, dict):
        print("期望 stage_table.json 含 stages 字典", file=sys.stderr)
        return 2

    rows = []
    for stage_id, item in stages.items():
        code = (item.get("code") or "").strip()
        if not code:
            continue
        row = {"stageId": stage_id}
        for key in KEEP[1:]:
            row[key] = item.get(key)
        rows.append(row)

    rows.sort(key=lambda r: (r.get("zoneId") or "", r.get("code") or ""))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"写入 {out}：{len(rows)} 个关卡")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
