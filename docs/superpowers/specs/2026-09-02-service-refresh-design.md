# Design — `sunny.refresh` service instead of polling

**Date:** 2026-09-02

## Context

`SunnyCoordinator` (DataUpdateCoordinator) recomputes the sunlight every
`refresh_interval` minutes (default 5). The user wants to drive the
refresh with a native HA automation: the integration exposes a `sunny.refresh`
service and no longer polls at all.

## Decisions

- **Service only**: `update_interval=None`. The data is computed on the
  first refresh (setup) then only when `sunny.refresh` is called.
- **Removal of the `refresh_interval` option**: field removed from the config flow,
  constants deleted. Existing stored options keep a
  residual `refresh_interval`, ignored — no migration.
- `async_refresh()` (immediate execution) rather than `async_request_refresh()`
  (debounce ~30 s) for a deterministic behavior on the automation side.

## Implementation

- `coordinator.py`: `update_interval=None`, removal of the references to
  `DEFAULT_REFRESH_INTERVAL`.
- `services.py`: `SERVICE_REFRESH = "refresh"`, field-less handler that calls
  `async_refresh()` on all the coordinators of `hass.data[DOMAIN]` (supports
  multiple entries), registered in `async_register_services`.
- `services.yaml`: `refresh` entry without fields (texts in French).
- `config_flow.py`: removal of `async_step_refresh`, of the `refresh` action
  from the OptionsFlow menu, and of `CONF_REFRESH_INTERVAL` in the ConfigFlow.
- `strings.json`: removal of the `refresh` step and of the selector option.
- `const.py`: removal of `CONF_REFRESH_INTERVAL` and
  `DEFAULT_REFRESH_INTERVAL`.

## Tests

- `test_services.py`: service registered; the call triggers `async_refresh()`
  on all the coordinators; no crash without entry.
- `test_coordinator.py`: `update_interval is None`.

## Out of scope

- HTML simulator and `solar_math.py` not affected.
- No migration of the stored options.
