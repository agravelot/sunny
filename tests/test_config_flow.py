"""Unit tests for the Sunny config flow validation."""

import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

SRC = Path(__file__).resolve().parent.parent / "custom_components" / "sunny"
sys.path.insert(0, str(SRC.parent))


# ---------------------------------------------------------------------------
# Mocks of the Home Assistant modules (config_flow import only)
# ---------------------------------------------------------------------------


class _MockConfigFlow:
    def __init_subclass__(cls, **kwargs):
        pass


class _MockOptionsFlow:
    pass


class _MockDataUpdateCoordinator:
    # coordinator.py declares DataUpdateCoordinator[dict[str, Any]]: the mock
    # must support subscription.
    __class_getitem__ = classmethod(lambda cls, item: cls)


def _setup_ha_mocks():
    ha_core = MagicMock()
    ha_core.HomeAssistant = MagicMock
    ha_core.callback = lambda f: f

    ha_config_entries = MagicMock()
    ha_config_entries.ConfigFlow = _MockConfigFlow
    ha_config_entries.OptionsFlow = _MockOptionsFlow
    ha_config_entries.OptionsFlowWithReload = _MockOptionsFlow

    ha_entity_registry = MagicMock()
    ha_device_registry = MagicMock()

    ha_update_coordinator = MagicMock()
    ha_update_coordinator.DataUpdateCoordinator = _MockDataUpdateCoordinator
    ha_update_coordinator.CoordinatorEntity = MagicMock
    ha_update_coordinator.UpdateFailed = type("UpdateFailed", (Exception,), {})

    ha_helpers = MagicMock()
    ha_helpers.entity_registry = ha_entity_registry
    ha_helpers.device_registry = ha_device_registry
    ha_helpers.update_coordinator = ha_update_coordinator

    ha_selector = MagicMock()
    ha_selector.AreaSelector = MagicMock
    ha_selector.AreaSelectorConfig = MagicMock
    ha_selector.EntitySelector = MagicMock
    ha_selector.EntitySelectorConfig = MagicMock
    ha_selector.NumberSelector = MagicMock
    ha_selector.NumberSelectorConfig = MagicMock
    ha_selector.NumberSelectorMode = MagicMock

    ha = MagicMock()
    ha.helpers = ha_helpers
    ha.core = ha_core
    ha.config_entries = ha_config_entries

    sys.modules["homeassistant"] = ha
    sys.modules["homeassistant.core"] = ha_core
    sys.modules["homeassistant.config_entries"] = ha_config_entries
    sys.modules["homeassistant.helpers"] = ha_helpers
    sys.modules["homeassistant.helpers.entity_registry"] = ha_entity_registry
    sys.modules["homeassistant.helpers.device_registry"] = ha_device_registry
    sys.modules["homeassistant.helpers.selector"] = ha_selector
    sys.modules["homeassistant.helpers.update_coordinator"] = ha_update_coordinator

    sys.modules["voluptuous"] = MagicMock()


_setup_ha_mocks()

from sunny import config_flow as cfg  # noqa: E402

# ---------------------------------------------------------------------------
# Tests _is_window_name_duplicate
# ---------------------------------------------------------------------------


class TestIsWindowNameDuplicate:
    """Regression: the comparison must be case- and whitespace-insensitive,
    otherwise "Salon" and "salon" coexist and the coordinator data
    overwrite each other."""

    def test_exact_duplicate(self):
        windows = [{"name": "salon"}, {"name": "cuisine"}]
        assert cfg._is_window_name_duplicate(windows, "salon") is True

    def test_case_insensitive(self):
        windows = [{"name": "Salon"}]
        assert cfg._is_window_name_duplicate(windows, "salon") is True

    def test_whitespace_insensitive(self):
        windows = [{"name": "salon"}]
        assert cfg._is_window_name_duplicate(windows, " salon ") is True

    def test_case_and_whitespace(self):
        windows = [{"name": "Grand Salon"}]
        assert cfg._is_window_name_duplicate(windows, "GRAND salon ") is True

    def test_different_names(self):
        windows = [{"name": "salon"}]
        assert cfg._is_window_name_duplicate(windows, "cuisine") is False

    def test_exclude_idx(self):
        windows = [{"name": "salon"}, {"name": "cuisine"}]
        assert cfg._is_window_name_duplicate(windows, "salon", exclude_idx=0) is False
        assert cfg._is_window_name_duplicate(windows, "salon", exclude_idx=1) is True

    def test_empty_windows(self):
        assert cfg._is_window_name_duplicate([], "salon") is False


