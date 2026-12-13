"""Tests unitaires pour le switch de pilotage automatique."""

import sys
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

SRC = Path(__file__).resolve().parent.parent / "custom_components" / "sunny"
sys.path.insert(0, str(SRC))


# ---------------------------------------------------------------------------
# Mocks des modules Home Assistant
# ---------------------------------------------------------------------------


class _MockRestoreEntity:
    async def async_added_to_hass(self) -> None:
        pass

    async def async_get_last_state(self):
        return None


class _MockSwitchEntity:
    _attr_icon = None
    _attr_has_entity_name = False
    _attr_is_on = False
    _attr_unique_id = None
    _attr_device_info = None
    _attr_name = None
    _attr_entity_category = None

    def async_write_ha_state(self):
        pass

    def async_on_remove(self, callback):
        pass


class _MockCoordinatorEntity:
    coordinator = None

    def __init__(self, coordinator, *args, context=None, **kwargs):
        self.coordinator = coordinator


class _MockSensorEntity:
    pass


class _MockSelectEntity:
    pass


class _MockDataUpdateCoordinator:
    # SunnyCoordinator hérite de DataUpdateCoordinator[dict[str, Any]] :
    # le mock doit supporter la souscription.
    __class_getitem__ = classmethod(lambda cls, item: cls)

    def __init__(self, *args, **kwargs):
        pass

    async def async_config_entry_first_refresh(self):
        pass

    async def async_request_refresh(self):
        pass


class _MockDeviceInfo:
    def __init__(self, *args, **kwargs):
        for k, v in kwargs.items():
            setattr(self, k, v)


def _setup_ha_mocks():
    ha_switch = MagicMock()
    ha_switch.SwitchEntity = _MockSwitchEntity

    ha_sensor = MagicMock()
    ha_sensor.SensorEntity = _MockSensorEntity
    ha_sensor.SensorStateClass = MagicMock()

    ha_select = MagicMock()
    ha_select.SelectEntity = _MockSelectEntity

    ha_restore = MagicMock()
    ha_restore.RestoreEntity = _MockRestoreEntity

    ha_update = MagicMock()
    ha_update.CoordinatorEntity = _MockCoordinatorEntity
    ha_update.DataUpdateCoordinator = _MockDataUpdateCoordinator
    ha_update.UpdateFailed = type("UpdateFailed", (Exception,), {})

    ha_device_registry = MagicMock()
    ha_device_registry.DeviceInfo = _MockDeviceInfo

    ha_event = MagicMock()
    ha_event.async_track_entity_registry_updated_event = MagicMock()
    ha_event.async_track_state_change_event = MagicMock(return_value=MagicMock())

    ha_helpers = MagicMock()
    ha_helpers.device_registry = ha_device_registry
    ha_helpers.entity_registry = MagicMock()
    ha_helpers.event = ha_event

    ha_core = MagicMock()
    ha_core.HomeAssistant = MagicMock
    ha_core.callback = lambda f: f

    ha_config_entries = MagicMock()
    ha_config_entries.ConfigEntry = MagicMock

    ha_entity_platform = MagicMock()
    ha_entity_platform.AddEntitiesCallback = MagicMock

    ha_const = MagicMock()
    ha_const.PERCENTAGE = "%"

    ha = MagicMock()
    ha.components = MagicMock()
    ha.components.switch = ha_switch
    ha.components.sensor = ha_sensor
    ha.components.select = ha_select
    ha.helpers = ha_helpers
    ha.core = ha_core
    ha.config_entries = ha_config_entries
    ha.const = ha_const

    sys.modules["homeassistant"] = ha
    sys.modules["homeassistant.components"] = ha.components
    sys.modules["homeassistant.components.switch"] = ha_switch
    sys.modules["homeassistant.components.sensor"] = ha_sensor
    sys.modules["homeassistant.components.select"] = ha_select
    sys.modules["homeassistant.helpers"] = ha_helpers
    sys.modules["homeassistant.helpers.restore_state"] = ha_restore
    sys.modules["homeassistant.helpers.update_coordinator"] = ha_update
    sys.modules["homeassistant.helpers.device_registry"] = ha_device_registry
    sys.modules["homeassistant.helpers.event"] = ha_event
    sys.modules["homeassistant.helpers.entity_platform"] = ha_entity_platform
    sys.modules["homeassistant.core"] = ha_core
    sys.modules["homeassistant.config_entries"] = ha_config_entries
    sys.modules["homeassistant.const"] = ha_const


_setup_ha_mocks()

SRC = Path(__file__).resolve().parent.parent / "custom_components" / "sunny"
sys.path.insert(0, str(SRC.parent))

from sunny import switch as switch_module

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_hass():
    hass = MagicMock()
    hass.services.async_call = AsyncMock()
    hass.async_create_task = MagicMock()
    return hass


@pytest.fixture
def mock_coordinator(mock_hass):
    coord = MagicMock()
    coord.entry = MagicMock()
    coord.entry.entry_id = "test_entry"
    coord.hass = mock_hass
    coord.stagger_delay = 1
    coord.data = {
        "test_id": {
            "desired_position": 50,
            "cover_entity": "cover.test_shutter",
        },
    }
    return coord


@pytest.fixture
def device_info():
    return MagicMock()


@pytest.fixture
def switch_instance(mock_coordinator, device_info, mock_hass):
    s = switch_module.SunnyAutoControlSwitch(
        mock_coordinator,
        "Test",
        0,
        "test_id",
        "cover.test_shutter",
        device_info,
    )
    s.hass = mock_hass
    s._attr_is_on = False
    return s


def _windows_options_with_test_at(idx):
    """Options avec le volet de test en position `idx` dans la liste."""
    windows = [
        {"name": f"Autre{i}", "cover_entity": f"cover.autre{i}", "id": f"fid{i}"}
        for i in range(idx)
    ]
    windows.append({"name": "Test", "cover_entity": "cover.test_shutter", "id": "test_id"})
    return {"windows": windows}


def _mock_state(state_value, current_position=None):
    """Crée un mock State avec .state = state_value et attributes."""
    state = MagicMock()
    state.state = state_value
    attrs = {}
    if current_position is not None:
        attrs["current_position"] = current_position
    state.attributes = attrs
    return state


# ---------------------------------------------------------------------------
# Tests SunnyAutoControlSwitch
# ---------------------------------------------------------------------------


