"""通过一图流只读接口获取账号干员练度。"""

import json
from contextlib import closing
from http.client import HTTPSConnection

from .box import create_box
from .operators import OperatorTable


def fetch_yituliu_box(token: str, table: OperatorTable, timeout: int) -> dict:
    """读取一图流保存的账号练度，输出项目使用的 box 格式。"""
    token = token.strip()
    if not token:
        raise RuntimeError("请输入一图流只读 Token。")
    if not token.isascii() or any(not 33 <= ord(char) <= 126 for char in token):
        raise RuntimeError("一图流 Token 包含无效字符。")
    with closing(HTTPSConnection("backend.yituliu.cn", timeout=timeout)) as connection:
        connection.request("GET", "/open-api/operator/info", headers={"Authorization": token})
        with connection.getresponse() as response:
            if response.status != 200:
                raise RuntimeError(f"一图流接口返回 HTTP {response.status}。")
            result = json.load(response)
    if not isinstance(result, dict):
        raise RuntimeError("一图流接口返回的格式无效。")
    code = result.get("code")
    if code == 20010:
        raise RuntimeError("一图流 Token 没有读取权限。")
    if code == 20027:
        raise RuntimeError("一图流 Token 无效或已过期。")
    if code != 200:
        raise RuntimeError("一图流接口未返回成功状态。")
    data = result.get("data")
    if not isinstance(data, list) or not data:
        raise RuntimeError("一图流账号没有练度快照，请先在「我的干员」导入目标账号。")

    operators = []
    for item in data:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]:
            raise RuntimeError("一图流干员记录缺少 ID，无法保存。")
        operator = table.by_id(item["id"])
        row = {
            "id": item["id"], "own": True,
            "name": operator.name if operator else item.get("name") or item["id"],
            "elite": item.get("evolvePhase"), "level": item.get("level"),
            "potential": item.get("potentialRank"),
        }
        if operator:
            row["rarity"] = operator.rarity
        for key in ("mainSkillLevel", "skills", "equips"):
            if key in item:
                row[key] = item[key]
        operators.append(row)
    return create_box(operators, "yituliu")
