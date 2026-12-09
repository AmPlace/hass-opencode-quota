"""额度告警二元传感器：任一窗口已用超过阈值即为 on。"""
from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import OpenCodeQuotaCoordinator
from .const import CONF_LOW_THRESHOLD, DEFAULT_LOW_THRESHOLD, DOMAIN


async def async_setup_entry(
    hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: OpenCodeQuotaCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([QuotaLowBinarySensor(coordinator, entry)])


class QuotaLowBinarySensor(
    CoordinatorEntity[OpenCodeQuotaCoordinator], BinarySensorEntity
):
    """任一窗口 used >= 阈值 → on；或被 rate-limited 也视为告警。"""

    _attr_has_entity_name = True
    _attr_name = "额度紧张"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator: OpenCodeQuotaCoordinator, entry) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_quota_low"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": "OpenCode 额度",
            "manufacturer": "OpenCode",
            "model": "Go 订阅额度",
            "entry_type": "service",
        }

    @property
    def _threshold(self) -> float:
        return float(
            self._entry.options.get(
                CONF_LOW_THRESHOLD, DEFAULT_LOW_THRESHOLD
            )
        )

    @property
    def is_on(self) -> bool:
        data = self.coordinator.data
        if data is None or not data.windows:
            return False
        threshold = self._threshold
        return any(
            w.is_rate_limited or w.used_percent >= threshold
            for w in data.windows.values()
        )

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data
        attrs: dict = {"threshold_percent": self._threshold}
        if data is None:
            return attrs
        attrs["triggered_windows"] = [
            name
            for name, w in data.windows.items()
            if w.is_rate_limited or w.used_percent >= self._threshold
        ]
        return attrs
