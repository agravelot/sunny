"""Data coordinator for the Sunny integration."""

import logging
from datetime import UTC, datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_CLOUD_FACTOR,
    CONF_LUX_HIGH,
    CONF_LUX_LOW,
    CONF_LUX_STEP,
    CONF_MAX_POSITION,
    CONF_MIN_POSITION,
    CONF_STAGGER_DELAY,
    CONF_WEATHER_ENTITY,
    DEFAULT_CLOUD_FACTOR,
    DEFAULT_LIT_THRESHOLD,
    DEFAULT_LUX_HIGH,
    DEFAULT_LUX_LOW,
    DEFAULT_LUX_STEP,
    DEFAULT_MAX_ILLUMINATION,
    DEFAULT_MAX_POSITION,
    DEFAULT_MIN_POSITION,
    DEFAULT_RELIEF_ANGLE,
    DEFAULT_STAGGER_DELAY,
    DEFAULT_STRATEGY_HIGH,
    DEFAULT_STRATEGY_LOW,
    DEFAULT_TARGET_ILLUMINATION,
    DEFAULT_TEMP_THRESHOLD,
    DOMAIN,
    LUX_GRACE_SECONDS,
)
from .solar_math import compute_window
from .strategies import apply_cloud_factor, compute_glare_flags, get_strategy

_LOGGER = logging.getLogger(__name__)


def _window_key(win: dict, idx: int = 0) -> str:
    """Stable key of a window: id → cover_entity → index.

    The window name is NOT a reliable key: two windows may
    carry the same name (config prior to validation) and their
    entries would overwrite each other.

    The positional fallback `fenetre_{idx}` is legacy: it only covers
    windows without `id` or `cover_entity`, removed by the migration in
    `__init__.py` at startup. Kept for safety, not removed.
    """
    return win.get("id") or win.get("cover_entity") or f"fenetre_{idx}"


def _merge_sensor_groups(resolved: dict[str, set[str]]) -> list[list[str]]:
    """Merge windows sharing at least one resolved lux sensor.

    Each group is a list of window names. Two windows whose sensor
    sets intersect — directly or through a chain —
    end up in the same group.
    """
    groups = [[name] for name in resolved]
    changed = True
    while changed:
        changed = False
        for i in range(len(groups)):
            merged = False
            for j in range(i + 1, len(groups)):
                if any(resolved[a] & resolved[b] for a in groups[i] for b in groups[j]):
                    groups[i].extend(groups[j])
                    del groups[j]
                    merged = True
                    changed = True
                    break
            if merged:
                break
    return groups


class SunnyCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator that recomputes sunlight on demand.

    No polling: the recomputation happens at setup then on each call of the
    `sunny.refresh` service.
    """

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=None,
        )
        self.entry = entry

    @property
    def stagger_delay(self) -> int:
        return self.entry.options.get(CONF_STAGGER_DELAY, DEFAULT_STAGGER_DELAY)

    def _resolve_lux_sensors(self, win: dict) -> list[str]:
        """Resolve the list of lux sensors for a window.

        Priority: lux_sensors (explicit) > lux_area_id (HA zone discovery).
        """
        explicit = win.get("lux_sensors", [])
        if isinstance(explicit, str):
            explicit = [explicit]
        if explicit:
            return [e for e in explicit if isinstance(e, str) and e]

        area_id = win.get("lux_area_id")
        if not area_id:
            return []

        ent_reg = er.async_get(self.hass)
        dev_reg = dr.async_get(self.hass)
        sensors = []
        for entity in ent_reg.entities.values():
            if entity.domain != "sensor":
                continue
            if entity.disabled:
                continue
            if (entity.device_class or entity.original_device_class) != "illuminance":
                continue
            entity_area = entity.area_id
            if not entity_area and entity.device_id:
                device = dev_reg.async_get(entity.device_id)
                if device:
                    entity_area = device.area_id
            if entity_area == area_id:
                sensors.append(entity.entity_id)
        return sensors

    def _previous_desired(self, win_key: str) -> int | None:
        """Desired position computed on the previous refresh.

        Serves as a stable reference when the blind's current position is
        not reliable (movement in progress, lux sensors polluted by the blind).
        """
        data = getattr(self, "data", None)
        if not data:
            return None
        window_data = data.get(win_key)
        if not window_data:
            return None
        return window_data.get("desired_position")

    def _resolve_lux_context(self, win: dict, win_key: str) -> dict:
        """Resolve a window's lux context.

        Return a dict with:
        - "lux": aggregated lux value, or None if sensor unavailable/stale
          or blind in motion
        - "fallback": fallback position (previous snapshot if available,
          otherwise the blind's current position)
        - "current_position": blind's current position (100 if unknown)
        - "sensors": set of resolved lux sensors
        """
        name = win.get("name", "Fenêtre")
        cover_entity = win.get("cover_entity", "")
        cover_state = self.hass.states.get(cover_entity)
        current_position = 100
        cover_last_changed = None
        if cover_state is not None:
            pos = cover_state.attributes.get("current_position")
            if pos is not None:
                try:
                    current_position = int(float(pos))
                except (ValueError, TypeError):
                    pass
            cover_last_changed = cover_state.last_changed

        previous_desired = self._previous_desired(win_key)
        fallback = previous_desired if previous_desired is not None else current_position

        # Blind in motion: the instantaneous position will not match
        # the stop position and the lux sensor does not reflect the final
        # position → keep the previous snapshot so the switch
        # does not take the settle for a manual intervention.
        if cover_state is not None and str(cover_state.state) in ("opening", "closing", "moving"):
            return {
                "lux": None,
                "fallback": fallback,
                "current_position": current_position,
                "sensors": set(),
            }

        sensor_ids = self._resolve_lux_sensors(win)
        if not sensor_ids:
            _LOGGER.warning(
                "Aucun capteur lux trouvé pour la fenêtre '%s' (lux_sensors=%s, lux_area_id=%s)",
                name,
                win.get("lux_sensors", []),
                win.get("lux_area_id"),
            )
            return {
                "lux": None,
                "fallback": fallback,
                "current_position": current_position,
                "sensors": set(),
            }

        fresh_values = []
        stale_count = 0
        for sid in sensor_ids:
            sensor_state = self.hass.states.get(sid)
            if sensor_state is None:
                _LOGGER.debug("Capteur lux '%s' introuvable", sid)
                continue
            if cover_last_changed is not None:
                now = datetime.now(UTC)
                grace = int((now - cover_last_changed).total_seconds())
                if grace < LUX_GRACE_SECONDS:
                    stale_count += 1
                    _LOGGER.debug(
                        "Capteur lux '%s' stale (couverture en pause %ds/%ds après mouvement du volet)",
                        sid,
                        grace,
                        LUX_GRACE_SECONDS,
                    )
                    continue
            try:
                val = float(sensor_state.state)
                fresh_values.append(val)
                _LOGGER.debug(
                    "Capteur lux '%s' frais : %s lx (last_updated=%s)",
                    sid,
                    val,
                    sensor_state.last_updated,
                )
            except (ValueError, TypeError):
                _LOGGER.debug("Capteur lux '%s' valeur non numérique: %s", sid, sensor_state.state)

        if not fresh_values:
            _LOGGER.info(
                "Aucun capteur frais pour la fenêtre '%s' (%d stale sur %d), position inchangée à %d",
                name,
                stale_count,
                len(sensor_ids),
                fallback,
            )
            return {
                "lux": None,
                "fallback": fallback,
                "current_position": current_position,
                "sensors": set(sensor_ids),
            }

        lux_value = sum(fresh_values) / len(fresh_values)
        _LOGGER.debug(
            "Lux agrégé pour '%s': %.0f lx (moyenne de %d capteurs)",
            name,
            lux_value,
            len(fresh_values),
        )
        return {
            "lux": lux_value,
            "fallback": fallback,
            "current_position": current_position,
            "sensors": set(sensor_ids),
        }

    def _compute_lux_target_position(self, win: dict, strategy, win_key: str) -> int:
        """Compute the position for a window in lux_target strategy.

        Return the position unchanged if no fresh sensor.
        """
        ctx = self._resolve_lux_context(win, win_key)
        lux = ctx["lux"]
        if lux is None:
            return ctx["fallback"]

        data = {
            "lux_value": lux,
            "current_position": ctx["current_position"],
            "lux_high": win.get(CONF_LUX_HIGH, DEFAULT_LUX_HIGH),
            "lux_low": win.get(CONF_LUX_LOW, DEFAULT_LUX_LOW),
            "lux_step": win.get(CONF_LUX_STEP, DEFAULT_LUX_STEP),
        }
        new_position = strategy.compute_position(data)
        if new_position != ctx["current_position"]:
            _LOGGER.info(
                "Lux target '%s': lux=%.0f lx, position %d → %d",
                win.get("name", "Inconnue"),
                lux,
                ctx["current_position"],
                new_position,
            )
        return new_position

    def _apply_lux_glare(self, lux_ctx: dict, results: dict, windows: list) -> None:
        """Compute desired_position of windows in lux_target_glare strategy.

        Group windows sharing at least one resolved lux sensor, then
        apply the anti-glare priority: opening windows without direct
        sunlight first, closing sunlit windows first. Windows with similar
        exposure move together.

        lux_ctx and results are indexed by the stable window key
        (_window_key), not by its name.
        """
        strategy = get_strategy("lux_target_glare")
        wins_by_key = {_window_key(w, i): w for i, w in enumerate(windows)}
        resolved = {key: ctx["sensors"] for key, ctx in lux_ctx.items()}
        groups = _merge_sensor_groups(resolved)

        tiers = {key: (0 if results[key].get("lit_pct", 0) == 0 else 1) for key in lux_ctx}
        open_margins: dict[str, bool] = {}
        close_margins: dict[str, bool] = {}
        bounds: dict[str, tuple[int, int]] = {}
        for key in lux_ctx:
            win = wins_by_key.get(key, {})
            min_pos = int(win.get(CONF_MIN_POSITION, DEFAULT_MIN_POSITION))
            max_pos = int(win.get(CONF_MAX_POSITION, DEFAULT_MAX_POSITION))
            bounds[key] = (min_pos, max_pos)
            prev = self._previous_desired(key)
            # First cycle without history: margin considered available
            open_margins[key] = True if prev is None else prev < max_pos
            close_margins[key] = True if prev is None else prev > min_pos

        flags = compute_glare_flags(groups, tiers, open_margins, close_margins)

        for key, ctx in lux_ctx.items():
            win = wins_by_key.get(key, {})
            min_pos, max_pos = bounds[key]
            lux = ctx["lux"]
            if lux is None:
                new_position = ctx["fallback"]
            else:
                data = {
                    "lux_value": lux,
                    "current_position": ctx["current_position"],
                    "lux_high": win.get(CONF_LUX_HIGH, DEFAULT_LUX_HIGH),
                    "lux_low": win.get(CONF_LUX_LOW, DEFAULT_LUX_LOW),
                    "lux_step": win.get(CONF_LUX_STEP, DEFAULT_LUX_STEP),
                    "can_open": flags[key]["can_open"],
                    "can_close": flags[key]["can_close"],
                }
                new_position = strategy.compute_position(data)
                _LOGGER.debug(
                    "Lux glare '%s': lux=%.0f lx, tier=%d, can_open=%s, can_close=%s",
                    win.get("name", key),
                    lux,
                    tiers[key],
                    flags[key]["can_open"],
                    flags[key]["can_close"],
                )
            results[key]["desired_position"] = max(min_pos, min(max_pos, new_position))
            if results[key]["desired_position"] != ctx["current_position"]:
                _LOGGER.info(
                    "Lux glare '%s': lux=%s, position %d → %d",
                    win.get("name", key),
                    f"{lux:.0f} lx" if lux is not None else "n/a",
                    ctx["current_position"],
                    results[key]["desired_position"],
                )

    async def _async_update_data(self) -> dict:
        sun = self.hass.states.get("sun.sun")
        if sun is None:
            raise UpdateFailed("Entité sun.sun introuvable")

        h = sun.attributes.get("elevation")
        As = sun.attributes.get("azimuth")
        if h is None or As is None:
            raise UpdateFailed("sun.sun sans elevation ou azimuth")

        weather_data = {"cloud_coverage": None, "weather_condition": None, "temperature": None}
        weather_entity = self.entry.data.get(CONF_WEATHER_ENTITY)
        if weather_entity:
            weather = self.hass.states.get(weather_entity)
            if weather is None:
                _LOGGER.warning("Entité météo '%s' introuvable", weather_entity)
            else:
                weather_data["cloud_coverage"] = weather.attributes.get("cloud_coverage")
                weather_data["weather_condition"] = weather.state
                weather_data["temperature"] = weather.attributes.get("temperature")

        cloud_factor = self.entry.data.get(CONF_CLOUD_FACTOR, DEFAULT_CLOUD_FACTOR)

        results = {}
        lux_ctx: dict[str, dict] = {}
        windows = self.entry.options.get("windows", [])
        for idx, win in enumerate(windows):
            name = win.get("name", "Fenêtre")
            win_id = _window_key(win, idx)
            # House position by default; the zone attributes
            # (if defined) replace it. The per-window latitude/longitude
            # fields do not exist in any schema: dead read removed.
            lat = self.hass.config.latitude
            lon = self.hass.config.longitude
            zone_entity = win.get("zone_entity")
            if zone_entity:
                zone = self.hass.states.get(zone_entity)
                if zone is None:
                    _LOGGER.warning(
                        "Entité zone '%s' introuvable pour la fenêtre '%s'", zone_entity, name
                    )
                else:
                    lat = zone.attributes.get("latitude", lat)
                    lon = zone.attributes.get("longitude", lon)
            orientation = win.get("orientation", 180)
            width = win.get("width", 1.2)
            height = win.get("height", 1.4)
            wall = win.get("wall_thickness", 0.25)
            obstacles = win.get("obstacles", [])
            alt = win.get("altitude", 10)
            ground_alt = win.get("ground_altitude", 208)
            relief_angle = win.get("relief_angle", DEFAULT_RELIEF_ANGLE)

            try:
                data = compute_window(
                    h=h,
                    As=As,
                    An=orientation,
                    W=width,
                    Hw=height,
                    e=wall,
                    obstacles=obstacles,
                    altitude=alt,
                    ground_altitude=ground_alt,
                    relief_angle=relief_angle,
                )
            except Exception:
                _LOGGER.exception(
                    "Erreur lors du calcul solaire pour la fenêtre '%s'",
                    name,
                )
                continue
            data["cover_entity"] = win.get("cover_entity")
            data["name"] = name
            data["zone_entity"] = win.get("zone_entity")
            data["tilt_threshold"] = win.get("tilt_threshold", 5.0)
            data["slat_transmission"] = win.get("slat_transmission", 5.0)
            data["strategy_high"] = win.get("strategy_high", DEFAULT_STRATEGY_HIGH)
            data["strategy_low"] = win.get("strategy_low", DEFAULT_STRATEGY_LOW)
            data["temp_threshold"] = win.get("temp_threshold", DEFAULT_TEMP_THRESHOLD)
            data["lit_threshold"] = win.get("lit_threshold", DEFAULT_LIT_THRESHOLD)
            data["target_illumination"] = win.get(
                "target_illumination", DEFAULT_TARGET_ILLUMINATION
            )
            data["max_illumination"] = win.get("max_illumination", DEFAULT_MAX_ILLUMINATION)
            # Geometric sunlight corrected for clouds, once for
            # all strategies (cf. strategies.apply_cloud_factor).
            data["lit_pct"] = apply_cloud_factor(
                data.get("lit_pct", 0.0),
                cloud_factor,
                weather_data["cloud_coverage"],
                weather_data["weather_condition"],
            )
            strategy_name = win.get("strategy", "block_all")
            strategy = get_strategy(strategy_name)
            data["strategy"] = strategy_name
            if strategy_name == "lux_target_glare":
                # Pass 2: arbitration per group of shared sensors
                lux_ctx[win_id] = self._resolve_lux_context(win, win_id)
            elif strategy_name == "lux_target":
                data["desired_position"] = self._compute_lux_target_position(win, strategy, win_id)
            else:
                data["desired_position"] = strategy.compute_position(data)
            if strategy_name != "lux_target_glare":
                min_pos = int(win.get(CONF_MIN_POSITION, DEFAULT_MIN_POSITION))
                max_pos = int(win.get(CONF_MAX_POSITION, DEFAULT_MAX_POSITION))
                data["desired_position"] = max(min_pos, min(max_pos, data["desired_position"]))
            data["cloud_coverage"] = weather_data["cloud_coverage"]
            data["weather_condition"] = weather_data["weather_condition"]
            data["temperature"] = weather_data["temperature"]
            data["latitude"] = lat
            data["longitude"] = lon
            data["window_idx"] = idx
            results[win_id] = data

        if lux_ctx:
            self._apply_lux_glare(lux_ctx, results, windows)

        return results