class TestSunnyAutoControlSwitch:
    def test_initial_state_off(self, switch_instance):
        assert switch_instance._attr_is_on is False

    def test_unique_id_format(self, switch_instance):
        assert switch_instance._attr_unique_id == "test_entry_test_id_Test_auto_control"

    def test_entity_name(self, switch_instance):
        assert switch_instance._attr_name == "Test Pilotage auto"
        assert switch_instance._attr_has_entity_name is True

    @pytest.mark.asyncio
    async def test_turn_on_activates(self, switch_instance, mock_hass):
        switch_instance.async_write_ha_state = MagicMock()
        await switch_instance.async_turn_on()
        assert switch_instance._attr_is_on is True
        switch_instance.async_write_ha_state.assert_called()

    @pytest.mark.asyncio
    async def test_turn_on_applies_position(self, switch_instance, mock_coordinator, mock_hass):
        mock_hass.services.async_call.reset_mock()
        await switch_instance.async_turn_on()
        mock_hass.services.async_call.assert_called_once_with(
            "cover",
            "set_cover_position",
            {"entity_id": "cover.test_shutter", "position": 50},
            blocking=True,
        )

    @pytest.mark.asyncio
    async def test_turn_on_sets_command_target(self, switch_instance, mock_coordinator, mock_hass):
        switch_instance._command_target = None
        mock_hass.services.async_call.reset_mock()
        await switch_instance.async_turn_on()
        assert switch_instance._command_target == 50
        mock_hass.services.async_call.assert_called_once()

    @pytest.mark.asyncio
    async def test_turn_on_no_cover_entity(self, switch_instance, mock_coordinator, mock_hass):
        mock_coordinator.data["test_id"]["cover_entity"] = None
        mock_hass.services.async_call.reset_mock()
        await switch_instance.async_turn_on()
        mock_hass.services.async_call.assert_not_called()

    @pytest.mark.asyncio
    async def test_turn_off_deactivates(self, switch_instance):
        switch_instance._attr_is_on = True
        switch_instance.async_write_ha_state = MagicMock()
        await switch_instance.async_turn_off()
        assert switch_instance._attr_is_on is False
        switch_instance.async_write_ha_state.assert_called()

    @pytest.mark.asyncio
    async def test_turn_off_clears_command_target(self, switch_instance):
        switch_instance._attr_is_on = True
        switch_instance._command_target = 50
        await switch_instance.async_turn_off()
        assert switch_instance._command_target is None

    def test_coord_update_applies_when_on(self, switch_instance, mock_hass):
        switch_instance._attr_is_on = True
        switch_instance.async_write_ha_state = MagicMock()
        switch_instance._handle_coordinator_update()
        mock_hass.async_create_task.assert_called_once()
        switch_instance.async_write_ha_state.assert_called_once()

    def test_coord_update_sets_command_target(self, switch_instance, mock_hass):
        switch_instance._attr_is_on = True
        switch_instance._command_target = None
        switch_instance.async_write_ha_state = MagicMock()
        switch_instance._handle_coordinator_update()
        assert switch_instance._command_target == 50
        mock_hass.async_create_task.assert_called_once()

    def test_coord_update_skips_when_off(self, switch_instance, mock_hass):
        switch_instance._attr_is_on = False
        mock_hass.async_create_task.reset_mock()
        switch_instance._handle_coordinator_update()
        mock_hass.async_create_task.assert_not_called()

    def test_no_data_does_nothing(self, switch_instance, mock_coordinator, mock_hass):
        switch_instance._attr_is_on = True
        mock_hass.async_create_task.reset_mock()
        mock_coordinator.data = {}
        switch_instance._handle_coordinator_update()
        mock_hass.async_create_task.assert_not_called()

    def test_no_desired_position_does_nothing(self, switch_instance, mock_coordinator, mock_hass):
        switch_instance._attr_is_on = True
        mock_hass.async_create_task.reset_mock()
        mock_coordinator.data["test_id"]["desired_position"] = None
        switch_instance._handle_coordinator_update()
        mock_hass.async_create_task.assert_not_called()

    def test_no_cover_entity_does_nothing(self, switch_instance, mock_coordinator, mock_hass):
        switch_instance._attr_is_on = True
        mock_hass.async_create_task.reset_mock()
        mock_coordinator.data["test_id"]["cover_entity"] = None
        switch_instance._handle_coordinator_update()
        mock_hass.async_create_task.assert_not_called()

    def test_pending_command_blocks_reapply(self, switch_instance, mock_hass):
        """Une commande en cours (non expirée) empêche un nouvel envoi."""
        switch_instance._attr_is_on = True
        switch_instance._command_target = 50
        switch_instance._command_threshold = 3
        switch_instance._command_expires_at = time.monotonic() + 60
        switch_instance.async_write_ha_state = MagicMock()
        mock_hass.async_create_task.reset_mock()

        switch_instance._handle_coordinator_update()

        mock_hass.async_create_task.assert_not_called()
        switch_instance.async_write_ha_state.assert_called_once()

    def test_expired_command_overridden_disables(self, switch_instance, mock_hass):
        """Commande expirée + volet loin de la cible → intervention manuelle → off."""
        switch_instance._attr_is_on = True
        switch_instance._command_target = 50
        switch_instance._command_expires_at = time.monotonic() - 1
        switch_instance.async_write_ha_state = MagicMock()
        mock_hass.async_create_task.reset_mock()
        switch_instance.hass.states.get.return_value = _mock_state("80")

        switch_instance._handle_coordinator_update()

        assert switch_instance._attr_is_on is False
        mock_hass.async_create_task.assert_not_called()
        switch_instance.async_write_ha_state.assert_called_once()

    def test_expired_command_at_desired_no_reapply(self, switch_instance, mock_hass):
        """Commande expirée mais le volet est à la cible → aucune ré-application."""
        switch_instance._attr_is_on = True
        switch_instance._command_target = 50
        switch_instance._command_expires_at = time.monotonic() - 1
        switch_instance.async_write_ha_state = MagicMock()
        mock_hass.async_create_task.reset_mock()
        switch_instance.hass.states.get.return_value = _mock_state("50")

        switch_instance._handle_coordinator_update()

        assert switch_instance._attr_is_on is True
        assert switch_instance._command_target is None
        mock_hass.async_create_task.assert_not_called()
        switch_instance.async_write_ha_state.assert_called_once()

    def test_expired_command_reached_target_reapplies_new_desired(
        self, switch_instance, mock_coordinator, mock_hass
    ):
        """Commande expirée mais cible commandée atteinte → pas de disable,
        la nouvelle position désirée (dérivée entre-temps) est appliquée."""
        switch_instance._attr_is_on = True
        switch_instance._command_target = 50
        switch_instance._command_expires_at = time.monotonic() - 1
        switch_instance.async_write_ha_state = MagicMock()
        mock_hass.async_create_task.reset_mock()
        mock_coordinator.data["test_id"]["desired_position"] = 60
        switch_instance.hass.states.get.return_value = _mock_state("50")

        switch_instance._handle_coordinator_update()

        assert switch_instance._attr_is_on is True
        assert switch_instance._command_target == 60
        mock_hass.async_create_task.assert_called_once()

    @pytest.mark.asyncio
    async def test_apply_position_error_is_logged(self, switch_instance, mock_hass):
        mock_hass.services.async_call.side_effect = RuntimeError("cover indisponible")
        switch_instance.async_write_ha_state = MagicMock()

        await switch_instance._apply_position("cover.test_shutter", 50)

        mock_hass.services.async_call.assert_called_once()

    @pytest.mark.asyncio
    async def test_restore_state_on(self, switch_instance):
        switch_instance.async_get_last_state = AsyncMock(return_value=MagicMock(state="on"))
        switch_instance.async_write_ha_state = MagicMock()
        switch_instance._handle_coordinator_update = MagicMock()

        await switch_instance.async_added_to_hass()

        assert switch_instance._attr_is_on is True
        switch_instance._handle_coordinator_update.assert_called_once()

    @pytest.mark.asyncio
    async def test_restore_state_off(self, switch_instance):
        switch_instance.async_get_last_state = AsyncMock(return_value=MagicMock(state="off"))
        switch_instance._handle_coordinator_update = MagicMock()

        await switch_instance.async_added_to_hass()

        assert switch_instance._attr_is_on is False

    @pytest.mark.asyncio
    async def test_restore_no_state_uses_default(self, switch_instance):
        switch_instance.async_get_last_state = AsyncMock(return_value=None)
        switch_instance._handle_coordinator_update = MagicMock()

        await switch_instance.async_added_to_hass()

        assert switch_instance._attr_is_on is False

    # --- Stagger tests ---

    @pytest.mark.asyncio
    async def test_apply_staggered_delay_skipped_when_zero(
        self, switch_instance, mock_coordinator, mock_hass
    ):
        mock_coordinator.entry.options = _windows_options_with_test_at(0)
        mock_coordinator.stagger_delay = 0
        mock_hass.services.async_call.reset_mock()
        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            await switch_instance._apply_staggered("cover.test_shutter", 50)
            mock_sleep.assert_not_called()
        mock_hass.services.async_call.assert_called_once_with(
            "cover",
            "set_cover_position",
            {"entity_id": "cover.test_shutter", "position": 50},
            blocking=True,
        )

    @pytest.mark.asyncio
    async def test_apply_staggered_window_idx_0_no_delay(
        self, switch_instance, mock_coordinator, mock_hass
    ):
        mock_coordinator.entry.options = _windows_options_with_test_at(0)
        mock_coordinator.stagger_delay = 3
        mock_hass.services.async_call.reset_mock()
        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            await switch_instance._apply_staggered("cover.test_shutter", 50)
            mock_sleep.assert_not_called()
        mock_hass.services.async_call.assert_called_once()

    @pytest.mark.asyncio
    async def test_apply_staggered_window_idx_3_delay_3s(
        self, switch_instance, mock_coordinator, mock_hass
    ):
        mock_coordinator.entry.options = _windows_options_with_test_at(3)
        mock_coordinator.stagger_delay = 1
        mock_hass.services.async_call.reset_mock()
        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            await switch_instance._apply_staggered("cover.test_shutter", 50)
            mock_sleep.assert_awaited_once_with(3.0)
        mock_hass.services.async_call.assert_called_once()

    @pytest.mark.asyncio
    async def test_apply_staggered_custom_delay_and_idx(
        self, switch_instance, mock_coordinator, mock_hass
    ):
        mock_coordinator.entry.options = _windows_options_with_test_at(2)
        mock_coordinator.stagger_delay = 5
        mock_hass.services.async_call.reset_mock()
        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            await switch_instance._apply_staggered("cover.test_shutter", 50)
            mock_sleep.assert_awaited_once_with(10.0)
        mock_hass.services.async_call.assert_called_once()

    @pytest.mark.asyncio
    async def test_apply_staggered_stale_positional_index(
        self, switch_instance, mock_coordinator, mock_hass
    ):
        """Régression : index positionnel obsolète après retrait d'une fenêtre."""
        switch_instance._window_idx = 3  # obsolète : options courantes ≠ construction
        mock_coordinator.entry.options = _windows_options_with_test_at(1)
        mock_coordinator.stagger_delay = 2
        mock_hass.services.async_call.reset_mock()
        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            await switch_instance._apply_staggered("cover.test_shutter", 50)
            mock_sleep.assert_awaited_once_with(2.0)
        mock_hass.services.async_call.assert_called_once()

    @pytest.mark.asyncio
    async def test_apply_staggered_matches_window_by_id(
        self, switch_instance, mock_coordinator, mock_hass
    ):
        """Avant l'index positionnel, l'id stable résout la fenêtre."""
        switch_instance._window_idx = 0
        mock_coordinator.entry.options = {
            "windows": [
                {"name": "Autre0", "cover_entity": "cover.autre0", "id": "fid0"},
                {"name": "Autre1", "cover_entity": "cover.autre1", "id": "fid1"},
                {"name": "Test", "cover_entity": "cover.renamed", "id": "test_id"},
            ]
        }
        mock_coordinator.stagger_delay = 4
        mock_hass.services.async_call.reset_mock()
        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            await switch_instance._apply_staggered("cover.test_shutter", 50)
            mock_sleep.assert_awaited_once_with(8.0)
        mock_hass.services.async_call.assert_called_once()

    @pytest.mark.asyncio
    async def test_apply_staggered_falls_back_to_positional_index(
        self, switch_instance, mock_coordinator, mock_hass
    ):
        """Sans cover_entity ni id, l'index de construction reste le repli."""
        switch_instance._window_idx = 1
        mock_coordinator.entry.options = {"windows": [{"name": "Autre0"}, {"name": "Autre1"}]}
        mock_coordinator.stagger_delay = 3
        mock_hass.services.async_call.reset_mock()
        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            await switch_instance._apply_staggered("cover.test_shutter", 50)
            mock_sleep.assert_awaited_once_with(3.0)
        mock_hass.services.async_call.assert_called_once()

    @pytest.mark.asyncio
    async def test_apply_staggered_delegates_to_apply_position(
        self, switch_instance, mock_coordinator, mock_hass
    ):
        """Vérifie que _apply_staggered appelle bien _apply_position avec les bons arguments."""
        mock_coordinator.stagger_delay = 0
        mock_hass.services.async_call.reset_mock()
        with patch("asyncio.sleep", new_callable=AsyncMock):
            await switch_instance._apply_staggered("cover.test_shutter", 75)
        mock_hass.services.async_call.assert_called_once_with(
            "cover",
            "set_cover_position",
            {"entity_id": "cover.test_shutter", "position": 75},
            blocking=True,
        )


