"""Sensor platform for the Sunny integration."""

from homeassistant.components.sensor import (
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import SunnyCoordinator, _window_key
from .device import fallback_device_info, resolve_cover_device, track_pending_covers
from .strategies import STRATEGIES


def _create_window_entities(
    coordinator: SunnyCoordinator,
    window_name: str,
    window_id: str,
    device_info: DeviceInfo,
) -> list["SunnyBaseSensor"]:
    """Create the 4 sensor entities for a window."""
    return [
        SunnySunSensor(coordinator, window_name, window_id, device_info),
        SunnyPositionSensor(coordinator, window_name, window_id, device_info),
        SunnyStrategySensor(coordinator, window_name, window_id, device_info),
        SunnyCloudSensor(coordinator, window_name, window_id, device_info),
    ]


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

        if cover_entity_id:
            device_info = await resolve_cover_device(hass, entry, cover_entity_id, name)
            if device_info is None:
                pending_covers.add(cover_entity_id)
                continue
        else:
            device_info = fallback_device_info(entry, name)

        # Same key as the coordinator (_window_key): empty or missing 'id'
        # must fall back to cover_entity then to the index, otherwise the
        # entity never finds the coordinator's data back.
        window_id = _window_key(win, idx)
        entities.extend(_create_window_entities(coordinator, name, window_id, device_info))

    track_pending_covers(hass, entry, pending_covers)

    async_add_entities(entities)


class SunnyBaseSensor(CoordinatorEntity, SensorEntity):
    """Base class shared by all Sunny sensors."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: SunnyCoordinator,
        window_name: str,
        window_id: str,
        device_info: DeviceInfo,
        sensor_type: str,
    ) -> None:
        super().__init__(coordinator)
        self._window_name = window_name
        self._window_id = window_id
        self._attr_unique_id = (
            f"{coordinator.entry.entry_id}_{window_id}_{window_name}_{sensor_type}"
        )
        self._attr_device_info = device_info

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._handle_coordinator_update()


class SunnySunSensor(SunnyBaseSensor):
    """Direct sunlight sensor (% of the window that is lit)."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:sun-wireless"

    def __init__(
        self,
        coordinator: SunnyCoordinator,
        window_name: str,
        window_id: str,
        device_info: DeviceInfo,
    ) -> None:
        super().__init__(coordinator, window_name, window_id, device_info, "sun")
        self._attr_name = f"{window_name} Ensoleillement"

    @callback
    def _handle_coordinator_update(self) -> None:
        data = self.coordinator.data.get(self._window_id)
        if data is None:
            return

        self._attr_native_value = data.get("lit_pct", 0.0)
        self._attr_extra_state_attributes = {
            "solar_altitude": data.get("solar_altitude"),
            "solar_azimuth": data.get("solar_azimuth"),
            "gamma": data.get("gamma"),
            "hp": data.get("hp"),
            "theta": data.get("theta"),
            "behind": data.get("behind"),
            "d_lat": data.get("d_lat"),
            "d_vert": data.get("d_vert"),
            "lit_area_m2": data.get("lit_area_m2"),
            "horizon_dip": data.get("horizon_dip"),
            "latitude": data.get("latitude"),
            "longitude": data.get("longitude"),
        }
        self.async_write_ha_state()


class SunnyPositionSensor(SunnyBaseSensor):
    """Blind desired position sensor (%)."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:blinds"

    def __init__(
        self,
        coordinator: SunnyCoordinator,
        window_name: str,
        window_id: str,
        device_info: DeviceInfo,
    ) -> None:
        super().__init__(coordinator, window_name, window_id, device_info, "position")
        self._attr_name = f"{window_name} Position désirée"

    @callback
    def _handle_coordinator_update(self) -> None:
        data = self.coordinator.data.get(self._window_id)
        if data is None:
            return

        self._attr_native_value = data.get("desired_position", 100)
        self._attr_extra_state_attributes = {
            "cover_entity": data.get("cover_entity"),
            "tilt_threshold": data.get("tilt_threshold"),
            "slat_transmission": data.get("slat_transmission"),
        }
        self.async_write_ha_state()


class SunnyStrategySensor(SunnyBaseSensor):
    """Active strategy sensor."""

    _attr_icon = "mdi:cog-outline"

    def __init__(
        self,
        coordinator: SunnyCoordinator,
        window_name: str,
        window_id: str,
        device_info: DeviceInfo,
    ) -> None:
        super().__init__(coordinator, window_name, window_id, device_info, "strategy")
        self._attr_name = f"{window_name} Stratégie"

    @callback
    def _handle_coordinator_update(self) -> None:
        data = self.coordinator.data.get(self._window_id)
        if data is None:
            return

        strategy_name = data.get("strategy", "")
        strategy = STRATEGIES.get(strategy_name)
        self._attr_native_value = strategy.label if strategy else strategy_name
        self.async_write_ha_state()


class SunnyCloudSensor(SunnyBaseSensor):
    """Cloud coverage sensor (%)."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:weather-cloudy"

    def __init__(
        self,
        coordinator: SunnyCoordinator,
        window_name: str,
        window_id: str,
        device_info: DeviceInfo,
    ) -> None:
        super().__init__(coordinator, window_name, window_id, device_info, "cloud")
        self._attr_name = f"{window_name} Couverture nuageuse"

    @callback
    def _handle_coordinator_update(self) -> None:
        data = self.coordinator.data.get(self._window_id)
        if data is None:
            return

        self._attr_native_value = data.get("cloud_coverage")
        self._attr_extra_state_attributes = {
            "weather_condition": data.get("weather_condition"),
            "temperature": data.get("temperature"),
        }
        self.async_write_ha_state()
