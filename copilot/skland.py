"""通过鹰角扫码授权，从森空岛读取所选角色的练度。一个客户端只用于一次同步。"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from contextlib import closing
from dataclasses import dataclass
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from threading import Event
from time import monotonic, time
from typing import Callable
from urllib.parse import urlencode
from uuid import uuid4

from .box import create_box
from .operators import OperatorTable

PASSPORT = "as.hypergryph.com"
SKLAND = "zonai.skland.com"
APP_CODE = "4ca99fa6b56cc2ba"  # 森空岛的公开应用标识
USER_AGENT = "ArknightsCopilot/0.6 (Windows)"
MODULES = Path(__file__).resolve().parents[1] / "data" / "module_branches.json"


class SklandError(RuntimeError):
    """向界面提供简短提示，不转发可能含有登录信息的服务端原文。"""


@dataclass(frozen=True, repr=False)
class Role:
    uid: str
    nickname: str
    channel: str

    def label(self) -> str:
        return f"{self.nickname}　{self.channel}　尾号 {self.uid[-4:]}"


def _required(data: dict, key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value or not value.isascii() or not value.isprintable():
        raise SklandError("登录响应不完整，请重新扫码。")
    return value


def _data(result: dict, action: str) -> dict:
    status = result.get("status", result.get("code"))
    if status != 0 or not isinstance(result.get("data"), dict):
        code = f"（错误码 {status}）" if type(status) is int else ""
        raise SklandError(f"{action}失败{code}。请检查系统时间和手机上的授权提示，再重新扫码。")
    return result["data"]


class SklandClient:
    def __init__(self, stop: Event, timeout: int = 12):
        self.stop = stop
        self.timeout = timeout
        self._cred = self._token = ""
        self._roles: list[Role] = []

    def close(self) -> None:
        self._cred = self._token = ""
        self._roles.clear()

    def _request(self, host: str, path: str, *, body: dict | None = None, headers: dict | None = None) -> dict:
        if self.stop.is_set():
            raise SklandError("同步已取消。")
        request_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if host == PASSPORT:
            request_headers.update({"Origin": "https://user.hypergryph.com", "Referer": "https://user.hypergryph.com/"})
        if headers:
            request_headers.update(headers)
        payload = None
        if body is not None:
            request_headers["Content-Type"] = "application/json"
            payload = json.dumps(body).encode()
        try:
            with closing(HTTPSConnection(host, timeout=self.timeout)) as conn:
                conn.request("POST" if body is not None else "GET", path, payload, request_headers)
                with conn.getresponse() as response:
                    if response.status == 429:
                        raise SklandError("请求过于频繁，请稍后再试。")
                    if response.status != 200:
                        raise SklandError(f"登录或读取练度失败（HTTP {response.status}），请稍后再试。")
                    result = json.load(response)
        except (HTTPException, OSError, ValueError):
            raise SklandError("连接鹰角或森空岛失败，请检查网络后重试。") from None
        if self.stop.is_set():
            raise SklandError("同步已取消。")
        if not isinstance(result, dict):
            raise SklandError("森空岛返回格式异常，请稍后重试。")
        return result

    def create_login(self) -> str:
        self.close()
        result = self._request(PASSPORT, "/general/v1/gen_scan/login", body={"appCode": APP_CODE})
        return _required(_data(result, "申请二维码"), "scanId")

    def wait_for_login(self, scan_id: str, on_scanned: Callable[[], None], timeout: int = 120) -> None:
        deadline = monotonic() + timeout
        scanned = False
        while not self.stop.is_set():
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise SklandError("二维码已过期，请重新生成。")
            if self.stop.wait(min(2, remaining)):
                break
            if monotonic() >= deadline:
                continue
            status = self.check_login(scan_id)
            if status == 0:
                return
            if status == 101 and not scanned:
                scanned = True
                on_scanned()
        raise SklandError("同步已取消。")

    def check_login(self, scan_id: str) -> int:
        """100 等待扫码，101 等待手机确认，0 已成功授权。"""
        query = urlencode({"scanId": scan_id})
        result = self._request(PASSPORT, "/general/v1/scan_status?" + query)
        status = result.get("status")
        if status in (100, 101):
            return status
        if status == 102:
            raise SklandError("二维码已过期，请重新生成。")
        if status == 103:
            raise SklandError("本次扫码未完成，请重新生成二维码。")
        scan_code = _required(_data(result, "扫码确认"), "scanCode")
        auth = self._request(PASSPORT, "/user/auth/v1/token_by_scan_code", body={"scanCode": scan_code})
        grant = self._request(
            PASSPORT, "/user/oauth2/v2/grant",
            body={"token": _required(_data(auth, "鹰角登录"), "token"), "appCode": APP_CODE, "type": 0},
            headers={"X-DeviceType": "7", "X-OSVer": "Windows", "X-DeviceId": uuid4().hex,
                     "X-DeviceModel": "ArknightsCopilot", "X-Captcha-Version": "4.0"},
        )
        session = self._request(
            SKLAND, "/web/v1/user/auth/generate_cred_by_code",
            body={"kind": 1, "code": _required(_data(grant, "森空岛授权"), "code")},
            headers={"platform": "3", "vName": "1.0.0", "timestamp": str(int(time())), "dId": USER_AGENT},
        )
        data = _data(session, "森空岛登录")
        self._cred, self._token = _required(data, "cred"), _required(data, "token")
        return 0

    def _read(self, path: str, query: str, action: str) -> dict:
        if not self._cred or not self._token:
            raise SklandError("请先使用森空岛扫码。")
        # 森空岛网页客户端的签名包含固定顺序的四个请求头及不带问号的查询串。
        stamp = str(int(time() - 0.3))
        headers = {"platform": "3", "timestamp": stamp, "dId": USER_AGENT, "vName": "1.2.0"}
        message = path + query + stamp + json.dumps(headers, separators=(",", ":"))
        digest = hmac.new(self._token.encode(), message.encode(), hashlib.sha256).hexdigest()
        headers.update({"cred": self._cred, "sign": hashlib.md5(digest.encode(), usedforsecurity=False).hexdigest()})
        result = self._request(SKLAND, path + ("?" + query if query else ""), headers=headers)
        return _data(result, action)

    def roles(self) -> list[Role]:
        self._roles.clear()
        data = self._read("/api/v1/game/player/binding", "", "读取绑定角色")
        roles = []
        for game in data.get("list") or []:
            if not isinstance(game, dict) or game.get("appCode") != "arknights":
                continue
            for item in game.get("bindingList") or []:
                if not isinstance(item, dict):
                    continue
                uid = str(item.get("uid", ""))
                if re.fullmatch(r"[0-9]{1,24}", uid) and not any(role.uid == uid for role in roles):
                    roles.append(Role(uid, str(item.get("nickName") or "未命名角色"),
                                      str(item.get("channelName") or "未知区服")))
        if not roles:
            raise SklandError("没有找到绑定的《明日方舟》角色，请先在森空岛确认账号和区服。")
        self._roles = roles
        return list(roles)

    def fetch_box(self, role: Role, table: OperatorTable) -> dict:
        if role not in self._roles:
            raise SklandError("请选择当前账号绑定的角色。")
        data = self._read("/api/v1/game/cultivate/player", urlencode({"uid": role.uid}), "读取干员练度")
        return convert_characters(data.get("characters"), table)


def _number(value: object, lower: int, upper: int) -> int | None:
    return value if type(value) is int and lower <= value <= upper else None


def convert_characters(characters: object, table: OperatorTable) -> dict:
    """只保留 BOX 字段。森空岛的潜能从 0 开始计，技能顺序对应游戏技能槽。"""
    if not isinstance(characters, list) or not characters:
        raise SklandError("所选角色没有干员记录，请在森空岛确认角色数据。")
    branches = json.loads(MODULES.read_text(encoding="utf-8"))
    rows = []
    seen = set()
    for item in characters:
        char_id = item.get("id") if isinstance(item, dict) else None
        if (not isinstance(char_id, str) or not re.fullmatch(r"char_[A-Za-z0-9_]+", char_id)
                or char_id in seen):
            raise SklandError("森空岛干员 ID 异常，已保留原快照。")
        seen.add(char_id)
        operator = table.by_id(char_id)
        level = _number(item.get("level"), 1, 90)
        elite = _number(item.get("evolvePhase"), 0, 2)
        if level is None or elite is None:
            raise SklandError("森空岛干员等级或精英化数据异常，已保留原快照。")
        potential = _number(item.get("potentialRank"), 0, 5)
        row = {
            "id": char_id, "name": operator.name if operator else char_id, "own": True,
            "elite": elite, "level": level, "potential": potential + 1 if potential is not None else None,
            "mainSkillLevel": _number(item.get("mainSkillLevel"), 1, 7),
        }
        if operator:
            row["rarity"] = operator.rarity
        if isinstance(item.get("skills"), list):
            skills = []
            for skill in item["skills"]:
                skill = skill if isinstance(skill, dict) else {}
                slot = {"level": _number(skill.get("level"), 0, 3)}
                if isinstance(skill.get("id"), str) and re.fullmatch(r"[A-Za-z0-9_-]+", skill["id"]):
                    slot["id"] = skill["id"]
                skills.append(slot)
            row["skills"] = skills
        if isinstance(item.get("equips"), list):
            equips = []
            for equip in item["equips"]:
                key = equip.get("id") if isinstance(equip, dict) else None
                if not isinstance(key, str) or not re.fullmatch(r"uniequip_[A-Za-z0-9_]+", key) or branches.get(key) == "":
                    continue
                level = 0 if equip.get("locked") is True else _number(equip.get("level"), 0, 3)
                entry = {"id": key, "level": level}
                if key in branches:
                    entry["type"] = branches[key]
                equips.append(entry)
            row["equips"] = equips
        rows.append(row)
    return create_box(rows, "skland")
