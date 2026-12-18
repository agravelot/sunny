"""Number platform for the min/max position bounds."""

from homeassistant.components.number import (
    NumberEntity,
    NumberMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_MAX_ILLUMINATION,
    CONF_MAX_POSITION,
    CONF_MIN_POSITION,
    DEFAULT_MAX_ILLUMINATION,
    DEFAULT_MAX_POSITION,
    DEFAULT_MIN_POSITION,
)
from .coordinator import SunnyCoordinator, _window_key
from .device import fallback_device_info, resolve_cover_device, track_pending_covers


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: SunnyCoordinator = entry.runtime_data
    windows = entry.options.get("windows", [])

    entities = []
    pending_covers: set[str] = set()

    for idx, win in enumerate(windows):
        name = win["name"]
        cover_entity_id = win.get("cover_entity", "")
        window_id = _window_key(win, idx)

        if cover_entity_id:
            device_info = await resolve_cover_device(hass, entry, cover_entity_id, name)
            if device_info is None:
                pending_covers.add(cover_entity_id)
                continue
        else:
            device_info = fallback_device_info(entry, name)

        entities.append(SunnyMinPositionNumber(coordinator, name, idx, window_id, device_info))
        entities.append(SunnyMaxPositionNumber(coordinator, name, idx, window_id, device_info))
        entities.append(SunnyMaxIlluminationNumber(coordinator, name, idx, window_id, device_info))

    track_pending_covers(hass, entry, pending_covers)

    async_add_entities(entities)


class SunnyBasePositionNumber(CoordinatorEntity, NumberEntity):
    """Base class for the bound number entities."""

    _attr_has_entity_name = True
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX

    def __init__(
        self,
        coordinator: SunnyCoordinator,
        window_name: str,
        window_idx: int,
        window_id: str,
        device_info: DeviceInfo,
        number_type: str,
    ) -> None:
        super().__init__(coordinator)
        self._window_name = window_name
        self._window_idx = window_idx
        self._window_id = window_id
        # cover_entity captured at construction: the index is valid at that
        # instant. It is then used to find the window back even if the
        # positional index becomes stale (window added/removed between two
        # writes, cf. coordinator._window_key).
        self._cover_entity = ""
        _windows = coordinator.entry.options.get("windows", [])
        if 0 <= window_idx < len(_windows):
            self._cover_entity = _windows[window_idx].get("cover_entity", "")
        self._attr_unique_id = (
            f"{coordinator.entry.entry_id}_{window_id}_{window_name}_{number_type}"
        )
        self._attr_device_info = device_info

    def _resolve_window_index(self, windows: list[dict]) -> int | None:
        """Current window index: cover_entity → id → positional index."""
        if self._cover_entity:
            for i, w in enumerate(windows):
                if w.get("cover_entity") == self._cover_entity:
                    return i
        if self._window_id:
            for i, w in enumerate(windows):
                if w.get("id") == self._window_id:
                    return i
        return self._window_idx if 0 <= self._window_idx < len(windows) else None

    @property
    def native_value(self) -> float | None:
        windows = self.coordinator.entry.options.get("windows", [])
        idx = self._resolve_window_index(windows)
        if idx is not None:
            win = windows[idx]
            key = self._get_config_key()
            return float(win.get(key, self._get_default()))
        return float(self._get_default())

    def _get_config_key(self) -> str:
        raise NotImplementedError

    def _get_default(self) -> int:
        raise NotImplementedError

    async def async_set_native_value(self, value: float) -> None:
        # round() and not int(): int() truncated (25.6 → 25).
        int_value = round(value)
        new_options = dict(self.coordinator.entry.options)
        windows = list(new_options.get("windows", []))
        idx = self._resolve_window_index(windows)
        if idx is not None:
            windows[idx] = dict(windows[idx])
            windows[idx][self._get_config_key()] = int_value
        new_options["windows"] = windows
        self.hass.config_entries.async_update_entry(self.coordinator.entry, options=new_options)
        await self.coordinator.async_request_refresh()


class SunnyMinPositionNumber(SunnyBasePositionNumber):
    """Number entity for the desired minimum position."""

    _attr_icon = "mdi:arrow-collapse-down"

    def __init__(
        self,
        coordinator: SunnyCoordinator,
        window_name: str,
        window_idx: int,
        window_id: str,
        device_info: DeviceInfo,
    ) -> None:
        super().__init__(
            coordinator, window_name, window_idx, window_id, device_info, "min_position"
        )
        self._attr_name = f"{window_name} Position min"

    def _get_config_key(self) -> str:
        return CONF_MIN_POSITION

    def _get_default(self) -> int:
        return DEFAULT_MIN_POSITION


class SunnyMaxPositionNumber(SunnyBasePositionNumber):
    """Number entity for the desired maximum position."""

    _attr_icon = "mdi:arrow-collapse-up"

    def __init__(
        self,
        coordinator: SunnyCoordinator,
        window_name: str,
        window_idx: int,
        window_id: str,
        device_info: DeviceInfo,
    ) -> None:
        super().__init__(
            coordinator, window_name, window_idx, window_id, device_info, "max_position"
        )
        self._attr_name = f"{window_name} Position max"

    def _get_config_key(self) -> str:
        return CONF_MAX_POSITION

    def _get_default(self) -> int:
        return DEFAULT_MAX_POSITION


class SunnyMaxIlluminationNumber(SunnyBasePositionNumber):
    """Number entity for the sunlight ceiling (max_illumination strategy)."""

    _attr_icon = "mdi:brightness-percent"

    def __init__(
        self,
        coordinator: SunnyCoordinator,
        window_name: str,
        window_idx: int,
        window_id: str,
        device_info: DeviceInfo,
    ) -> None:
        super().__init__(
            coordinator, window_name, window_idx, window_id, device_info, "max_illumination"
        )
        self._attr_name = f"{window_name} Ensoleillement max"

    def _get_config_key(self) -> str:
        return CONF_MAX_ILLUMINATION

    def _get_default(self) -> int:
        return DEFAULT_MAX_ILLUMINATION