# ---------------------------------------------------------------------------
# Tests _is_cover_entity_duplicate
# ---------------------------------------------------------------------------


class TestIsCoverEntityDuplicate:
    """Regression: two windows must not share the same cover.

    The coordinator indexes by cover_entity (_window_key): a duplicate
    silently overwrites the other window's data."""

    def test_exact_duplicate(self):
        windows = [{"cover_entity": "cover.salon"}, {"cover_entity": "cover.cuisine"}]
        assert cfg._is_cover_entity_duplicate(windows, "cover.salon") is True

    def test_different_cover(self):
        windows = [{"cover_entity": "cover.salon"}]
        assert cfg._is_cover_entity_duplicate(windows, "cover.cuisine") is False

    def test_empty_cover_never_duplicate(self):
        windows = [{"cover_entity": ""}, {"cover_entity": ""}]
        assert cfg._is_cover_entity_duplicate(windows, "") is False

    def test_exclude_idx(self):
        windows = [{"cover_entity": "cover.a"}, {"cover_entity": "cover.b"}]
        assert cfg._is_cover_entity_duplicate(windows, "cover.a", exclude_idx=0) is False
        assert cfg._is_cover_entity_duplicate(windows, "cover.a", exclude_idx=1) is True

    def test_empty_windows(self):
        assert cfg._is_cover_entity_duplicate([], "cover.a") is False


# ---------------------------------------------------------------------------
# Tests SunnyOptionsFlow.__init__ (deep copy of the options)
# ---------------------------------------------------------------------------


class TestOptionsFlowDeepCopy:
    """Regression: the flow must deep-copy entry.options.

    A shallow copy shares the 'windows' list and its nested dicts with
    entry.options. Mutations in the flow then modify the original object,
    HA detects no change and writes nothing (silent loss of window
    additions/edits/deletions)."""

    def test_windows_list_is_independent(self):
        config_entry = MagicMock()
        config_entry.entry_id = "test_entry"
        config_entry.options = {"windows": [{"name": "Salon"}]}

        flow = cfg.SunnyOptionsFlow(config_entry)

        # Guard: without a real OptionsFlowWithReload base, cfg.SunnyOptionsFlow
        # would be a MagicMock and the test would verify nothing.
        assert type(flow) is cfg.SunnyOptionsFlow
        assert flow.data["windows"] is not config_entry.options["windows"]
        assert flow.data["windows"][0] is not config_entry.options["windows"][0]

    def test_mutation_does_not_leak_to_entry_options(self):
        config_entry = MagicMock()
        config_entry.entry_id = "test_entry"
        config_entry.options = {"windows": [{"name": "Salon"}]}

        flow = cfg.SunnyOptionsFlow(config_entry)
        flow.data["windows"][0]["name"] = "Cuisine"
        flow.data["windows"].append({"name": "Bureau"})

        assert config_entry.options["windows"] == [{"name": "Salon"}]


# ---------------------------------------------------------------------------
# Regression: stale window index in async_step_edit_window
# ---------------------------------------------------------------------------


def _make_options_flow(windows: list[dict]) -> cfg.SunnyOptionsFlow:
    config_entry = MagicMock()
    config_entry.entry_id = "test_entry"
    config_entry.options = {"windows": windows}
    flow = cfg.SunnyOptionsFlow(config_entry)
    flow.async_show_form = MagicMock(return_value={"type": "form"})
    return flow


