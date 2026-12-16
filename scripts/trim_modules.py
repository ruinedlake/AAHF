"""从明日方舟 uniequip_table.json 生成森空岛模组 ID 到分支的对照表。"""

import argparse
import json
import re
from pathlib import Path

DEFAULT_OUT = Path(__file__).resolve().parents[1] / "data" / "module_branches.json"


def trim_modules(data: dict) -> dict[str, str]:
    result = {}
    for key, item in data["equipDict"].items():
        if not re.fullmatch(r"uniequip_[A-Za-z0-9_]+", key) or key != item["uniEquipId"]:
            raise ValueError(f"模组 ID 异常 {key}")
        # 空字符串代表初始装备，不能作为已开启的模组展示。
        branch = "" if item["type"] == "INITIAL" else item["typeName2"]
        if branch and not re.fullmatch(r"[A-Z]", branch):
            raise ValueError(f"模组分支异常 {key}")
        if branch is not None:
            result[key] = branch
    if not any(result.values()):
        raise ValueError("未找到可用的模组分支。")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", nargs="?", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    mapping = trim_modules(json.loads(args.source.read_text(encoding="utf-8-sig")))
    args.output.write_text(json.dumps(mapping, sort_keys=True, indent=1) + "\n", encoding="utf-8")
    print(f"已保存 {sum(bool(value) for value in mapping.values())} 个模组分支。")
