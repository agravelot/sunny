"""Utilitaires de résolution des devices pour l'intégration Sunny."""

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


def fallback_device_info(entry: ConfigEntry, window_name: str) -> DeviceInfo:
    """Crée un DeviceInfo Sunny dédié (fallback)."""
    return DeviceInfo(
        identifiers={(DOMAIN, f"{entry.entry_id}_{window_name}")},
        name=window_name,
        manufacturer="Sunny",
        model="Gestion solaire de store",
    )


async def resolve_cover_device(
    hass: HomeAssistant,
    entry: ConfigEntry,
    cover_entity_id: str,
    window_name: str,
) -> DeviceInfo | None:
    """Résout le DeviceInfo en se liant au device du cover s'il existe.

    Retourne None si le cover n'est pas encore dans l'entity_registry
    (la création des entités Sunny sera différée).
    """
    ent_reg = er.async_get(hass)

    entity_entry = ent_reg.async_get(cover_entity_id)
    if not entity_entry:
        return None

    dev_reg = dr.async_get(hass)

    if not entity_entry.device_id:
        _LOGGER.info(
            "Entité '%s' sans device_id dans l'entity_registry",
            cover_entity_id,
        )
        return fallback_device_info(entry, window_name)

    device = dev_reg.async_get(entity_entry.device_id)
    if not device:
        _LOGGER.info(
            "Device '%s' introuvable dans le device_registry pour l'entité '%s'",
            entity_entry.device_id,
            cover_entity_id,
        )
        return fallback_device_info(entry, window_name)

    if not device.identifiers:
        _LOGGER.info(
            "Device '%s' sans identifiers pour l'entité '%s'",
            device.name or entity_entry.device_id,
            cover_entity_id,
        )
        return fallback_device_info(entry, window_name)

    dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers=device.identifiers,
    )

    return DeviceInfo(identifiers=device.identifiers)


# Suivi partagé des covers pas encore présents dans l'entity_registry : les
# cinq plateformes Sunny y déclarent leurs covers manquants. Un seul listener
# par entry et un seul reload, quelle que soit le nombre de plateformes.
_pending_covers: dict[str, set[str]] = {}
_reload_scheduled: set[str] = set()
_watched_entries: set[str] = set()


def track_pending_covers(hass: HomeAssistant, entry: ConfigEntry, pending_covers: set[str]) -> None:
    """Reloade l'entry quand un cover en attente apparaît dans le registre.

    Les cinq plateformes Sunny partagent le même suivi : seule la première
    inscription par entry installe le listener, et un seul reload est
    planifié même si plusieurs covers arrivent en même temps.
    """
    if not pending_covers:
        return

    entry_id = entry.entry_id
    _pending_covers.setdefault(entry_id, set()).update(pending_covers)

    if entry_id not in _watched_entries:
        _watched_entries.add(entry_id)

        @callback
        def _on_registry_updated(event: Event) -> None:
            entity_id = event.data.get("entity_id")
            pending = _pending_covers.get(entry_id)
            if not pending or entity_id not in pending:
                return
            pending.discard(entity_id)
            if entry_id in _reload_scheduled:
                return
            _reload_scheduled.add(entry_id)
            hass.async_create_task(hass.config_entries.async_reload(entry_id))

        entry.async_on_unload(
            hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, _on_registry_updated)
        )

        @callback
        def _forget_entry() -> None:
            _pending_covers.pop(entry_id, None)
            _reload_scheduled.discard(entry_id)
            _watched_entries.discard(entry_id)

        entry.async_on_unload(_forget_entry)
