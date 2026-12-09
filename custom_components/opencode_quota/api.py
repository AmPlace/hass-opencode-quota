"""OpenCode Go 额度 API 客户端（纯 HTTP，无第三方依赖）。

实测事实（2026-12-09）：
- GET https://opencode.ai/zen/go/v1/usage + Bearer key → 200
- 响应：{"usage": {"rolling|weekly|monthly": {"status","percent","resetsAt"}}}
- percent 是「已用百分比」0-100，剩余 = 100 - percent
- status 可能为 "rate-limited"（窗口提前关闭），不能只看 percent
- resetsAt 为 UTC ISO8601 权威重置时间
- 空 User-Agent 会被 Cloudflare 拦（403 / error code: 1010）
- 无效 key → 401 {"type":"error","error":{"type":"AuthError",...}}
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone

import aiohttp

from .const import (
    GO_USAGE_URL,
    REQUEST_TIMEOUT,
    STATUS_OK,
    STATUS_RATE_LIMITED,
    USER_AGENT,
    WINDOWS,
)

_LOGGER = logging.getLogger(__name__)


class OpenCodeAuthError(Exception):
    """API key 无效（401/403）。"""


class OpenCodeApiError(Exception):
    """其他 API 错误（网络/5xx/格式异常）。"""


@dataclass(frozen=True)
class WindowUsage:
    """单个额度窗口。"""

    name: str
    status: str
    used_percent: float
    resets_at: datetime | None

    @property
    def remaining_percent(self) -> float:
        """剩余百分比。服务端只给已用，剩余必须自己算。"""
        return max(0.0, 100.0 - self.used_percent)

    @property
    def is_rate_limited(self) -> bool:
        return self.status == STATUS_RATE_LIMITED

    @property
    def is_ok(self) -> bool:
        return self.status == STATUS_OK


@dataclass(frozen=True)
class QuotaSnapshot:
    """一次完整采样。"""

    windows: dict[str, WindowUsage]
    fetched_at: datetime


def _parse_reset(value: object) -> datetime | None:
    """解析 UTC ISO8601（如 2026-12-09T18:02:57.125Z）。"""
    if not isinstance(value, str) or not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        _LOGGER.debug("无法解析 resetsAt: %r", value)
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _parse_percent(value: object) -> float:
    """percent 是已用百分比；容错数字/数字字符串。"""
    try:
        pct = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0
    return min(100.0, max(0.0, pct))


def parse_usage(payload: dict) -> QuotaSnapshot:
    """把 /v1/usage 响应解析成快照。缺窗口时跳过，不虚构。"""
    usage = payload.get("usage") if isinstance(payload, dict) else None
    if not isinstance(usage, dict):
        raise OpenCodeApiError("响应缺少 usage 字段")

    windows: dict[str, WindowUsage] = {}
    for name in WINDOWS:
        raw = usage.get(name)
        if not isinstance(raw, dict):
            _LOGGER.debug("窗口 %s 未返回，跳过", name)
            continue
        windows[name] = WindowUsage(
            name=name,
            status=str(raw.get("status") or "unknown"),
            used_percent=_parse_percent(raw.get("percent")),
            resets_at=_parse_reset(raw.get("resetsAt")),
        )

    if not windows:
        raise OpenCodeApiError("响应中没有任何已知窗口")

    return QuotaSnapshot(windows=windows, fetched_at=datetime.now(timezone.utc))


class OpenCodeQuotaClient:
    """最小 HTTP 客户端。"""

    def __init__(self, api_key: str, session: aiohttp.ClientSession) -> None:
        self._api_key = api_key
        self._session = session

    async def async_fetch(self) -> QuotaSnapshot:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            # 必须有 UA，否则 Cloudflare 1010
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        }
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                async with self._session.get(
                    GO_USAGE_URL, headers=headers
                ) as resp:
                    if resp.status in (401, 403):
                        body = await resp.text()
                        raise OpenCodeAuthError(
                            f"API key 被拒绝（HTTP {resp.status}）: {body[:120]}"
                        )
                    if resp.status != 200:
                        body = await resp.text()
                        raise OpenCodeApiError(
                            f"HTTP {resp.status}: {body[:120]}"
                        )
                    text = await resp.text()
        except asyncio.TimeoutError as err:
            raise OpenCodeApiError("请求超时") from err
        except aiohttp.ClientError as err:
            raise OpenCodeApiError(f"网络错误: {err}") from err

        try:
            payload = json.loads(text)
        except ValueError as err:
            raise OpenCodeApiError(f"响应不是合法 JSON: {text[:120]}") from err

        return parse_usage(payload)
