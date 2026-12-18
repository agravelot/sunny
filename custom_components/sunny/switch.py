"""Switch platform for the Sunny integration."""

import asyncio
import logging
import time
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DEFAULT_COMMAND_TIMEOUT, DEFAULT_POSITION_THRESHOLD
from .coordinator import SunnyCoordinator, _window_key
from .device import fallback_device_info, resolve_cover_device, track_pending_covers

_LOGGER = logging.getLogger(__name__)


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
                # Cover not yet registered: defer creation (like
                # sensor/select/number/button) rather than creating an orphan
                # fallback device that would remain after the cover arrives.
                pending_covers.add(cover_entity_id)
                continue
        else:
            device_info = fallback_device_info(entry, name)

        entities.append(
            SunnyAutoControlSwitch(coordinator, name, idx, window_id, cover_entity_id, device_info)
        )

    track_pending_covers(hass, entry, pending_covers)

    async_add_entities(entities)


class SunnyAutoControlSwitch(CoordinatorEntity, SwitchEntity, RestoreEntity):
    """Switch to enable/disable a blind's auto control."""

    _attr_icon = "mdi:auto-fix"
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: SunnyCoordinator,
        window_name: str,
        window_idx: int,
        window_id: str,
        cover_entity_id: str,
        device_info: DeviceInfo,
    ) -> None:
        super().__init__(coordinator)
        self._window_name = window_name
        self._window_idx = window_idx
        self._window_id = window_id
        self._cover_entity_id = cover_entity_id
        self._attr_unique_id = (
            f"{coordinator.entry.entry_id}_{window_id}_{window_name}_auto_control"
        )
        self._attr_device_info = device_info
        self._attr_name = f"{window_name} Pilotage auto"
        self._attr_is_on = False
        self._command_target: int | None = None
        self._command_threshold: int = DEFAULT_POSITION_THRESHOLD
        self._command_expires_at: float = 0
        self._last_command_target: int | None = None
        self._command_start_position: int | None = None
        self._command_moved: bool = False

    def _set_command_target(self, position: int, threshold: int) -> None:
        """Record the target tracked by auto control with a deadline."""
        self._command_target = position
        self._command_threshold = threshold
        self._command_expires_at = time.monotonic() + float(
            self.coordinator.entry.options.get("command_timeout", DEFAULT_COMMAND_TIMEOUT)
        )
        state = self.hass.states.get(self._cover_entity_id)
        self._command_start_position = self._resolve_position(state) if state is not None else None
        self._command_moved = False

    def _release_command(self) -> None:
        """End an auto command that has reached its destination.

        The target is kept in `_last_command_target` so that the settle
        events following the arrival are not interpreted
        as a manual intervention (the coordinator's `desired_position`
        snapshot may have drifted during the movement, e.g. lux_target).
        """
        if self._command_target is not None:
            self._last_command_target = self._command_target
        self._command_target = None
        self._command_expires_at = 0
        self._command_start_position = None
        self._command_moved = False

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state is not None:
            self._attr_is_on = last_state.state == "on"
        self.async_on_remove(
            async_track_state_change_event(
                self.hass, [self._cover_entity_id], self._on_cover_state_change
            )
        )
        self._handle_coordinator_update()

    @callback
    def _handle_coordinator_update(self) -> None:
        data = self.coordinator.data.get(self._window_id)
        if data is None:
            return

        if self._attr_is_on:
            desired_position = data.get("desired_position")
            cover_entity = data.get("cover_entity")
            if desired_position is not None and cover_entity:
                threshold = int(
                    self.coordinator.entry.options.get(
                        "position_threshold", DEFAULT_POSITION_THRESHOLD
                    )
                )
                if self._command_target is not None:
                    if self._expired():
                        if self._command_was_overridden(
                            self._command_target, threshold, cover_entity
                        ):
                            self._disable_auto()
                            self.async_write_ha_state()
                            return
                        self._release_command()
                    else:
                        self.async_write_ha_state()
                        return
                if self._should_apply(desired_position, threshold, cover_entity):
                    self._set_command_target(desired_position, threshold)
                    self.hass.async_create_task(
                        self._apply_staggered(cover_entity, desired_position)
                    )

        self.async_write_ha_state()

    @callback
    def _on_cover_state_change(self, event) -> None:
        if not self._attr_is_on:
            return

        new_state = event.data.get("new_state")
        if new_state is None:
            return
        new_position = self._resolve_position(new_state)
        if new_position is None:
            return

        # Suppress events while the cover reaches the auto target,
        # except in case of manual intervention.
        if self._command_target is not None:
            if abs(new_position - self._command_target) <= self._command_threshold:
                # An integration may publish the TARGET position right on command,
                # before any movement (MQTT/Zigbee2MQTT). Accept the arrival
                # only after a real movement, otherwise the first physical event
                # would be taken for a manual intervention.
                if self._command_moved or self._command_start_position is None:
                    self._release_command()
                return
            was_moved = self._command_moved
            self._command_moved = True
            old_state = event.data.get("old_state")
            if not self._manual_intervention(old_state, new_state, new_position, was_moved):
                return
            self._command_target = None
            self._command_expires_at = 0
            self._last_command_target = None
            self._command_start_position = None
            self._command_moved = False

        data = self.coordinator.data.get(self._window_id)
        if data is None:
            return
        desired = data.get("desired_position")
        if desired is not None:
            threshold = int(
                self.coordinator.entry.options.get("position_threshold", DEFAULT_POSITION_THRESHOLD)
            )
            if not self._position_differs(new_position, desired, threshold):
                return
            # Settle event right after arrival: the desired position may
            # have been recomputed during the movement → do not disable if
            # the blind is indeed at the previous auto target.
            if (
                self._last_command_target is not None
                and abs(new_position - self._last_command_target) <= threshold
            ):
                return

        self._disable_auto()
        self.async_write_ha_state()

    def _resolve_window_index(self, windows: list[dict]) -> int | None:
        """Current window index: cover_entity → id → positional index."""
        if self._cover_entity_id:
            for i, w in enumerate(windows):
                if w.get("cover_entity") == self._cover_entity_id:
                    return i
        if self._window_id:
            for i, w in enumerate(windows):
                if w.get("id") == self._window_id:
                    return i
        return self._window_idx if 0 <= self._window_idx < len(windows) else None

    async def _apply_staggered(self, cover_entity: str, position: int) -> None:
        # Index resolved from the current options: the positional index
        # from construction becomes stale when a window is removed.
        windows = self.coordinator.entry.options.get("windows", [])
        idx = self._resolve_window_index(windows)
        delay = (idx if idx is not None else 0) * self.coordinator.stagger_delay
        if delay > 0:
            await asyncio.sleep(delay)
        await self._apply_position(cover_entity, position)

    async def _apply_position(self, cover_entity: str, position: int) -> None:
        try:
            await self.hass.services.async_call(
                "cover",
                "set_cover_position",
                {"entity_id": cover_entity, "position": position},
                blocking=True,
            )
        except Exception:
            _LOGGER.exception(
                "Erreur lors de l'application de la position %s sur %s",
                position,
                cover_entity,
            )

    def _should_apply(self, new: int, threshold: int, cover_entity: str) -> bool:
        state = self.hass.states.get(cover_entity)
        if state is None or state.state in ("unavailable", "unknown"):
            return True
        current = self._resolve_position(state)
        if current is None:
            return True
        if new == current:
            return False
        if new in (0, 100):
            return True
        return abs(new - current) >= threshold

    @staticmethod
    def _resolve_position(state) -> int | None:
        pos = state.attributes.get("current_position")
        if pos is not None:
            try:
                return int(float(pos))
            except (ValueError, TypeError):
                pass
        try:
            return int(float(state.state))
        except (ValueError, TypeError):
            return None

    def _expired(self) -> bool:
        """True if the current auto command has passed its deadline."""
        return bool(self._command_expires_at) and time.monotonic() > self._command_expires_at

    def _command_was_overridden(
        self, desired_position: int, threshold: int, cover_entity: str
    ) -> bool:
        """True if, after expiry, the cover is not at the desired position."""
        state = self.hass.states.get(cover_entity)
        if state is None or state.state in ("unavailable", "unknown"):
            return False
        current = self._resolve_position(state)
        if current is None:
            return False
        return self._position_differs(current, desired_position, threshold)

    @staticmethod
    def _position_differs(current: int, desired: int, threshold: int) -> bool:
        """True if the current position really differs from the desired position."""
        if abs(current - desired) <= threshold:
            return False
        if desired in (0, 100) and current == desired:
            return False
        return True

    def _manual_intervention(
        self, old_state, new_state, new_position: int, was_moved: bool = True
    ) -> bool:
        """True if the cover movement does not come from auto control.

        Signals: moving away from the target, expired command, or arrival at
        rest on a position different from the target.
        """
        target = self._command_target
        tolerance = self._command_threshold
        if self._expired():
            return True
        old_position = self._resolve_position(old_state) if old_state is not None else None
        if old_position is None:
            return False
        # Previous position already at the target without any observed movement
        # since the command: target published in advance (optimistic), not proof.
        if (
            abs(old_position - target) <= tolerance
            and self._command_start_position is not None
            and not was_moved
        ):
            return False
        if abs(new_position - target) > abs(old_position - target) + tolerance:
            return True
        if (
            self._is_settle_transition(old_state, new_state)
            and abs(new_position - target) > tolerance
        ):
            return True
        return False

    @staticmethod
    def _is_settle_transition(old_state, new_state) -> bool:
        """True if the cover transitions from a moving state to a stationary state."""
        moving = {"opening", "closing", "moving"}
        stationary = {"open", "closed", "idle", "stopped"}
        if old_state is None or new_state is None:
            return False
        return str(old_state.state) in moving and str(new_state.state) in stationary

    def _disable_auto(self) -> None:
        """Disable auto control after a manual intervention."""
        self._attr_is_on = False
        self._command_target = None
        self._command_expires_at = 0
        self._last_command_target = None
        self._command_start_position = None
        self._command_moved = False
        _LOGGER.info(
            "Pilotage auto désactivé pour %s (intervention manuelle détectée)",
            self._window_name,
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._attr_is_on = True
        data = self.coordinator.data.get(self._window_id)
        if data:
            desired_position = data.get("desired_position")
            cover_entity = data.get("cover_entity")
            if desired_position is not None and cover_entity:
                threshold = int(
                    self.coordinator.entry.options.get(
                        "position_threshold", DEFAULT_POSITION_THRESHOLD
                    )
                )
                if self._should_apply(desired_position, threshold, cover_entity):
                    self._set_command_target(desired_position, threshold)
                    await self._apply_staggered(cover_entity, desired_position)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        self._attr_is_on = False
        self._command_target = None
        self._command_expires_at = 0
        self._last_command_target = None
        self._command_start_position = None
        self._command_moved = False
        self.async_write_ha_state()
