"""额度传感器：每个窗口 used / remaining / resets_at，加一个汇总状态。"""
from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import OpenCodeQuotaCoordinator
from .const import DOMAIN, WINDOW_LABELS, WINDOWS

DEVICE_NAME = "OpenCode 额度"


def _device_info(entry_id: str) -> dict:
    return {
        "identifiers": {(DOMAIN, entry_id)},
        "name": DEVICE_NAME,
        "manufacturer": "OpenCode",
        "model": "Go 订阅额度",
        "entry_type": "service",
    }


async def async_setup_entry(
    hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: OpenCodeQuotaCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SensorEntity] = []

    for window in WINDOWS:
        entities.append(WindowUsedSensor(coordinator, entry, window))
        entities.append(WindowRemainingSensor(coordinator, entry, window))
        entities.append(WindowResetSensor(coordinator, entry, window))

    entities.append(QuotaStatusSensor(coordinator, entry))
    async_add_entities(entities)


class _BaseWindowSensor(CoordinatorEntity[OpenCodeQuotaCoordinator], SensorEntity):
    """窗口类实体基类。窗口缺失时 unavailable，不虚构 0。"""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: OpenCodeQuotaCoordinator,
        entry,
        window: str,
        key: str,
    ) -> None:
        super().__init__(coordinator)
        self._window = window
        self._attr_unique_id = f"{entry.entry_id}_{window}_{key}"
        self._attr_device_info = _device_info(entry.entry_id)

    @property
    def _usage(self):
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.windows.get(self._window)

    @property
    def available(self) -> bool:
        return super().available and self._usage is not None


class WindowUsedSensor(_BaseWindowSensor):
    """已用百分比（服务端原始语义）。"""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_icon = "mdi:chart-donut"

    def __init__(self, coordinator, entry, window: str) -> None:
        super().__init__(coordinator, entry, window, "used")
        self._attr_name = f"{WINDOW_LABELS[window]} 已用"

    @property
    def native_value(self) -> float | None:
        usage = self._usage
        return round(usage.used_percent, 1) if usage else None

    @property
    def extra_state_attributes(self) -> dict:
        usage = self._usage
        if usage is None:
            return {}
        return {
            "status": usage.status,
            "rate_limited": usage.is_rate_limited,
            "resets_at": usage.resets_at.isoformat() if usage.resets_at else None,
        }


class WindowRemainingSensor(_BaseWindowSensor):
    """剩余百分比（100 - used）。用户最容易搞混，所以单独暴露。"""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_icon = "mdi:battery-heart-variant"

    def __init__(self, coordinator, entry, window: str) -> None:
        super().__init__(coordinator, entry, window, "remaining")
        self._attr_name = f"{WINDOW_LABELS[window]} 剩余"

    @property
    def native_value(self) -> float | None:
        usage = self._usage
        return round(usage.remaining_percent, 1) if usage else None


class WindowResetSensor(_BaseWindowSensor):
    """重置时间（权威 resetsAt）。"""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:timer-refresh-outline"

    def __init__(self, coordinator, entry, window: str) -> None:
        super().__init__(coordinator, entry, window, "resets_at")
        self._attr_name = f"{WINDOW_LABELS[window]} 重置时间"

    @property
    def native_value(self):
        usage = self._usage
        return usage.resets_at if usage else None


class QuotaStatusSensor(CoordinatorEntity[OpenCodeQuotaCoordinator], SensorEntity):
    """汇总状态：ok / rate-limited / degraded。

    不能只看 percent 判断健康 —— 服务端可能提前关闭窗口。
    """

    _attr_has_entity_name = True
    _attr_icon = "mdi:shield-check-outline"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["ok", "rate-limited", "degraded", "unknown"]

    def __init__(self, coordinator: OpenCodeQuotaCoordinator, entry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_quota_status"
        self._attr_name = "额度状态"
        self._attr_device_info = _device_info(entry.entry_id)

    @property
    def native_value(self) -> str:
        data = self.coordinator.data
        if data is None or not data.windows:
            return "unknown"
        if any(w.is_rate_limited for w in data.windows.values()):
            return "rate-limited"
        if not all(w.is_ok for w in data.windows.values()):
            return "degraded"
        return "ok"

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data
        if data is None:
            return {}
        return {
            "windows": {
                name: {
                    "status": w.status,
                    "used_percent": round(w.used_percent, 1),
                    "remaining_percent": round(w.remaining_percent, 1),
                    "resets_at": w.resets_at.isoformat() if w.resets_at else None,
                }
                for name, w in data.windows.items()
            },
            "fetched_at": data.fetched_at.isoformat(),
        }
