"""prts.plus（MAA 作业站）作业查询、下载和通关点赞。

接口（2026-12 实测）：
- 列表 `GET /copilot/query?levelKeyword=<内部ID>&page=1&limit=20`
  返回的 `content` 只有编队，**没有 actions**；
- 详情 `GET /copilot/get/<id>` 才有完整动作序列。
- 点赞 `POST /copilot/rating` 只发送作业 ID 和 Like。

`levelKeyword` 必须是内部 ID（如 `main_01-07`）；传错不会报错，而是返回全部关卡，
所以调用方必须自己校验 `stage_name`。
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from http.client import HTTPException, HTTPSConnection
from typing import Any

from .model import Job, Oper, Group

BASE = "https://prts.maa.plus"
USER_AGENT = "arknights-ai-copilot/0.6"


class PrtsError(RuntimeError):
    pass


@dataclass
class JobSummary:
    id: int
    title: str = ""
    uploader: str = ""
    views: int = 0
    rating_level: int = 0
    rating_ratio: float = 0.0
    like: int = 0
    dislike: int = 0
    comments_count: int = 0
    hot_score: float = 0.0
    not_enough_rating: bool = False
    upload_time: str = ""
    stage_name: str = ""
    difficulty: int | None = None
    opers: list[dict[str, Any]] = field(default_factory=list)
    groups: list[dict[str, Any]] = field(default_factory=list)
    content: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_api(cls, item: dict[str, Any]) -> "JobSummary":
        content: dict[str, Any] = {}
        raw = item.get("content")
        if isinstance(raw, str) and raw.strip():
            try:
                content = json.loads(raw)
            except json.JSONDecodeError:
                content = {}
        elif isinstance(raw, dict):
            content = raw

        doc = content.get("doc") or {}
        return cls(
            id=int(item.get("id", 0)),
            title=str(doc.get("title") or ""),
            uploader=str(item.get("uploader") or ""),
            views=int(item.get("views", 0) or 0),
            rating_level=int(item.get("rating_level", 0) or 0),
            rating_ratio=float(item.get("rating_ratio", 0.0) or 0.0),
            like=int(item.get("like", 0) or 0),
            dislike=int(item.get("dislike", 0) or 0),
            comments_count=int(item.get("comments_count", 0) or 0),
            hot_score=float(item.get("hot_score", 0.0) or 0.0),
            not_enough_rating=bool(item.get("not_enough_rating", False)),
            upload_time=str(item.get("upload_time") or ""),
            stage_name=str(content.get("stage_name") or ""),
            difficulty=content.get("difficulty"),
            opers=content.get("opers") or [],
            groups=content.get("groups") or [],
            content=content,
        )

    def to_job(self) -> Job:
        return Job(
            stage_name=self.stage_name,
            opers=[Oper.from_dict(o) for o in self.opers],
            groups=[Group.from_dict(g) for g in self.groups],
            actions=[],
            doc=self.content.get("doc"),
            minimum_required=self.content.get("minimum_required"),
        )

    @property
    def squad_size(self) -> int:
        return len(self.opers) + len(self.groups)


def _request_json(path: str, params: dict[str, Any] | None = None, timeout: float = 30.0) -> Any:
    url = BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise PrtsError(f"作业站返回 HTTP {exc.code}：{url}") from exc
    except urllib.error.URLError as exc:
        raise PrtsError(f"连不上作业站：{exc.reason}") from exc

    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise PrtsError(f"作业站返回的不是 JSON：{url}") from exc

    if payload.get("status_code") != 200:
        raise PrtsError(f"作业站错误 {payload.get('status_code')}：{payload.get('message') or url}")
    return payload.get("data")


@dataclass
class QueryResult:
    items: list[JobSummary] = field(default_factory=list)
    page: int = 1
    total: int = 0
    has_next: bool = False


def query(stage_id: str, page: int = 1, limit: int = 20, timeout: float = 30.0) -> QueryResult:
    data = _request_json(
        "/copilot/query",
        {"levelKeyword": stage_id, "page": page, "limit": limit},
        timeout=timeout,
    )
    if not isinstance(data, dict):
        raise PrtsError("作业站返回的列表格式不对")
    items = [JobSummary.from_api(item) for item in data.get("data") or [] if isinstance(item, dict)]
    return QueryResult(
        items=[item for item in items if item.stage_name == stage_id],
        page=int(data.get("page", page) or page),
        total=int(data.get("total", 0) or 0),
        has_next=bool(data.get("has_next")),
    )


def get(job_id: int, timeout: float = 30.0) -> JobSummary:
    data = _request_json(f"/copilot/get/{int(job_id)}", timeout=timeout)
    if not isinstance(data, dict):
        raise PrtsError(f"作业 {job_id} 的详情格式不对")
    return JobSummary.from_api(data)


def like(job_id: int, *, timeout: float = 5.0) -> None:
    """只提交一次正向评价，不发送账号、BOX、凭据或战斗记录。"""
    if type(job_id) is not int or job_id <= 0:
        raise ValueError("无效的作业 ID")
    body = json.dumps({"id": job_id, "rating": "Like"}).encode("utf-8")
    conn = HTTPSConnection(urllib.parse.urlsplit(BASE).netloc, timeout=timeout)
    try:
        conn.request("POST", "/copilot/rating", body=body, headers={
            "Content-Type": "application/json", "Accept": "application/json", "User-Agent": USER_AGENT,
        })
        response = conn.getresponse()
        if response.status != 200:
            raise PrtsError(f"作业站返回 HTTP {response.status}")
        payload = json.loads(response.read(65536))
        if not isinstance(payload, dict) or payload.get("status_code") != 200:
            raise PrtsError("作业站未确认点赞")
    except (OSError, HTTPException, ValueError) as exc:
        raise PrtsError("未取得作业站的点赞确认") from exc
    finally:
        conn.close()