# ---------------------------------------------------------------------------
# Tests WindowIdLookup
# ---------------------------------------------------------------------------


class TestWindowIdLookup:
    """Régression : les données coordinator sont lues par window_id, pas par nom.

    Deux fenêtres peuvent porter le même nom (noms créés avant la validation
    ou ne différant que par la casse) : chaque switch doit piloter SON cover.
    """

    def _make(self, mock_hass, name, window_id, window_idx=0):
        coord = MagicMock()
        coord.entry = MagicMock()
        coord.entry.entry_id = "test_entry"
        coord.entry.options = {}
        coord.stagger_delay = 0
        coord.data = {
            "cover.grand": {"desired_position": 30, "cover_entity": "cover.grand"},
            "cover.petit": {"desired_position": 70, "cover_entity": "cover.petit"},
        }
        s = switch_module.SunnyAutoControlSwitch(
            coord,
            name,
            window_idx,
            window_id,
            window_id,
            MagicMock(),
        )
        s.hass = mock_hass
        s.async_write_ha_state = MagicMock()
        mock_hass.services.async_call.reset_mock()
        return s

    @pytest.mark.asyncio
    async def test_turn_on_commands_own_cover_first(self, mock_hass):
        s = self._make(mock_hass, "salon", "cover.grand")
        await s.async_turn_on()
        mock_hass.services.async_call.assert_called_once_with(
            "cover",
            "set_cover_position",
            {"entity_id": "cover.grand", "position": 30},
            blocking=True,
        )

    @pytest.mark.asyncio
    async def test_turn_on_commands_own_cover_second(self, mock_hass):
        s = self._make(mock_hass, "salon", "cover.petit", window_idx=1)
        await s.async_turn_on()
        mock_hass.services.async_call.assert_called_once_with(
            "cover",
            "set_cover_position",
            {"entity_id": "cover.petit", "position": 70},
            blocking=True,
        )

    def test_coordinator_update_reads_by_window_id(self, mock_hass):
        s = self._make(mock_hass, "salon", "cover.petit")
        s._attr_is_on = True
        s._handle_coordinator_update()
        assert s._command_target == 70


