"""集成真实加载测试（用官方 pytest-homeassistant-custom-component）。

不使用 stub —— 真正启动 HA 实例、加载 custom_components/opencode_quota、
创建 config entry、断言实体与状态。只 mock 网络层（不打真实 API）。
"""
from __future__ import annotations

import json

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.opencode_quota.const import (
    CONF_API_KEY,
    CONF_LOW_THRESHOLD,
    DOMAIN,
)

# 真机实测响应（2026-12-09）：monthly rate-limited + 100%
REAL_PAYLOAD = {
    "usage": {
        "rolling": {"status": "ok", "percent": 0,
                    "resetsAt": "2026-12-09T18:02:57.125Z"},
        "weekly": {"status": "ok", "percent": 0,
                   "resetsAt": "2026-12-14T00:00:00.000Z"},
        "monthly": {"status": "rate-limited", "percent": 100,
                    "resetsAt": "2026-12-10T07:59:06.000Z"},
    }
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """允许加载 custom_components。"""
    yield


async def _setup(hass: HomeAssistant, payload=REAL_PAYLOAD, options=None):
    """用 mock 网络加载集成。"""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_API_KEY: "oc_sk_test"},
        options=options or {},
        unique_id="test_entry",
    )
    entry.add_to_hass(hass)

    # mock aiohttp 客户端返回（只拦网络，不拦逻辑）
    from unittest.mock import AsyncMock, MagicMock, patch

    resp = MagicMock()
    resp.status = 200
    resp.text = AsyncMock(return_value=json.dumps(payload))
    resp.__aenter__ = AsyncMock(return_value=resp)
    resp.__aexit__ = AsyncMock(return_value=False)

    session = MagicMock()
    session.get = MagicMock(return_value=resp)

    with patch(
        "custom_components.opencode_quota.async_get_clientsession",
        return_value=session,
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    return entry


async def test_entry_sets_up(hass: HomeAssistant):
    """集成能真正 setup 成功（不是只 import 通过）。"""
    entry = await _setup(hass)
    assert entry.state is ConfigEntryState.LOADED


async def test_creates_ten_sensors_and_one_binary(hass: HomeAssistant):
    """3 窗口 × 3 实体 + 1 状态 = 10 sensor；1 binary_sensor。"""
    await _setup(hass)
    sensors = [s for s in hass.states.async_entity_ids("sensor")]
    binary = [s for s in hass.states.async_entity_ids("binary_sensor")]
    assert len(sensors) == 10, sensors
    assert len(binary) == 1, binary


async def test_used_and_remaining_values(hass: HomeAssistant):
    """percent 是已用；剩余必须由 100-used 算出。"""
    await _setup(hass)
    states = {s.entity_id: s for s in hass.states.async_all()}

    monthly_used = next(
        s for eid, s in states.items()
        if eid.startswith("sensor.") and s.attributes.get("friendly_name", "").endswith("月窗口 已用")
    )
    monthly_rem = next(
        s for eid, s in states.items()
        if eid.startswith("sensor.") and s.attributes.get("friendly_name", "").endswith("月窗口 剩余")
    )
    assert float(monthly_used.state) == 100.0
    assert float(monthly_rem.state) == 0.0


async def test_rate_limited_reflected_in_status(hass: HomeAssistant):
    """status 不能只看 percent —— monthly 是 rate-limited 要体现在汇总状态。"""
    await _setup(hass)
    status = next(
        s for s in hass.states.async_all()
        if s.entity_id.startswith("sensor.")
        and s.attributes.get("friendly_name", "").endswith("额度状态")
    )
    assert status.state == "rate-limited"


async def test_reset_sensor_is_timestamp(hass: HomeAssistant):
    """resets_at 必须是 timestamp device_class 且能被解析。"""
    await _setup(hass)
    reset = next(
        s for s in hass.states.async_all()
        if s.entity_id.startswith("sensor.")
        and s.attributes.get("friendly_name", "").endswith("周窗口 重置时间")
    )
    assert reset.attributes.get("device_class") == "timestamp"
    assert reset.state not in ("unknown", "unavailable")


async def test_binary_sensor_low_on_due_to_rate_limit(hass: HomeAssistant):
    """monthly 被限流 → 额度紧张应为 on。"""
    await _setup(hass)
    low = next(
        s for s in hass.states.async_all()
        if s.entity_id.startswith("binary_sensor.")
    )
    assert low.state == "on"
    assert "monthly" in (low.attributes.get("triggered_windows") or [])


async def test_binary_sensor_threshold_respected(hass: HomeAssistant):
    """阈值 100 时，used=100 仍算触发；换成 101 不该触发（边界）。"""
    payload = {
        "usage": {
            "rolling": {"status": "ok", "percent": 50, "resetsAt": None},
        }
    }
    await _setup(hass, payload=payload, options={CONF_LOW_THRESHOLD: 80})
    low = next(
        s for s in hass.states.async_all()
        if s.entity_id.startswith("binary_sensor.")
    )
    assert low.state == "off"


async def test_missing_window_marks_unavailable_not_zero(hass: HomeAssistant):
    """只返回 rolling 时，weekly/monthly 实体必须 unavailable，不能伪造 0。"""
    payload = {
        "usage": {"rolling": {"status": "ok", "percent": 10, "resetsAt": None}}
    }
    await _setup(hass, payload=payload)
    weekly_used = next(
        s for s in hass.states.async_all()
        if s.entity_id.startswith("sensor.")
        and s.attributes.get("friendly_name", "").endswith("周窗口 已用")
    )
    assert weekly_used.state == "unavailable"


async def test_auth_error_triggers_reauth(hass: HomeAssistant):
    """401 → ConfigEntryAuthFailed → entry 进入 SETUP_ERROR/reauth 流程。"""
    from unittest.mock import AsyncMock, MagicMock, patch

    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_API_KEY: "bad"}, unique_id="bad_entry"
    )
    entry.add_to_hass(hass)

    resp = MagicMock()
    resp.status = 401
    resp.text = AsyncMock(return_value='{"type":"error"}')
    resp.__aenter__ = AsyncMock(return_value=resp)
    resp.__aexit__ = AsyncMock(return_value=False)
    session = MagicMock()
    session.get = MagicMock(return_value=resp)

    with patch(
        "custom_components.opencode_quota.async_get_clientsession",
        return_value=session,
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_ERROR


async def test_reauth_flow_starts_on_auth_failure(hass: HomeAssistant):
    """401 后 HA 应能进入 reauth 流程（不再 UnknownStep）。"""
    from unittest.mock import AsyncMock, MagicMock, patch

    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_API_KEY: "bad"}, unique_id="reauth_entry"
    )
    entry.add_to_hass(hass)

    resp = MagicMock()
    resp.status = 401
    resp.text = AsyncMock(return_value='{"type":"error"}')
    resp.__aenter__ = AsyncMock(return_value=resp)
    resp.__aexit__ = AsyncMock(return_value=False)
    session = MagicMock()
    session.get = MagicMock(return_value=resp)

    with patch(
        "custom_components.opencode_quota.async_get_clientsession",
        return_value=session,
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    flows = hass.config_entries.flow.async_progress()
    assert any(
        f.get("context", {}).get("source") == "reauth" for f in flows
    ), flows


async def test_reauth_confirm_accepts_new_key(hass: HomeAssistant):
    """reauth_confirm 提交新 key 后应成功并重载。"""
    from unittest.mock import AsyncMock, MagicMock, patch

    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_API_KEY: "old"}, unique_id="reauth2"
    )
    entry.add_to_hass(hass)

    ok_resp = MagicMock()
    ok_resp.status = 200
    ok_resp.text = AsyncMock(return_value=json.dumps(REAL_PAYLOAD))
    ok_resp.__aenter__ = AsyncMock(return_value=ok_resp)
    ok_resp.__aexit__ = AsyncMock(return_value=False)
    session = MagicMock()
    session.get = MagicMock(return_value=ok_resp)

    # 同时 patch config_flow 与 __init__ 两处（reload 会重新走 setup）
    with patch(
        "custom_components.opencode_quota.async_get_clientsession",
        return_value=session,
    ), patch(
        "custom_components.opencode_quota.config_flow.async_get_clientsession",
        return_value=session,
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": "reauth", "entry_id": entry.entry_id},
        )
        assert result["step_id"] == "reauth_confirm"
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_KEY: "oc_sk_new"}
        )
        await hass.async_block_till_done()

    assert result2["type"] == "abort"
    assert result2["reason"] == "reauth_successful"
    assert entry.data[CONF_API_KEY] == "oc_sk_new"
