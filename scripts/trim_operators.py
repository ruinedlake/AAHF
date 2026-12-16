"""把 Kengxxiao/ArknightsGameData 的 character_table.json 裁剪成 data/operators.json。

用法：
    python scripts/trim_operators.py <character_table.json> [out.json]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "data" / "operators.json"


def _rarity(value) -> int:
    if isinstance(value, int):
        return value + 1
    text = str(value or "").upper().replace("TIER_", "")
    try:
        return int(text)
    except ValueError:
        return 0


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    src = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_OUT

    raw = json.loads(src.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        print("期望 character_table.json 是 {charId: {...}} 形式", file=sys.stderr)
        return 2

    operators = []
    for char_id, item in raw.items():
        name = item.get("name")
        if not name or item.get("isNotObtainable"):
            continue
        if str(item.get("profession", "")).upper() in {"TOKEN", "TRAP"}:
            continue
        trait = ((item.get("trait") or {}).get("candidates") or [{}])[0]
        phases = item.get("phases") or []
        phase0 = phases[0] if phases else {}
        frames = phase0.get("attributesKeyFrames") or []
        data = frames[0].get("data") or {} if frames else {}
        operators.append(
            {
                "id": char_id,
                "name": name,
                "profession": item.get("profession", ""),
                "sub_profession": item.get("subProfessionId", ""),
                "rarity": _rarity(item.get("rarity")),
                "block": data.get("blockCnt", 0) or 0,
                "cost": data.get("cost", 0) or 0,
                "range_id": phase0.get("rangeId", "") or "",
                "trait": (trait.get("description") or "").strip(),
            }
        )

    operators.sort(key=lambda o: (o["profession"], o["name"]))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(operators, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"写入 {out}：{len(operators)} 名干员")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
