"""Sunny integration — sunlight sensors to drive blinds."""

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import CONF_CLOUD_FACTOR, CONF_WEATHER_ENTITY
from .coordinator import SunnyCoordinator

_LOGGER = logging.getLogger(__name__)
PLATFORMS = ["sensor", "select", "switch", "number", "button"]


async def async_remove_config_entry_device(
    hass: HomeAssistant, config_entry: ConfigEntry, device_entry: dr.DeviceEntry
) -> bool:
    """Allow deleting Sunny devices that have no entities (orphans)."""
    ent_reg = er.async_get(hass)
    return not er.async_entries_for_device(ent_reg, device_entry.id, include_disabled_entities=True)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    from . import services

    services.async_register_services(hass)
    return True


def _migrate_window_ids(options: dict) -> dict | None:
    """Add a stable 'id' field to windows that do not have one yet.

    Return the new options if a migration took place, None otherwise.
    """
    windows = list(options.get("windows", []))
    migrated = False

    for idx, win in enumerate(windows):
        if "id" in win:
            continue
        win = dict(win)
        # Legacy fallback (window without cover_entity or name): positional id.
        # Kept for safety for very old configs, not removed.
        win["id"] = win.get("cover_entity") or win.get("name", f"fenetre_{idx}")
        windows[idx] = win
        migrated = True

    if not migrated:
        return None

    new_options = dict(options)
    new_options["windows"] = windows
    return new_options


def _migrate_screen_to_obstacles(options: dict) -> dict | None:
    """Convert screen_distance > 0 into a frontal obstacle.

    Return the new options if a migration took place, None otherwise.
    """
    windows = list(options.get("windows", []))
    migrated = False

    for idx, win in enumerate(windows):
        if "obstacles" in win:
            continue
        win = dict(win)
        sd = win.pop("screen_distance", None)
        sh = win.pop("screen_height", None)
        obstacles = list(win.get("obstacles", []))
        if sd is not None and sd > 0:
            obstacles.append(
                {
                    "x1": -10000,
                    "y1": sd,
                    "z1": 0,
                    "x2": 10000,
                    "y2": sd + 0.01,
                    "z2": sh or 1.0,
                }
            )
            migrated = True
        win["obstacles"] = obstacles
        windows[idx] = win

    if not migrated:
        return None

    new_options = dict(options)
    new_options["windows"] = windows
    return new_options


_OBSTACLE_KEY_MAP = {"ox1": "x1", "oy1": "y1", "oz1": "z1", "ox2": "x2", "oy2": "y2", "oz2": "z2"}


def _migrate_obstacle_keys(options: dict) -> dict | None:
    """Convert obstacle keys ox1… → x1… (engine's canonical format).

    Return the new options if a migration took place, None otherwise.
    """
    windows = list(options.get("windows", []))
    migrated = False

    for idx, win in enumerate(windows):
        obstacles = win.get("obstacles")
        if not obstacles:
            continue
        win = dict(win)
        new_obstacles = []
        for obs in obstacles:
            if "ox1" in obs and "x1" not in obs:
                new_obstacles.append({_OBSTACLE_KEY_MAP.get(k, k): v for k, v in obs.items()})
                migrated = True
            else:
                new_obstacles.append(obs)
        win["obstacles"] = new_obstacles
        windows[idx] = win

    if not migrated:
        return None

    new_options = dict(options)
    new_options["windows"] = windows
    return new_options


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    # Migrations chain on the same options dictionary so the disk is written
    # (and listeners notified) only once.
    options = dict(entry.options)
    migrations = (
        (_migrate_window_ids, "Migration des IDs de fenêtres"),
        (_migrate_screen_to_obstacles, "Migration screen_distance → obstacles"),
        (_migrate_obstacle_keys, "Migration des clés d'obstacles"),
    )
    for migrate, message in migrations:
        new_options = migrate(options)
        if new_options is not None:
            _LOGGER.info("%s effectuée", message)
            options = new_options

    # weather_entity/cloud_factor are entry data: older entries carried them
    # in the options. They are moved to data.
    data = dict(entry.data)
    weather_migrated = False
    for key in (CONF_WEATHER_ENTITY, CONF_CLOUD_FACTOR):
        if key in options and key not in data:
            data[key] = options.pop(key)
            weather_migrated = True
    if weather_migrated:
        _LOGGER.info("Migration weather_entity/cloud_factor vers data effectuée")

    if options != entry.options or data != entry.data:
        hass.config_entries.async_update_entry(entry, data=data, options=options)

    coordinator = SunnyCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()

    # Modern storage: runtime_data is cleaned up by HA on unload.
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
