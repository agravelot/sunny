# Min/max bounds of the desired position per blind

## Context

The user wants to be able to bound the desired position computed by the control
strategy between a minimum and a maximum, adjustable at runtime and persisted.

## Architecture

### New constants (`const.py`)

- `CONF_MIN_POSITION = "min_position"` — key in the window config
- `CONF_MAX_POSITION = "max_position"` — key in the window config
- `DEFAULT_MIN_POSITION = 0`
- `DEFAULT_MAX_POSITION = 100`

### Clamping in the coordinator (`coordinator.py`)

In `_async_update_data`, after the strategy has computed `desired_position`:

```python
min_pos = int(win.get("min_position", 0))
max_pos = int(win.get("max_position", 100))
data["desired_position"] = max(min_pos, min(max_pos, data["desired_position"]))
```

If the bounds are not yet defined in the config, the behavior is unchanged (0-100).

### New `number` platform (`number.py`)

Two `number` entities per blind:

| Entity | Min value | Max value | Default | Step |
|--------|-----------|-----------|---------|------|
| `{store} Position min` | 0 | 100 | 0 | 1 |
| `{store} Position max` | 0 | 100 | 100 | 1 |

- Use `NumberSelectorMode.BOX`
- Use `RestoreEntity` to restore the state after recreation
- `native_value` reads the value from `entry.options.windows[N]`
- `async_set_value()`:
  1. Validate that min < max and max > min relative to the other bound
  2. Write to `entry.options.windows[N]`
  3. Persist via `hass.config_entries.async_update_entry` (same pattern as `select.py`)
  4. Refresh the coordinator
- `unique_id`: `{entry_id}_{window_id}_{window_name}_min_position` / `_max_position`

### New `button` platform (`button.py`)

One `button` entity per blind: `{store} Réinitialiser bornes`

- `async_press()`: calls `number.set_value` on both number entities with 0 and 100
- `unique_id`: `{entry_id}_{window_id}_{window_name}_reset_bounds`
- No `RestoreEntity` (stateless)

### Platform registration (`__init__.py`)

```python
PLATFORMS = ["sensor", "select", "switch", "number", "button"]
```

No change needed in `manifest.json` (native HA platforms have no explicit dependency).

### Cleanup (`config_flow.py`)

Add `number` and `button` to `_cleanup_window_entities` to remove orphan entities when a window is deleted.

### Translations (`strings.json`)

No change needed — the entity names are defined in the code.

## Tests

### `tests/test_number.py`

- `test_min_position_creation` — checks name, unique_id, min/max/step
- `test_max_position_creation` — same for max
- `test_default_values_no_config` — if absent from options, native_value = 0 for min, 100 for max
- `test_values_from_options` — native_value reads from entry.options
- `test_set_value_min` — write and persistence
- `test_set_value_max` — same
- `test_min_cannot_exceed_max` — async_set_value refuses if min >= max
- `test_max_cannot_be_below_min` — async_set_value refuses if max <= min

### `tests/test_button.py`

- `test_press_resets_bounds` — calls number.set_value(0) and number.set_value(100)
- `test_unique_id`
- `test_entity_name`

### Existing tests

- `test_switch.py`: no change (clamping is transparent on the switch side)
- `test_strategies.py`: no change
- `test_coordinator.py`: (no existing coordinator test, no new file created)

## Modified files

| File | Change |
|------|--------|
| `custom_components/sunny/const.py` | +3 constants |
| `custom_components/sunny/coordinator.py` | +4 clamping lines |
| `custom_components/sunny/__init__.py` | +2 platforms |
| `custom_components/sunny/config_flow.py` | +2 domains in cleanup |


## Created files

| File | Description |
|------|-------------|
| `custom_components/sunny/number.py` | number platform (2 entities / blind) |
| `custom_components/sunny/button.py` | button platform (1 entity / blind) |
| `tests/test_number.py` | number unit tests |
| `tests/test_button.py` | button unit tests |
