"""Coordinateur de données pour l'intégration Sunny."""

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
)
from .solar_math import compute_window
from .strategies import apply_cloud_factor, compute_glare_flags, get_strategy

_LOGGER = logging.getLogger(__name__)


def _window_key(win: dict, idx: int = 0) -> str:
    """Clé stable d'une fenêtre : id → cover_entity → index.

    Le nom de fenêtre n'est PAS une clé fiable : deux fenêtres peuvent
    porter le même nom (config antérieure à la validation) et leurs
    entrées s'écraseraient mutuellement.

    Le repli positionnel `fenetre_{idx}` est legacy : il ne couvre que les
    fenêtres sans `id` ni `cover_entity`, éliminées par la migration de
    `__init__.py` au démarrage. Conservé par prudence, pas supprimé.
    """
    return win.get("id") or win.get("cover_entity") or f"fenetre_{idx}"


def _merge_sensor_groups(resolved: dict[str, set[str]]) -> list[list[str]]:
    """Fusionne les fenêtres partageant au moins un capteur lux résolu.

    Chaque groupe est une liste de noms de fenêtres. Deux fenêtres dont les
    ensembles de capteurs s'intersectent — directement ou via une chaîne —
    finissent dans le même groupe.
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
    """Coordinateur qui recalcule l'ensoleillement à la demande.

    Aucun polling : le recalcul a lieu au setup puis à chaque appel du
    service `sunny.refresh`.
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
        """Résout la liste des capteurs lux pour une fenêtre.

        Priorité : lux_sensors (explicite) > lux_area_id (découverte zone HA).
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
        """Position désirée calculée au rafraîchissement précédent.

        Sert de référence stable quand la position courante du volet n'est
        pas fiable (mouvement en cours, capteurs lux pollués par le store).
        """
        data = getattr(self, "data", None)
        if not data:
            return None
        window_data = data.get(win_key)
        if not window_data:
            return None
        return window_data.get("desired_position")

    def _resolve_lux_context(self, win: dict, win_key: str) -> dict:
        """Résout le contexte lux d'une fenêtre.

        Retourne un dict avec :
        - "lux" : valeur lux agrégée, ou None si capteur indisponible/stale
          ou volet en mouvement
        - "fallback" : position de repli (snapshot précédent si disponible,
          sinon position courante du volet)
        - "current_position" : position courante du volet (100 si inconnue)
        - "sensors" : ensemble des capteurs lux résolus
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

        # Volet en mouvement : la position instantanée ne correspondra pas à
        # la position d'arrêt et le capteur lux ne reflète pas la position
        # finale → conserver le snapshot précédent pour éviter que le switch
        # ne prenne le settle pour une intervention manuelle.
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
                if grace < 60:
                    stale_count += 1
                    _LOGGER.debug(
                        "Capteur lux '%s' stale (couverture en pause %ds/60s après mouvement du volet)",
                        sid,
                        grace,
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
        """Calcule la position pour une fenêtre en stratégie lux_target.

        Retourne la position inchangée si aucun capteur frais.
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
        """Calcule desired_position des fenêtres en stratégie lux_target_glare.

        Regroupe les fenêtres partageant au moins un capteur lux résolu, puis
        applique la priorité anti-éblouissement : ouverture des fenêtres sans
        soleil direct en premier, fermeture des fenêtres ensoleillées en
        premier. Les fenêtres d'exposition similaire bougent ensemble.

        lux_ctx et results sont indexés par la clé stable de fenêtre
        (_window_key), pas par son nom.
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
            # Premier cycle sans historique : marge considérée disponible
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
        weather_entity = self.entry.options.get("weather_entity") or self.entry.data.get(
            "weather_entity"
        )
        if weather_entity:
            weather = self.hass.states.get(weather_entity)
            if weather is None:
                _LOGGER.warning("Entité météo '%s' introuvable", weather_entity)
            else:
                weather_data["cloud_coverage"] = weather.attributes.get("cloud_coverage")
                weather_data["weather_condition"] = weather.state
                weather_data["temperature"] = weather.attributes.get("temperature")

        cloud_factor = self.entry.options.get(
            CONF_CLOUD_FACTOR,
            self.entry.data.get(CONF_CLOUD_FACTOR, DEFAULT_CLOUD_FACTOR),
        )

        results = {}
        lux_ctx: dict[str, dict] = {}
        windows = self.entry.options.get("windows", [])
        for idx, win in enumerate(windows):
            name = win.get("name", "Fenêtre")
            win_id = _window_key(win, idx)
            # Position de la maison par défaut ; les attributs de la zone
            # (si définie) la remplacent. Les champs latitude/longitude par
            # fenêtre n'existent dans aucun schéma : lecture morte supprimée.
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
            # Ensoleillement géométrique corrigé des nuages, une fois pour
            # toutes les stratégies (cf. strategies.apply_cloud_factor).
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
                # Passe 2 : arbitrage par groupe de capteurs partagés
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
