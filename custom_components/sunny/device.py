"""Utilitaires de résolution des devices pour l'intégration Sunny."""

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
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
