"""Config flow：填 OpenCode Go API key，即时校验后建档。"""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    OpenCodeApiError,
    OpenCodeAuthError,
    OpenCodeQuotaClient,
)
from .const import (
    CONF_API_KEY,
    CONF_INTERVAL,
    CONF_LOW_THRESHOLD,
    DEFAULT_INTERVAL,
    DEFAULT_LOW_THRESHOLD,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


async def _validate_key(hass: HomeAssistant, api_key: str) -> None:
    """用真实请求校验 key。抛 OpenCodeAuthError / OpenCodeApiError。"""
    session = async_get_clientsession(hass)
    client = OpenCodeQuotaClient(api_key, session)
    await client.async_fetch()


class OpenCodeQuotaConfigFlow(ConfigFlow, domain=DOMAIN):
    """单步配置：只要 API key。"""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            api_key = user_input[CONF_API_KEY].strip()
            if not api_key:
                errors["base"] = "invalid_auth"
            else:
                try:
                    await _validate_key(self.hass, api_key)
                except OpenCodeAuthError:
                    errors["base"] = "invalid_auth"
                except OpenCodeApiError as err:
                    _LOGGER.warning("校验 API key 时出错: %s", err)
                    errors["base"] = "cannot_connect"
                else:
                    # 用 key 的指纹做唯一性，不存明文到 unique_id
                    await self.async_set_unique_id(
                        f"opencode_go_{abs(hash(api_key)) % (10**10)}"
                    )
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(
                        title="OpenCode 额度",
                        data={CONF_API_KEY: api_key},
                    )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_API_KEY): TextSelector(
                        TextSelectorConfig(
                            type=TextSelectorType.PASSWORD,
                            autocomplete="off",
                        )
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> FlowResult:
        """key 失效（401）时 HA 自动进入此步（官方 reauth 流程要求）。"""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """让用户输入新 key，校验后更新原 entry。"""
        errors: dict[str, str] = {}
        entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )

        if user_input is not None:
            api_key = user_input[CONF_API_KEY].strip()
            try:
                await _validate_key(self.hass, api_key)
            except OpenCodeAuthError:
                errors["base"] = "invalid_auth"
            except OpenCodeApiError:
                errors["base"] = "cannot_connect"
            else:
                if entry is not None:
                    self.hass.config_entries.async_update_entry(
                        entry, data={**entry.data, CONF_API_KEY: api_key}
                    )
                    await self.hass.config_entries.async_reload(entry.entry_id)
                return self.async_abort(reason="reauth_successful")

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_API_KEY): TextSelector(
                        TextSelectorConfig(
                            type=TextSelectorType.PASSWORD,
                            autocomplete="off",
                        )
                    ),
                }
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return OpenCodeQuotaOptionsFlow()


class OpenCodeQuotaOptionsFlow(OptionsFlow):
    """可调轮询间隔与告警阈值。"""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_INTERVAL,
                        default=current.get(CONF_INTERVAL, DEFAULT_INTERVAL),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=60,
                            max=3600,
                            step=30,
                            mode=NumberSelectorMode.BOX,
                            unit_of_measurement="s",
                        )
                    ),
                    vol.Required(
                        CONF_LOW_THRESHOLD,
                        default=current.get(
                            CONF_LOW_THRESHOLD, DEFAULT_LOW_THRESHOLD
                        ),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=1,
                            max=100,
                            step=1,
                            mode=NumberSelectorMode.SLIDER,
                            unit_of_measurement="%",
                        )
                    ),
                }
            ),
        )