# ---------------------------------------------------------------------------
# Tests ShouldApply
# ---------------------------------------------------------------------------


class TestShouldApply:
    """Tests unitaires pour la méthode _should_apply."""

    def _make_switch(self, mock_hass):
        coord = MagicMock()
        coord.entry = MagicMock()
        coord.entry.options = {}
        coord.entry.entry_id = "test_entry"
        coord.data = {"test_id": {"desired_position": 50, "cover_entity": "cover.test_shutter"}}
        s = switch_module.SunnyAutoControlSwitch(
            coord,
            "Test",
            0,
            "test_id",
            "cover.test_shutter",
            MagicMock(),
        )
        s.hass = mock_hass
        return s

    def test_state_none_applies(self, mock_hass):
        s = self._make_switch(mock_hass)
        s.hass.states.get.return_value = None
        assert s._should_apply(50, 3, "cover.x") is True

    def test_state_unavailable_applies(self, mock_hass):
        s = self._make_switch(mock_hass)
        s.hass.states.get.return_value = _mock_state("unavailable")
        assert s._should_apply(50, 3, "cover.x") is True

    def test_state_unknown_applies(self, mock_hass):
        s = self._make_switch(mock_hass)
        s.hass.states.get.return_value = _mock_state("unknown")
        assert s._should_apply(50, 3, "cover.x") is True

    def test_state_invalid_applies(self, mock_hass):
        s = self._make_switch(mock_hass)
        s.hass.states.get.return_value = _mock_state("closed")
        assert s._should_apply(50, 3, "cover.x") is True

    def test_same_position_skips(self, mock_hass):
        s = self._make_switch(mock_hass)
        s.hass.states.get.return_value = _mock_state("50")
        assert s._should_apply(50, 3, "cover.x") is False

    def test_target_zero_always_applies(self, mock_hass):
        s = self._make_switch(mock_hass)
        s.hass.states.get.return_value = _mock_state("50")
        assert s._should_apply(0, 3, "cover.x") is True

    def test_target_100_always_applies(self, mock_hass):
        s = self._make_switch(mock_hass)
        s.hass.states.get.return_value = _mock_state("50")
        assert s._should_apply(100, 3, "cover.x") is True

    def test_current_zero_target_zero_skips(self, mock_hass):
        s = self._make_switch(mock_hass)
        s.hass.states.get.return_value = _mock_state("0")
        assert s._should_apply(0, 3, "cover.x") is False

    def test_change_above_threshold_applies(self, mock_hass):
        s = self._make_switch(mock_hass)
        s.hass.states.get.return_value = _mock_state("50")
        assert s._should_apply(54, 3, "cover.x") is True

    def test_change_below_threshold_skips(self, mock_hass):
        s = self._make_switch(mock_hass)
        s.hass.states.get.return_value = _mock_state("50")
        assert s._should_apply(52, 3, "cover.x") is False

    def test_threshold_zero_always_applies_on_change(self, mock_hass):
        s = self._make_switch(mock_hass)
        s.hass.states.get.return_value = _mock_state("50")
        assert s._should_apply(51, 0, "cover.x") is True


# ---------------------------------------------------------------------------
# Tests OnCoverStateChange
# ---------------------------------------------------------------------------


