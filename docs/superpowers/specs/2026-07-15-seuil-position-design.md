# Position tolerance threshold

**Date**: 2026-07-15
**Status**: spec

## Goal

Avoid sending `set_cover_position` commands to the blind when the desired position has changed very little (e.g. 1%). This reduces useless micro-adjustments and noise on the Zigbee/ZWave network.

A global threshold (configurable, 3% by default) defines the minimum change required before a movement is ordered. Two additional rules complete the behavior.

## Rules

1. **Always apply 0 or 100** — extreme positions (closed/open) take priority, whatever the threshold.
2. **Never send if `new == current`** — if the cover is already at the desired position, no command.
3. **Apply only if `abs(new - current) >= threshold`** — otherwise, ignore (outside cases 1 and 2).

The `current` position is read from the cover's actual state (`hass.states.get(cover_entity)`), not from an internal state. This guarantees robustness after an HA restart or a manual move.

## Modified files

### `const.py`
- `CONF_POSITION_THRESHOLD = "position_threshold"`
- `DEFAULT_POSITION_THRESHOLD = 3`

### `switch.py` — business logic

Addition of the method `_should_apply(self, new, threshold, cover_entity) -> bool`:

```python
def _should_apply(self, new: int, threshold: int, cover_entity: str) -> bool:
    state = self.hass.states.get(cover_entity)
    if state is None or state.state in ("unavailable", "unknown"):
        return True
    try:
        current = int(float(state.state))
    except (ValueError, TypeError):
        return True
    if new == current:
        return False
    if new in (0, 100):
        return True
    return abs(new - current) >= threshold
```

Change in `_handle_coordinator_update`: read the threshold from `self.coordinator.entry.options`, call `_should_apply` before sending the command.

`async_turn_on`: same `_should_apply` logic (no bypass, read the actual state).

### `config_flow.py`

In `SunnyOptionsFlow`:
- New action `"position_threshold"` in `async_step_init`
- New step `async_step_position_threshold`: `NumberSelector` min=0, max=20, step=1, `BOX` mode, default value = current value in `entry.options` or 3

### `strings.json`

Addition of the action `"position_threshold": "Changer le seuil de position"` and of the step:
```json
"position_threshold": {
    "title": "Seuil de tolérance de position",
    "data": {
        "position_threshold": "Seuil minimum de changement (%)"
    }
}
```

### `tests/test_switch.py` (new)

Unit tests of `_should_apply` with a mock of `hass.states.get`.

| Case | current | new | threshold | result | rule |
|-----|---------|-----|-----------|----------|-------|
| `None` state | `None` | 50 | 3 | `True` | fallback |
| `unavailable` | `"unavailable"` | 50 | 3 | `True` | fallback |
| `unknown` | `"unknown"` | 50 | 3 | `True` | fallback |
| Invalid position | `"closed"` | 50 | 3 | `True` | fallback |
| Same position | 50 | 50 | 3 | `False` | rule 2 |
| Towards 0 | 50 | 0 | 3 | `True` | rule 1 |
| Towards 100 | 50 | 100 | 3 | `True` | rule 1 |
| From 0 to 0 | 0 | 0 | 3 | `False` | rule 2 |
| Change >= threshold | 50 | 54 | 3 | `True` | rule 3 |
| Change < threshold | 50 | 52 | 3 | `False` | rule 3 |
| Threshold disabled (0) | 50 | 51 | 0 | `True` | rule 3 |

## Not impacted

- `coordinator.py` — unchanged, keeps computing `desired_position` normally
- `sensor.py` — the `position` sensor keeps displaying the computed desired position, even if it is not applied
- `strategies.py`, `solar_math.py` — unchanged
- `select.py` — unchanged
- `__init__.py` — unchanged
- `simulateur_ensoleillement_fenetre.html` — not concerned
