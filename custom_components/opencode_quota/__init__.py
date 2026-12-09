"""OpenCode 额度监控集成。

把 OpenCode Go 订阅的三档额度窗口（rolling/weekly/monthly）做成 HA 传感器，
供告警自动化使用。默认只读、默认 300s 轮询。
"""
from __future__ import annotations

import logging
from datetime import timedelta

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import (
    ConfigEntryAuthFailed,
    DataUpdateCoordinator,
    UpdateFailed,
)

from .api import (
    OpenCodeApiError,
    OpenCodeAuthError,
    OpenCodeQuotaClient,
    QuotaSnapshot,
)
from .const import (
    CONF_API_KEY,
    CONF_INTERVAL,
    DEFAULT_INTERVAL,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS = ["sensor", "binary_sensor"]


class OpenCodeQuotaCoordinator(DataUpdateCoordinator[QuotaSnapshot]):
    """定时拉取额度。

    失败策略：
    - 401/403 → ConfigEntryAuthFailed（HA 会提示重新认证）
    - 其他 → UpdateFailed，但保留 self.data 上次好数据（HA coordinator 语义：
      抛出 UpdateFailed 时不会覆盖 data，实体继续用旧值并标记 unavailable 之外的
      情况由 available 属性决定）。
    """

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        session: aiohttp.ClientSession,
        api_key: str,
        interval: int,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=interval),
            config_entry=entry,
        )
        self._client = OpenCodeQuotaClient(api_key, session)
        self.entry = entry

    async def _async_update_data(self) -> QuotaSnapshot:
        try:
            snapshot = await self._client.async_fetch()
        except OpenCodeAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except OpenCodeApiError as err:
            raise UpdateFailed(str(err)) from err

        _LOGGER.debug(
            "额度更新: %s",
            {n: (w.used_percent, w.status) for n, w in snapshot.windows.items()},
        )
        return snapshot


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    api_key = entry.data[CONF_API_KEY]
    interval = entry.options.get(CONF_INTERVAL, DEFAULT_INTERVAL)
    session = async_get_clientsession(hass)

    coordinator = OpenCodeQuotaCoordinator(
        hass, entry, session, api_key, interval
    )
    # 官方语义（helpers/update_coordinator.py::_async_config_entry_first_refresh）：
    # 首次刷新失败会抛 ConfigEntryNotReady，HA 自动退避重试 setup；
    # 其中 ConfigEntryAuthFailed 会被 raise_on_auth_failed=True 向上抛，触发 reauth。
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """选项变化后重载。"""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return unloaded