class TestOnCoverStateChange:
    """Tests unitaires pour la détection d'intervention manuelle."""

    def _make_switch(self, mock_hass, desired_position=50):
        coord = MagicMock()
        coord.entry = MagicMock()
        coord.entry.options = {}
        coord.entry.entry_id = "test_entry"
        coord.data = {
            "test_id": {
                "desired_position": desired_position,
                "cover_entity": "cover.test_shutter",
            },
        }
        s = switch_module.SunnyAutoControlSwitch(
            coord,
            "Test",
            0,
            "test_id",
            "cover.test_shutter",
            MagicMock(),
        )
        s.hass = mock_hass
        s.async_write_ha_state = MagicMock()
        return s

    def _event(
        self, state_value, current_position=None, old_state_value=None, old_current_position=None
    ):
        new_state = _mock_state(state_value, current_position)
        event = MagicMock()
        event.data = {"new_state": new_state}
        if old_state_value is not None:
            old_state = _mock_state(old_state_value, old_current_position)
            event.data["old_state"] = old_state
        return event

    # --- command_target suppression ---

    def test_command_target_suppresses(self, mock_hass):
        """Position intermédiaire ignorée quand Sunny a une cible en cours."""
        s = self._make_switch(mock_hass, desired_position=0)
        s._attr_is_on = True
        s._command_target = 0
        s._command_threshold = 3

        s._on_cover_state_change(self._event("25"))

        assert s._attr_is_on is True
        assert s._command_target is not None
        s.async_write_ha_state.assert_not_called()

    def test_command_target_cleared_at_destination(self, mock_hass):
        """_command_target est clear quand le cover atteint sa destination."""
        s = self._make_switch(mock_hass, desired_position=0)
        s._attr_is_on = True
        s._command_target = 0
        s._command_threshold = 3

        s._on_cover_state_change(self._event("0"))

        assert s._attr_is_on is True
        assert s._command_target is None
        s.async_write_ha_state.assert_not_called()

    def test_command_target_cleared_within_threshold(self, mock_hass):
        """_command_target est clear quand le cover est proche de la destination."""
        s = self._make_switch(mock_hass, desired_position=0)
        s._attr_is_on = True
        s._command_target = 0
        s._command_threshold = 3

        s._on_cover_state_change(self._event("2"))

        assert s._attr_is_on is True
        assert s._command_target is None
        s.async_write_ha_state.assert_not_called()

    def test_command_target_far_from_target_still_suppressed(self, mock_hass):
        """Même loin de la cible, on supprime pendant le transit."""
        s = self._make_switch(mock_hass, desired_position=0)
        s._attr_is_on = True
        s._command_target = 0
        s._command_threshold = 3

        s._on_cover_state_change(self._event("80"))

        assert s._attr_is_on is True
        assert s._command_target == 0
        s.async_write_ha_state.assert_not_called()

    def test_command_target_suppresses_same_state_different_position(self, mock_hass):
        """Même état mais position différente → encore en transit → supprimé."""
        s = self._make_switch(mock_hass, desired_position=0)
        s._attr_is_on = True
        s._command_target = 0
        s._command_threshold = 3

        s._on_cover_state_change(
            self._event(
                "open",
                current_position=7,
                old_state_value="open",
                old_current_position=15,
            )
        )

        assert s._attr_is_on is True
        assert s._command_target == 0
        s.async_write_ha_state.assert_not_called()

    def test_command_target_state_changed_position_match(self, mock_hass):
        """Changement d'état ET position correspond → command_target est clear."""
        s = self._make_switch(mock_hass, desired_position=0)
        s._attr_is_on = True
        s._command_target = 0
        s._command_threshold = 3

        s._on_cover_state_change(
            self._event(
                "closed",
                current_position=0,
                old_state_value="open",
                old_current_position=3,
            )
        )

        assert s._attr_is_on is True
        assert s._command_target is None
        s.async_write_ha_state.assert_not_called()

    def test_command_target_state_changed_far_from_target_disables(self, mock_hass):
        """Changement d'état + position qui s'éloigne de la cible → intervention manuelle."""
        s = self._make_switch(mock_hass, desired_position=0)
        s._attr_is_on = True
        s._command_target = 0
        s._command_threshold = 3

        s._on_cover_state_change(
            self._event(
                "open",
                current_position=80,
                old_state_value="closed",
                old_current_position=0,
            )
        )

        assert s._attr_is_on is False
        assert s._command_target is None
        s.async_write_ha_state.assert_called_once()

    def test_command_target_suppresses_without_old_state(self, mock_hass):
        """Quand old_state est absent, la détection de position fonctionne."""
        s = self._make_switch(mock_hass, desired_position=0)
        s._attr_is_on = True
        s._command_target = 0
        s._command_threshold = 3

        s._on_cover_state_change(self._event("0"))

        assert s._attr_is_on is True
        assert s._command_target is None
        s.async_write_ha_state.assert_not_called()

    def test_number_to_number_transit_suppressed(self, mock_hass):
        """Cover qui reporte directement des nombres (pas open/closed)."""
        s = self._make_switch(mock_hass, desired_position=0)
        s._attr_is_on = True
        s._command_target = 0
        s._command_threshold = 3

        s._on_cover_state_change(
            self._event(
                "30",
                old_state_value="50",
            )
        )

        assert s._attr_is_on is True
        assert s._command_target == 0
        s.async_write_ha_state.assert_not_called()

    def test_number_to_number_destination_clears(self, mock_hass):
        """Cover numérique : '30' → '0' avec target=0 → clear."""
        s = self._make_switch(mock_hass, desired_position=0)
        s._attr_is_on = True
        s._command_target = 0
        s._command_threshold = 3

        s._on_cover_state_change(
            self._event(
                "0",
                old_state_value="30",
            )
        )

        assert s._attr_is_on is True
        assert s._command_target is None
        s.async_write_ha_state.assert_not_called()

    # --- full flow regression tests ---

    def test_full_flow_close_then_manual_open_disables(self, mock_hass):
        """Sunny ferme → transit → destination → ouverture manuelle → auto-disable."""
        s = self._make_switch(mock_hass, desired_position=0)
        s._attr_is_on = True
        s._command_target = 0
        s._command_threshold = 3

        # Transit : même état, position intermédiaire
        s._on_cover_state_change(
            self._event(
                "open",
                current_position=7,
                old_state_value="open",
                old_current_position=15,
            )
        )
        assert s._attr_is_on is True
        assert s._command_target == 0

        # Destination : état change, position correspond
        s._on_cover_state_change(
            self._event(
                "closed",
                current_position=0,
                old_state_value="open",
                old_current_position=3,
            )
        )
        assert s._attr_is_on is True
        assert s._command_target is None

        # Intervention manuelle
        s.async_write_ha_state.reset_mock()
        s._on_cover_state_change(
            self._event(
                "open",
                current_position=50,
                old_state_value="closed",
                old_current_position=0,
            )
        )
        assert s._attr_is_on is False
        s.async_write_ha_state.assert_called_once()

    def test_full_flow_open_then_manual_close_disables(self, mock_hass):
        """Sunny ouvre → transit → destination → fermeture manuelle → auto-disable."""
        s = self._make_switch(mock_hass, desired_position=100)
        s._attr_is_on = True
        s._command_target = 100
        s._command_threshold = 3

        # Transit
        s._on_cover_state_change(
            self._event(
                "open",
                current_position=30,
                old_state_value="closed",
                old_current_position=0,
            )
        )
        assert s._attr_is_on is True
        assert s._command_target == 100

        # Destination
        s._on_cover_state_change(
            self._event(
                "open",
                current_position=100,
                old_state_value="open",
                old_current_position=97,
            )
        )
        assert s._attr_is_on is True
        assert s._command_target is None

        # Fermeture manuelle
        s.async_write_ha_state.reset_mock()
        s._on_cover_state_change(
            self._event(
                "open",
                current_position=30,
                old_state_value="open",
                old_current_position=100,
            )
        )
        assert s._attr_is_on is False
        s.async_write_ha_state.assert_called_once()

    def test_turn_off_during_transit_clears_target(self, mock_hass):
        """Turn off pendant le transit → _command_target est clear, détection armée."""
        s = self._make_switch(mock_hass, desired_position=0)
        s._attr_is_on = True
        s._command_target = 0
        s._command_threshold = 3

        s._on_cover_state_change(
            self._event(
                "open",
                current_position=7,
                old_state_value="open",
                old_current_position=15,
            )
        )
        assert s._command_target == 0

        # L'utilisateur désactive manuellement
        s._attr_is_on = False
        s._command_target = None

        # Changement d'état suivant
        s._on_cover_state_change(
            self._event(
                "closed",
                current_position=0,
                old_state_value="open",
                old_current_position=3,
            )
        )
        assert s._attr_is_on is False

    def test_transit_with_opening_closing_states(self, mock_hass):
        """Cover qui utilise les états 'opening'/'closing'."""
        s = self._make_switch(mock_hass, desired_position=100)
        s._attr_is_on = True
        s._command_target = 100
        s._command_threshold = 3

        s._on_cover_state_change(
            self._event(
                "opening",
                current_position=50,
                old_state_value="opening",
                old_current_position=30,
            )
        )
        assert s._attr_is_on is True
        assert s._command_target == 100

        s._on_cover_state_change(
            self._event(
                "open",
                current_position=100,
                old_state_value="opening",
                old_current_position=97,
            )
        )
        assert s._attr_is_on is True
        assert s._command_target is None

    def test_command_target_without_coordinator_data(self, mock_hass):
        """Quand les données coordinator sont vides, command_target supprime quand même."""
        s = self._make_switch(mock_hass, desired_position=0)
        s.coordinator.data = {}
        s._attr_is_on = True
        s._command_target = 0
        s._command_threshold = 3

        s._on_cover_state_change(self._event("25"))

        assert s._attr_is_on is True
        assert s._command_target == 0
        s.async_write_ha_state.assert_not_called()

    # --- manual detection ---

    def test_manual_change_disables(self, mock_hass):
        s = self._make_switch(mock_hass, desired_position=50)
        s._attr_is_on = True
        s._command_target = None

        s._on_cover_state_change(self._event("30"))

        assert s._attr_is_on is False
        s.async_write_ha_state.assert_called_once()

    def test_position_matches_desired_is_ignored(self, mock_hass):
        s = self._make_switch(mock_hass, desired_position=50)
        s._attr_is_on = True
        s._command_target = None

        s._on_cover_state_change(self._event("50"))

        assert s._attr_is_on is True
        s.async_write_ha_state.assert_not_called()

    def test_position_within_threshold_is_ignored(self, mock_hass):
        s = self._make_switch(mock_hass, desired_position=50)
        s._attr_is_on = True
        s._command_target = None

        s._on_cover_state_change(self._event("52"))

        assert s._attr_is_on is True
        s.async_write_ha_state.assert_not_called()

    def test_already_off_does_nothing(self, mock_hass):
        s = self._make_switch(mock_hass, desired_position=50)
        s._attr_is_on = False
        s._command_target = None

        s._on_cover_state_change(self._event("30"))

        assert s._attr_is_on is False
        s.async_write_ha_state.assert_not_called()

    def test_no_new_state_does_nothing(self, mock_hass):
        s = self._make_switch(mock_hass, desired_position=50)
        s._attr_is_on = True

        event = MagicMock()
        event.data = {}
        s._on_cover_state_change(event)

        assert s._attr_is_on is True
        s.async_write_ha_state.assert_not_called()

    def test_invalid_state_value_does_nothing(self, mock_hass):
        s = self._make_switch(mock_hass, desired_position=50)
        s._attr_is_on = True
        s._command_target = None

        s._on_cover_state_change(self._event("unavailable"))

        assert s._attr_is_on is True
        s.async_write_ha_state.assert_not_called()

    def test_no_coordinator_data_does_nothing(self, mock_hass):
        s = self._make_switch(mock_hass, desired_position=50)
        s.coordinator.data = {}
        s._attr_is_on = True
        s._command_target = None

        s._on_cover_state_change(self._event("30"))

        assert s._attr_is_on is True
        s.async_write_ha_state.assert_not_called()

    def test_desired_zero_position_change_disables(self, mock_hass):
        s = self._make_switch(mock_hass, desired_position=0)
        s._attr_is_on = True
        s._command_target = None

        s._on_cover_state_change(self._event("50"))

        assert s._attr_is_on is False
        s.async_write_ha_state.assert_called_once()

    def test_desired_100_position_change_disables(self, mock_hass):
        s = self._make_switch(mock_hass, desired_position=100)
        s._attr_is_on = True
        s._command_target = None

        s._on_cover_state_change(self._event("70"))

        assert s._attr_is_on is False
        s.async_write_ha_state.assert_called_once()

    def test_desired_zero_cover_at_zero_ignored(self, mock_hass):
        s = self._make_switch(mock_hass, desired_position=0)
        s._attr_is_on = True
        s._command_target = None

        s._on_cover_state_change(self._event("0"))

        assert s._attr_is_on is True
        s.async_write_ha_state.assert_not_called()

    def test_desired_100_cover_at_100_ignored(self, mock_hass):
        s = self._make_switch(mock_hass, desired_position=100)
        s._attr_is_on = True
        s._command_target = None

        s._on_cover_state_change(self._event("100"))

        assert s._attr_is_on is True
        s.async_write_ha_state.assert_not_called()

    def test_cover_with_position_in_attributes_disables(self, mock_hass):
        s = self._make_switch(mock_hass, desired_position=70)
        s._attr_is_on = True
        s._command_target = None

        s._on_cover_state_change(self._event("open", current_position=30))

        assert s._attr_is_on is False
        s.async_write_ha_state.assert_called_once()

    def test_cover_with_position_in_attributes_matches_desired(self, mock_hass):
        s = self._make_switch(mock_hass, desired_position=70)
        s._attr_is_on = True
        s._command_target = None

        s._on_cover_state_change(self._event("open", current_position=70))

        assert s._attr_is_on is True
        s.async_write_ha_state.assert_not_called()

    def test_cover_with_closed_state_and_position_in_attributes(self, mock_hass):
        s = self._make_switch(mock_hass, desired_position=0)
        s._attr_is_on = True
        s._command_target = None

        s._on_cover_state_change(self._event("closed", current_position=0))

        assert s._attr_is_on is True
        s.async_write_ha_state.assert_not_called()

    # --- full flow: command target → clear → manual detection ---

    def test_after_target_cleared_manual_change_disables(self, mock_hass):
        s = self._make_switch(mock_hass, desired_position=0)
        s._attr_is_on = True
        s._command_target = 0
        s._command_threshold = 3

        s._on_cover_state_change(self._event("0"))
        assert s._command_target is None

        s.async_write_ha_state.reset_mock()
        s._on_cover_state_change(self._event("50"))

        assert s._attr_is_on is False
        s.async_write_ha_state.assert_called_once()

    # --- intervention manuelle : éloignement / expiration / arrêt ---

    def test_divergence_during_transit_disables(self, mock_hass):
        """Le cover s'éloigne de la cible auto → intervention manuelle → auto off."""
        s = self._make_switch(mock_hass, desired_position=0)
        s._attr_is_on = True
        s._command_target = 0
        s._command_threshold = 3

        s._on_cover_state_change(
            self._event(
                "open",
                current_position=80,
                old_state_value="open",
                old_current_position=30,
            )
        )

        assert s._attr_is_on is False
        assert s._command_target is None
        s.async_write_ha_state.assert_called_once()

    def test_converging_transit_stays_suppressed(self, mock_hass):
        """Position qui se rapproche de la cible auto → toujours supprimé."""
        s = self._make_switch(mock_hass, desired_position=0)
        s._attr_is_on = True
        s._command_target = 0
        s._command_threshold = 3

        s._on_cover_state_change(
            self._event(
                "open",
                current_position=20,
                old_state_value="open",
                old_current_position=60,
            )
        )

        assert s._attr_is_on is True
        assert s._command_target == 0
        s.async_write_ha_state.assert_not_called()

    def test_expired_command_disables(self, mock_hass):
        """Commande auto expirée sans atteinte de la cible → intervention manuelle."""
        s = self._make_switch(mock_hass, desired_position=50)
        s._attr_is_on = True
        s._command_target = 50
        s._command_threshold = 3
        s._command_expires_at = 1.0

        with patch("sunny.switch.time.monotonic", return_value=2.0):
            s._on_cover_state_change(
                self._event(
                    "60",
                    old_state_value="70",
                )
            )

        assert s._attr_is_on is False
        assert s._command_target is None
        s.async_write_ha_state.assert_called_once()

    def test_expired_command_at_desired_stays_on(self, mock_hass):
        """Commande expirée mais le cover a atteint la cible → pas de désactivation."""
        s = self._make_switch(mock_hass, desired_position=50)
        s._attr_is_on = True
        s._command_target = 50
        s._command_threshold = 3
        s._command_expires_at = 1.0

        with patch("sunny.switch.time.monotonic", return_value=2.0):
            s._on_cover_state_change(
                self._event(
                    "50",
                    old_state_value="60",
                )
            )

        assert s._attr_is_on is True
        s.async_write_ha_state.assert_not_called()

    def test_settle_at_wrong_position_disables(self, mock_hass):
        """Arrêt (moving→open) sur une position loin de la cible → manuel → off."""
        s = self._make_switch(mock_hass, desired_position=0)
        s._attr_is_on = True
        s._command_target = 0
        s._command_threshold = 3

        s._on_cover_state_change(
            self._event(
                "open",
                current_position=60,
                old_state_value="moving",
                old_current_position=70,
            )
        )

        assert s._attr_is_on is False
        assert s._command_target is None
        s.async_write_ha_state.assert_called_once()

    def test_settle_at_desired_stays_on(self, mock_hass):
        """Arrêt (moving→closed) sur la position désirée → pilotage auto maintenu."""
        s = self._make_switch(mock_hass, desired_position=0)
        s._attr_is_on = True
        s._command_target = 0
        s._command_threshold = 3

        s._on_cover_state_change(
            self._event(
                "closed",
                current_position=0,
                old_state_value="moving",
                old_current_position=5,
            )
        )

        assert s._attr_is_on is True
        assert s._command_target is None
        s.async_write_ha_state.assert_not_called()

    # --- régression : settle après arrivée (snapshot desired périmé) ---

    def test_settle_after_arrival_does_not_disable(self, mock_hass):
        """Arrivée à la cible auto puis event de settle : le snapshot
        desired_position peut être périmé (lux_target) → pas de désactivation."""
        s = self._make_switch(mock_hass, desired_position=95)
        s._attr_is_on = True
        s._command_target = 90
        s._command_threshold = 3

        # Arrivée : position à la cible → command_target clear
        s._on_cover_state_change(
            self._event(
                "opening",
                current_position=90,
                old_state_value="opening",
                old_current_position=95,
            )
        )
        assert s._command_target is None

        # Settle : opening→open, position inchangée
        s._on_cover_state_change(
            self._event(
                "open",
                current_position=90,
                old_state_value="opening",
                old_current_position=90,
            )
        )

        assert s._attr_is_on is True
        s.async_write_ha_state.assert_not_called()

    def test_manual_move_after_arrival_still_disables(self, mock_hass):
        """Après l'arrivée, une vraie intervention manuelle désactive toujours."""
        s = self._make_switch(mock_hass, desired_position=95)
        s._attr_is_on = True
        s._command_target = 90
        s._command_threshold = 3

        s._on_cover_state_change(
            self._event(
                "opening",
                current_position=90,
                old_state_value="opening",
                old_current_position=95,
            )
        )
        assert s._command_target is None

        s._on_cover_state_change(
            self._event(
                "open",
                current_position=50,
                old_state_value="open",
                old_current_position=90,
            )
        )

        assert s._attr_is_on is False
        s.async_write_ha_state.assert_called_once()


