"""通过兼容 Chat Completions 的接口请求作业 JSON。"""

from __future__ import annotations

import json
import math
import os
import re
from contextlib import closing
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from urllib.parse import urlsplit

DEEPSEEK_API_BASE = "https://api.deepseek.com"
DEEPSEEK_MODEL = "deepseek-flash"
MAX_RESPONSE_BYTES = 2 * 1024 * 1024


class ModelAPIError(RuntimeError):
    """模型配置、连接或响应无效。"""


def deepseek_api_key_from_env() -> str:
    return os.environ.get("COPILOT_API_KEY", "").strip() or os.environ.get("DEEPSEEK_API_KEY", "").strip()


def _endpoint(base_url: str) -> tuple[type[HTTPConnection], str, int | None, str]:
    base_url = base_url.strip()
    if not base_url or any(not 33 <= ord(char) <= 126 for char in base_url):
        raise ModelAPIError("请填写有效的模型 API Base URL。")
    try:
        parsed = urlsplit(base_url)
        host, port = parsed.hostname, parsed.port
    except ValueError:
        raise ModelAPIError("模型 API Base URL 格式无效。") from None
    if not host or parsed.username is not None or parsed.query or parsed.fragment:
        raise ModelAPIError("模型 API Base URL 只填写服务地址和路径。")
    if parsed.scheme == "https":
        connection_type = HTTPSConnection
    elif parsed.scheme == "http" and host in {"localhost", "127.0.0.1", "::1"}:
        connection_type = HTTPConnection
    else:
        raise ModelAPIError("模型 API 请使用 HTTPS，本机回环地址可使用 HTTP。")
    path = parsed.path.rstrip("/")
    if not path.endswith("/chat/completions"):
        path += "/chat/completions"
    return connection_type, host, port, path


def _http_error(status: int) -> ModelAPIError:
    hints = {
        400: "检查模型名、接口兼容性和模型上下文长度",
        401: "检查 API Key 是否正确",
        402: "检查服务商账户余额",
        403: "检查 API Key 与模型访问权限",
        404: "检查 Base URL 和模型名",
        429: "检查服务商额度或请求频率",
    }
    hint = hints.get(status, "检查模型服务状态")
    if 300 <= status < 400:
        hint = "请填写模型服务的直接 API 地址"
    return ModelAPIError(f"模型接口返回 HTTP {status}，{hint}。")


def _response_content(body: bytes) -> str:
    try:
        response = json.loads(body)
        choice = response["choices"][0]
        message = choice["message"]
        reason = choice.get("finish_reason")
        content = message.get("content")
        refusal = message.get("refusal")
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError):
        raise ModelAPIError("模型接口未返回有效的 Chat Completions 响应。") from None
    if reason == "length":
        raise ModelAPIError("模型回复被截断。请尝试更少的参考作业或更长输出的模型。")
    if refusal or reason == "content_filter":
        raise ModelAPIError("模型服务拒绝生成该作业。")
    if not isinstance(content, str) or not content.strip():
        raise ModelAPIError("模型没有返回作业内容，请重试或更换模型。")
    return content.strip()


def _invalid_json_constant(value: str) -> None:
    raise ValueError(value)


def complete_json(
    base_url: str,
    model: str,
    api_key: str,
    *,
    system: str,
    user: str,
    timeout: float = 90.0,
) -> dict:
    """请求一次模型并解析其 JSON 对象。"""
    model = model.strip()
    api_key = api_key.strip()
    if not model:
        raise ModelAPIError("请输入模型名。")
    if not api_key or any(not 33 <= ord(char) <= 126 for char in api_key):
        raise ModelAPIError("请输入有效的模型 API Key。")
    if not math.isfinite(timeout) or timeout <= 0:
        raise ModelAPIError("模型请求的超时时间必须是正数。")
    connection_type, host, port, path = _endpoint(base_url)
    request = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "stream": False,
    }, ensure_ascii=False).encode("utf-8")

    try:
        with closing(connection_type(host, port, timeout=timeout)) as connection:
            connection.request("POST", path, body=request, headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            })
            with connection.getresponse() as response:
                if not 200 <= response.status < 300:
                    raise _http_error(response.status)
                body = response.read(MAX_RESPONSE_BYTES + 1)
    except TimeoutError:
        raise ModelAPIError("等待模型回复超时，请重试或延长超时时间。") from None
    except (OSError, HTTPException):
        raise ModelAPIError("无法连接模型接口，请检查 Base URL 和网络。") from None

    if len(body) > MAX_RESPONSE_BYTES:
        raise ModelAPIError("模型接口返回的数据太大。")
    content = _response_content(body)
    fenced = re.fullmatch(r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n```", content, re.IGNORECASE | re.DOTALL)
    if fenced:
        content = fenced[1]
    try:
        job = json.loads(content, parse_constant=_invalid_json_constant)
    except (ValueError, RecursionError):
        raise ModelAPIError("模型回复不是有效的作业 JSON，请重试或更换模型。") from None
    if not isinstance(job, dict):
        raise ModelAPIError("模型回复的作业必须是一个 JSON 对象。")
    return job
