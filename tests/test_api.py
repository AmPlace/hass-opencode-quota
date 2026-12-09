"""OpenCode 额度 API 解析单元测试（不联网）。

用真机实测响应结构作为 fixture，确保解析、剩余计算、rate-limited 语义正确。
"""
from __future__ import annotations

from __future__ import annotations

from datetime import timezone

import pytest

from opencode_quota.api import OpenCodeApiError, parse_usage

# 真机实测响应（2026-12-09）：monthly 已 rate-limited 且 percent=100
REAL_RESPONSE = {
    "usage": {
        "rolling": {
            "status": "ok",
            "percent": 0,
            "resetsAt": "2026-12-09T18:02:57.125Z",
        },
        "weekly": {
            "status": "ok",
            "percent": 0,
            "resetsAt": "2026-12-14T00:00:00.000Z",
        },
        "monthly": {
            "status": "rate-limited",
            "percent": 100,
            "resetsAt": "2026-12-10T07:59:06.000Z",
        },
    }
}


def test_parses_three_windows():
    snap = parse_usage(REAL_RESPONSE)
    assert set(snap.windows) == {"rolling", "weekly", "monthly"}


def test_percent_is_used_not_remaining():
    snap = parse_usage(REAL_RESPONSE)
    monthly = snap.windows["monthly"]
    assert monthly.used_percent == 100.0
    assert monthly.remaining_percent == 0.0


def test_remaining_computed_from_used():
    snap = parse_usage(
        {"usage": {"rolling": {"status": "ok", "percent": 12, "resetsAt": None}}}
    )
    rolling = snap.windows["rolling"]
    assert rolling.used_percent == 12.0
    assert rolling.remaining_percent == 88.0


def test_rate_limited_detected():
    snap = parse_usage(REAL_RESPONSE)
    assert snap.windows["monthly"].is_rate_limited is True
    assert snap.windows["rolling"].is_rate_limited is False


def test_resets_at_parsed_as_utc():
    snap = parse_usage(REAL_RESPONSE)
    reset = snap.windows["rolling"].resets_at
    assert reset is not None
    assert reset.tzinfo is not None
    assert reset.astimezone(timezone.utc).year == 2026


def test_missing_window_skipped_not_faked():
    snap = parse_usage({"usage": {"rolling": {"status": "ok", "percent": 5}}})
    assert "weekly" not in snap.windows
    assert "monthly" not in snap.windows


def test_percent_clamped():
    snap = parse_usage({"usage": {"rolling": {"status": "ok", "percent": 150}}})
    assert snap.windows["rolling"].used_percent == 100.0
    snap2 = parse_usage({"usage": {"rolling": {"status": "ok", "percent": -5}}})
    assert snap2.windows["rolling"].used_percent == 0.0


def test_no_usage_field_raises():
    with pytest.raises(OpenCodeApiError):
        parse_usage({})


def test_no_known_windows_raises():
    with pytest.raises(OpenCodeApiError):
        parse_usage({"usage": {"other": {"status": "ok", "percent": 1}}})


def test_unknown_status_preserved():
    snap = parse_usage(
        {"usage": {"rolling": {"status": "weird", "percent": 1}}}
    )
    w = snap.windows["rolling"]
    assert w.status == "weird"
    assert w.is_ok is False
    assert w.is_rate_limited is False