# ---------------------------------------------------------------------------
# Tests CommandWasOverridden
# ---------------------------------------------------------------------------


class TestCommandWasOverridden:
    """Tests unitaires pour _command_was_overridden."""

    def _make_switch(self, mock_hass):
        coord = MagicMock()
        coord.entry = MagicMock()
        coord.entry.options = {}
        coord.entry.entry_id = "test_entry"
        s = switch_module.SunnyAutoControlSwitch(
            coord,
            "Test",
            0,
            "test_id",
            "cover.test_shutter",
            MagicMock(),
        )
        s.hass = mock_hass
        return s

    def test_cover_at_desired_not_overridden(self, mock_hass):
        s = self._make_switch(mock_hass)
        s.hass.states.get.return_value = _mock_state("50")
        assert s._command_was_overridden(50, 3, "cover.x") is False

    def test_cover_far_from_desired_overridden(self, mock_hass):
        s = self._make_switch(mock_hass)
        s.hass.states.get.return_value = _mock_state("80")
        assert s._command_was_overridden(50, 3, "cover.x") is True

    def test_cover_within_threshold_not_overridden(self, mock_hass):
        s = self._make_switch(mock_hass)
        s.hass.states.get.return_value = _mock_state("52")
        assert s._command_was_overridden(50, 3, "cover.x") is False

    def test_unavailable_not_overridden(self, mock_hass):
        s = self._make_switch(mock_hass)
        s.hass.states.get.return_value = _mock_state("unavailable")
        assert s._command_was_overridden(50, 3, "cover.x") is False

    def test_no_state_not_overridden(self, mock_hass):
        s = self._make_switch(mock_hass)
        s.hass.states.get.return_value = None
        assert s._command_was_overridden(50, 3, "cover.x") is False


