"""测试环境准备。

有真实 homeassistant（装了 pytest-homeassistant-custom-component）时什么都不做；
没有时才注入最小 stub，让 test_api.py 的纯解析测试能独立跑。
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "custom_components"))


def _has_real_ha() -> bool:
    try:
        import homeassistant.const  # noqa: F401
        from homeassistant.const import __version__  # noqa: F401
    except Exception:
        return False
    return True


def _install_stub() -> None:
    def _stub(name: str) -> types.ModuleType:
        mod = types.ModuleType(name)
        mod.__path__ = []
        sys.modules[name] = mod
        return mod

    ha = _stub("homeassistant")
    for sub in (
        "config_entries", "core", "const", "data_entry_flow",
        "helpers", "helpers.update_coordinator", "helpers.aiohttp_client",
        "helpers.selector", "helpers.entity_platform", "components",
        "components.sensor", "components.binary_sensor", "exceptions",
    ):
        _stub(f"homeassistant.{sub}")

    sys.modules["homeassistant.core"].HomeAssistant = type("HomeAssistant", (), {})
    sys.modules["homeassistant.core"].callback = lambda f: f
    sys.modules["homeassistant.const"].PERCENTAGE = "%"
    sys.modules["homeassistant.exceptions"].ConfigEntryAuthFailed = type(
        "ConfigEntryAuthFailed", (Exception,), {}
    )

    ce = sys.modules["homeassistant.config_entries"]
    ce.ConfigEntry = object
    ce.ConfigFlow = object
    ce.OptionsFlow = object

    uc = sys.modules["homeassistant.helpers.update_coordinator"]

    class _Coord:
        def __init__(self, *a, **k):
            pass

        def __class_getitem__(cls, item):
            return cls

    class _Entity:
        def __class_getitem__(cls, item):
            return cls

    class _Err(Exception):
        pass

    uc.DataUpdateCoordinator = _Coord
    uc.CoordinatorEntity = _Entity
    uc.UpdateFailed = _Err
    uc.ConfigEntryAuthFailed = _Err

    sys.modules["homeassistant.helpers.aiohttp_client"].async_get_clientsession = (
        lambda hass: None
    )
    sys.modules["homeassistant.data_entry_flow"].FlowResult = dict
    sys.modules["homeassistant.helpers.entity_platform"].AddEntitiesCallback = object

    for modname, names in (
        ("components.sensor", ("SensorDeviceClass", "SensorEntity", "SensorStateClass")),
        ("components.binary_sensor", ("BinarySensorDeviceClass", "BinarySensorEntity")),
    ):
        mod = sys.modules[f"homeassistant.{modname}"]
        for n in names:
            setattr(mod, n, type(n, (), {"__class_getitem__": classmethod(lambda c, i: c)}))

    sel = sys.modules["homeassistant.helpers.selector"]
    for n in ("NumberSelector", "NumberSelectorConfig", "NumberSelectorMode",
              "TextSelector", "TextSelectorConfig", "TextSelectorType"):
        setattr(sel, n, type(n, (), {}))


if not _has_real_ha():
    _install_stub()
