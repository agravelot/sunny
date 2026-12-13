"""Services pour l'intégration Sunny."""

import asyncio
import logging

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er

from .const import CONF_CLOUD_FACTOR, DEFAULT_CLOUD_FACTOR, DOMAIN
from .coordinator import SunnyCoordinator

_LOGGER = logging.getLogger(__name__)

SERVICE_SET_AUTO_CONTROL = "set_auto_control"
SERVICE_SET_CLOUD_FACTOR = "set_cloud_factor"
SERVICE_REFRESH = "refresh"

REFRESH_SCHEMA = vol.Schema({})

SCHEMA = vol.Schema(
    {
        vol.Required("enabled"): cv.boolean,
        vol.Optional("entity_id"): cv.entity_ids,
        # ensure_list est un validateur de valeur : sans vol.All, il est
        # appliqué au schéma cv.string lui-même et ne fait rien.
        vol.Optional("area_id"): vol.All(cv.ensure_list, [cv.string]),
    }
)

CLOUD_FACTOR_SCHEMA = vol.Schema(
    {
        vol.Required("value"): vol.All(vol.Coerce(float), vol.Range(min=0, max=100)),
    }
)


def _find_all_auto_control_switches(hass: HomeAssistant) -> set[str]:
    ent_reg = er.async_get(hass)
    entity_ids = set()
    for entry in ent_reg.entities.values():
        if entry.domain == "switch" and entry.platform == DOMAIN:
            entity_ids.add(entry.entity_id)
    return entity_ids


def _filter_sunny_switches(hass: HomeAssistant, entity_ids: set[str]) -> set[str]:
    """Filtre les entity_id fournis : ne garde que les switches Sunny.

    Les cibles inconnues ou étrangères sont ignorées avec un warning au
    lieu de disparaître en silence dans `switch.turn_on`.
    """
    ent_reg = er.async_get(hass)
    resolved: set[str] = set()
    for entity_id in sorted(entity_ids):
        entry = ent_reg.async_get(entity_id)
        if entry is None:
            _LOGGER.warning(
                "set_auto_control : entité '%s' introuvable dans le registre, ignorée",
                entity_id,
            )
            continue
        if entry.domain != "switch" or entry.platform != DOMAIN:
            _LOGGER.warning(
                "set_auto_control : '%s' n'est pas un switch Sunny, ignorée",
                entity_id,
            )
            continue
        resolved.add(entry.entity_id)
    return resolved


def _resolve_area_ids(hass: HomeAssistant, raw_ids: list[str]) -> list[str]:
    area_reg = ar.async_get(hass)
    resolved: list[str] = []
    for value in raw_ids:
        if area_reg.async_get_area(value):
            resolved.append(value)
        elif area := area_reg.async_get_area_by_name(value):
            resolved.append(area.id)
    return resolved


async def _handle_set_auto_control(hass: HomeAssistant, call: ServiceCall) -> None:
    enabled: bool = call.data["enabled"]
    raw_entity_ids = set(call.data.get("entity_id", []))
    area_ids = _resolve_area_ids(hass, call.data.get("area_id", []))

    entity_ids: set[str] = set()
    if raw_entity_ids:
        entity_ids = _filter_sunny_switches(hass, raw_entity_ids)

    if area_ids:
        ent_reg = er.async_get(hass)
        for area_id in area_ids:
            for entry in er.async_entries_for_area(ent_reg, area_id):
                if entry.domain == "switch" and entry.platform == DOMAIN:
                    entity_ids.add(entry.entity_id)

    if not entity_ids and not raw_entity_ids:
        entity_ids = _find_all_auto_control_switches(hass)

    if not entity_ids:
        _LOGGER.warning(
            "Aucun switch de pilotage auto Sunny valide trouvé%s",
            " (cibles fournies ignorées)" if raw_entity_ids else "",
        )
        return

    _LOGGER.info(
        "set_auto_control enabled=%s : %d switch(s) → %s",
        enabled,
        len(entity_ids),
        ", ".join(sorted(entity_ids)),
    )

    service = "turn_on" if enabled else "turn_off"
    await hass.services.async_call(
        "switch",
        service,
        {"entity_id": list(entity_ids)},
        context=call.context,
    )


def _loaded_coordinators(hass: HomeAssistant) -> list[SunnyCoordinator]:
    """Coordinateurs des entries Sunny chargées (runtime_data)."""
    coordinators: list[SunnyCoordinator] = []
    # Seules les entries chargées portent runtime_data : l'attribut n'existe
    # qu'après un setup réussi et HA le supprime au déchargement. Un
    # async_entries() listerait aussi les entries désactivées/ignorées/en
    # échec de setup, dont la simple lecture de runtime_data lèverait
    # AttributeError.
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        coordinator = getattr(entry, "runtime_data", None)
        if coordinator is not None:
            coordinators.append(coordinator)
    return coordinators


async def _handle_refresh(call: ServiceCall) -> None:
    hass = call.hass
    coordinators = _loaded_coordinators(hass)
    if not coordinators:
        _LOGGER.warning("Aucune entry Sunny chargée, refresh ignoré")
        return
    # async_refresh() et non async_request_refresh() : le debouncer du
    # coordinateur (10 s) retarderait le recalcul et rendrait le service
    # non déterministe côté automation (cf. spec du 2026-09-02).
    await asyncio.gather(*(co.async_refresh() for co in coordinators))


async def _handle_set_cloud_factor(hass: HomeAssistant, call: ServiceCall) -> None:
    """Règle l'influence des nuages de toutes les entries Sunny."""
    value = call.data["value"]
    coordinators = _loaded_coordinators(hass)
    if not coordinators:
        _LOGGER.warning("Aucune entry Sunny chargée, set_cloud_factor ignoré")
        return

    for coordinator in coordinators:
        entry = coordinator.entry
        new_data = dict(entry.data)
        if new_data.get(CONF_CLOUD_FACTOR, DEFAULT_CLOUD_FACTOR) == value:
            continue
        new_data[CONF_CLOUD_FACTOR] = value
        hass.config_entries.async_update_entry(entry, data=new_data)
        # Pas d'update listener sur l'entry (cf. AGENTS.md) : la valeur est
        # relue puis le coordinateur rafraîchi, jamais de rechargement.

    _LOGGER.info("set_cloud_factor value=%s sur %d entry(s)", value, len(coordinators))
    await asyncio.gather(*(co.async_request_refresh() for co in coordinators))


def async_register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, SERVICE_SET_AUTO_CONTROL):
        return

    async def _handle(call: ServiceCall) -> None:
        await _handle_set_auto_control(hass, call)

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_AUTO_CONTROL,
        _handle,
        schema=SCHEMA,
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_REFRESH,
        _handle_refresh,
        schema=REFRESH_SCHEMA,
    )

    async def _handle_cloud_factor(call: ServiceCall) -> None:
        await _handle_set_cloud_factor(hass, call)

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_CLOUD_FACTOR,
        _handle_cloud_factor,
        schema=CLOUD_FACTOR_SCHEMA,
    )