# ---------------------------------------------------------------------------
# Tests SettleTransition
# ---------------------------------------------------------------------------


class TestSettleTransition:
    """Tests unitaires pour _is_settle_transition."""

    def test_moving_to_open_true(self):
        assert (
            switch_module.SunnyAutoControlSwitch._is_settle_transition(
                _mock_state("moving"), _mock_state("open")
            )
            is True
        )

    def test_opening_to_open_true(self):
        assert (
            switch_module.SunnyAutoControlSwitch._is_settle_transition(
                _mock_state("opening"), _mock_state("open")
            )
            is True
        )

    def test_closing_to_closed_true(self):
        assert (
            switch_module.SunnyAutoControlSwitch._is_settle_transition(
                _mock_state("closing"), _mock_state("closed")
            )
            is True
        )

    def test_open_to_closed_false(self):
        assert (
            switch_module.SunnyAutoControlSwitch._is_settle_transition(
                _mock_state("open"), _mock_state("closed")
            )
            is False
        )

    def test_open_to_open_false(self):
        assert (
            switch_module.SunnyAutoControlSwitch._is_settle_transition(
                _mock_state("open"), _mock_state("open")
            )
            is False
        )

    def test_none_state_false(self):
        assert (
            switch_module.SunnyAutoControlSwitch._is_settle_transition(None, _mock_state("open"))
            is False
        )

    def test_numeric_states_false(self):
        assert (
            switch_module.SunnyAutoControlSwitch._is_settle_transition(
                _mock_state("70"), _mock_state("60")
            )
            is False
        )


