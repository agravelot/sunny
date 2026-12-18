"""Select platform for the Sunny integration."""

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import SunnyCoordinator, _window_key
from .device import fallback_device_info, resolve_cover_device, track_pending_covers
from .strategies import STRATEGY_OPTIONS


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

        entities.append(SunnyStrategySelect(coordinator, name, idx, window_id, device_info))

    track_pending_covers(hass, entry, pending_covers)

    async_add_entities(entities)


class SunnyStrategySelect(CoordinatorEntity, SelectEntity):
    """Select to change a blind's strategy."""

    _attr_icon = "mdi:cog-outline"
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: SunnyCoordinator,
        window_name: str,
        window_idx: int,
        window_id: str,
        device_info: DeviceInfo,
    ) -> None:
        super().__init__(coordinator)
        self._window_name = window_name
        self._window_idx = window_idx
        self._window_id = window_id
        # cover_entity captured at construction (index still valid) to find
        # the window back if the positional index becomes stale.
        self._cover_entity = ""
        _windows = coordinator.entry.options.get("windows", [])
        if 0 <= window_idx < len(_windows):
            self._cover_entity = _windows[window_idx].get("cover_entity", "")
        self._attr_unique_id = (
            f"{coordinator.entry.entry_id}_{window_id}_{window_name}_strategy_select"
        )
        self._attr_device_info = device_info
        self._attr_name = f"{window_name} Choix stratégie"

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
    def options(self) -> list[str]:
        return list(STRATEGY_OPTIONS.keys())

    @property
    def current_option(self) -> str | None:
        data = self.coordinator.data.get(self._window_id)
        if data is None:
            return None
        return data.get("strategy")

    async def async_select_option(self, option: str) -> None:
        new_options = dict(self.coordinator.entry.options)
        windows = list(new_options.get("windows", []))
        idx = self._resolve_window_index(windows)
        if idx is not None:
            windows[idx] = dict(windows[idx])
            windows[idx]["strategy"] = option
        new_options["windows"] = windows
        self.hass.config_entries.async_update_entry(self.coordinator.entry, options=new_options)
        await self.coordinator.async_request_refresh()