class TestEditWindowStaleIndex:
    """Regression: if the edited window disappears between two steps (stale
    index), the flow must abandon the edit and return to the start page
    instead of crashing on an out-of-range index or reinventing the window."""

    @pytest.mark.asyncio
    async def test_stale_index_on_submit_returns_to_init(self):
        windows = [{"name": "Salon", "cover_entity": "cover.salon"}]
        flow = _make_options_flow(windows)
        flow._editing = 5  # stale index (window removed between steps)

        result = await flow.async_step_edit_window({"name": "Salon", "cover_entity": "cover.salon"})

        assert result == {"type": "form"}
        assert flow.async_show_form.call_args.kwargs["step_id"] == "init"
        assert flow._editing is None
        # No window reinvented or modified.
        assert flow.data["windows"] == windows

    @pytest.mark.asyncio
    async def test_none_index_on_submit_returns_to_init(self):
        windows = [{"name": "Salon", "cover_entity": "cover.salon"}]
        flow = _make_options_flow(windows)
        flow._editing = None

        result = await flow.async_step_edit_window({"name": "Salon", "cover_entity": "cover.salon"})

        assert result == {"type": "form"}
        assert flow.async_show_form.call_args.kwargs["step_id"] == "init"
        assert flow.data["windows"] == windows

    @pytest.mark.asyncio
    async def test_stale_index_on_display_returns_to_init(self):
        windows = [{"name": "Salon", "cover_entity": "cover.salon"}]
        flow = _make_options_flow(windows)
        flow._editing = 3

        result = await flow.async_step_edit_window()

        assert result == {"type": "form"}
        assert flow.async_show_form.call_args.kwargs["step_id"] == "init"

    @pytest.mark.asyncio
    async def test_valid_index_merges_preserving_id_and_obstacles(self):
        """A valid index merges without clearing 'id' or 'obstacles'."""
        windows = [
            {
                "name": "Salon",
                "cover_entity": "cover.salon",
                "id": "cover.salon",
                "obstacles": [{"x1": 1.0, "y1": 2.0, "z1": 0.0, "x2": 3.0, "y2": 4.0, "z2": 1.0}],
            }
        ]
        flow = _make_options_flow(windows)
        flow._editing = 0

        result = await flow.async_step_edit_window(
            {"name": "Salon", "cover_entity": "cover.salon", "orientation": 180.0}
        )

        assert result == {"type": "form"}
        win = flow.data["windows"][0]
        assert win["orientation"] == 180.0
        assert win["id"] == "cover.salon"
        assert win["obstacles"] == windows[0]["obstacles"]


class _NotLoadedEntry:
    """Entry never loaded: no runtime_data attribute."""

    entry_id = "test_entry"
    options = {"windows": []}
    data: dict = {}


class TestWeatherStep:
    """weather_entity/cloud_factor are entry data, not options."""

    @pytest.mark.asyncio
    async def test_submit_writes_entry_data_and_refreshes(self):
        flow = _make_options_flow([])
        flow.hass = MagicMock()
        flow.entry.data = {}
        coordinator = MagicMock()
        coordinator.async_request_refresh = AsyncMock()
        flow.entry.runtime_data = coordinator

        result = await flow.async_step_weather(
            {cfg.CONF_WEATHER_ENTITY: "weather.home", cfg.CONF_CLOUD_FACTOR: 40}
        )

        assert result == {"type": "form"}
        assert flow.async_show_form.call_args.kwargs["step_id"] == "init"
        call = flow.hass.config_entries.async_update_entry.call_args
        assert call.args[0] is flow.entry
        assert call.kwargs["data"] == {
            cfg.CONF_WEATHER_ENTITY: "weather.home",
            cfg.CONF_CLOUD_FACTOR: 40,
        }
        coordinator.async_request_refresh.assert_awaited_once()
        # Weather settings do not go into the options.
        assert cfg.CONF_WEATHER_ENTITY not in flow.entry.options

    @pytest.mark.asyncio
    async def test_submit_on_not_loaded_entry_does_not_crash(self):
        flow = _make_options_flow([])
        flow.hass = MagicMock()
        flow.entry = _NotLoadedEntry()

        result = await flow.async_step_weather({cfg.CONF_CLOUD_FACTOR: 30})

        assert result == {"type": "form"}
        assert flow.async_show_form.call_args.kwargs["step_id"] == "init"
        flow.hass.config_entries.async_update_entry.assert_called_once()