# ---------------------------------------------------------------------------
# Tests ResolvePosition
# ---------------------------------------------------------------------------


class TestResolvePosition:
    """Tests unitaires pour _resolve_position."""

    def test_from_state_value(self):
        state = _mock_state("50")
        result = switch_module.SunnyAutoControlSwitch._resolve_position(state)
        assert result == 50

    def test_from_attribute(self):
        state = _mock_state("open", current_position=75)
        result = switch_module.SunnyAutoControlSwitch._resolve_position(state)
        assert result == 75

    def test_attribute_takes_priority(self):
        state = _mock_state("100", current_position=30)
        result = switch_module.SunnyAutoControlSwitch._resolve_position(state)
        assert result == 30

    def test_closed_state(self):
        state = _mock_state("closed", current_position=0)
        result = switch_module.SunnyAutoControlSwitch._resolve_position(state)
        assert result == 0

    def test_unavailable_returns_none(self):
        state = _mock_state("unavailable")
        result = switch_module.SunnyAutoControlSwitch._resolve_position(state)
        assert result is None

    def test_no_position_anywhere_returns_none(self):
        state = _mock_state("open")
        result = switch_module.SunnyAutoControlSwitch._resolve_position(state)
        assert result is None


# ---------------------------------------------------------------------------
# Régression : cible publiée de façon optimiste avant le mouvement
# ---------------------------------------------------------------------------


class TestOptimisticTargetReport:
    """MQTT/Zigbee2MQTT publie current_position=cible dès la commande.

    Le premier événement physique (position réelle de départ) ne doit pas
    être pris pour une intervention manuelle.
    """

    def _make_switch(self, mock_hass, desired_position=100, threshold=8):
        coord = MagicMock()
        coord.entry = MagicMock()
        coord.entry.options = {"position_threshold": threshold}
        coord.entry.entry_id = "test_entry"
        coord.data = {
            "cover.volet_cuisine": {
                "desired_position": desired_position,
                "cover_entity": "cover.volet_cuisine",
            },
        }
        s = switch_module.SunnyAutoControlSwitch(
            coord,
            "Volet cuisine",
            0,
            "cover.volet_cuisine",
            "cover.volet_cuisine",
            MagicMock(),
        )
        s.hass = mock_hass
        s.async_write_ha_state = MagicMock()
        s._attr_is_on = True
        return s

    def _event(self, sv, pos, old_sv, old_pos):
        event = MagicMock()
        event.data = {
            "new_state": _mock_state(sv, pos),
            "old_state": _mock_state(old_sv, old_pos),
        }
        return event

    def test_optimistic_target_is_not_an_arrival(self, mock_hass):
        s = self._make_switch(mock_hass)
        mock_hass.states.get.return_value = _mock_state("closed", 0)
        s._set_command_target(100, 8)

        # cible publiée avant tout déplacement
        s._on_cover_state_change(self._event("closed", 100, "closed", 0))
        assert s._command_target == 100
        assert s._attr_is_on is True

        # premier mouvement physique
        s._on_cover_state_change(self._event("open", 4, "closed", 100))
        assert s._command_target == 100
        assert s._attr_is_on is True

        # arrivée réelle
        s._on_cover_state_change(self._event("open", 100, "open", 96))
        assert s._command_target is None
        assert s._attr_is_on is True

    def test_optimistic_target_close(self, mock_hass):
        s = self._make_switch(mock_hass, desired_position=0)
        mock_hass.states.get.return_value = _mock_state("open", 100)
        s._set_command_target(0, 8)

        s._on_cover_state_change(self._event("open", 0, "open", 100))
        assert s._command_target == 0
        assert s._attr_is_on is True

        s._on_cover_state_change(self._event("open", 96, "open", 0))
        assert s._command_target == 0
        assert s._attr_is_on is True

        s._on_cover_state_change(self._event("closed", 0, "open", 4))
        assert s._command_target is None
        assert s._attr_is_on is True

    def test_manual_after_arrival_still_disables(self, mock_hass):
        s = self._make_switch(mock_hass)
        mock_hass.states.get.return_value = _mock_state("closed", 0)
        s._set_command_target(100, 8)
        s._on_cover_state_change(self._event("open", 4, "closed", 0))
        s._on_cover_state_change(self._event("open", 50, "open", 46))
        s._on_cover_state_change(self._event("open", 100, "open", 96))
        assert s._command_target is None
        assert s._attr_is_on is True

        s._on_cover_state_change(self._event("open", 40, "open", 100))
        assert s._attr_is_on is False
