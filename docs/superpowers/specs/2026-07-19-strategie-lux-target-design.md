# `lux_target` strategy — regulation from an indoor lux sensor

## Goal

New control strategy that maintains a target indoor brightness level by adjusting the blind position in steps, based on one or more lux sensors placed in the room.

## Motivation

The existing strategies are purely geometric (sun position, shadows). A real lux sensor in the room makes it possible to account for diffuse light, clouds, and the actual effect of the blinds — things the solar model does not capture.

## Architecture

**Stateless** strategy — no internal state, all the orchestration logic (sensor reading, freshness, application) lives in the coordinator. The strategy only computes the target position from the supplied data.

```
Coordinator
  ├── Sensor resolution (explicit > HA area)
  ├── Freshness check (sensor.last_updated > cover.last_changed)
  ├── Aggregation (average of the fresh sensors)
  ├── Call LuxTargetStrategy.compute_position(data)
  └── Switch applies the position
```

## Per-window configuration

Addition of the following fields in the window options:

| Field | Type | Default | Description |
|-------|------|--------|-------------|
| `lux_sensors` | `list[str]` | `[]` | List of entity_ids of illuminance sensors |
| `lux_area_id` | `str` | `None` | HA area ID for automatic discovery |
| `lux_high` | `float` | `5000` | High threshold (lx) — above → we close |
| `lux_low` | `float` | `3000` | Low threshold (lx) — below → we open |
| `lux_step` | `int` | `10` | Adjustment step (%) |

### Sensor resolution

1. If `lux_sensors` is non-empty → that list is used explicitly
2. Otherwise, if `lux_area_id` is defined → discovery via `entity_registry`: all `sensor` entities with `device_class == "illuminance"` in that area
3. If no sensor is found → **WARNING**, position unchanged

## Regulation logic

```
For each coordinator cycle (window with strategy == "lux_target"):

1. Resolve the sensor list
2. Read last_updated of each sensor
3. Read last_changed of the cover
4. If ALL sensors are older than the cover's last movement:
   → LOG stale sensors, position unchanged
5. If at least ONE sensor is more recent than the movement:
   → Aggregate the values of the fresh sensors (average)
   → Call LuxTargetStrategy.compute_position()
6. If lux > lux_high  → position = max(0, current - lux_step)
   If lux < lux_low   → position = min(100, current + lux_step)
   Otherwise          → position unchanged (dead band)
```

### Hysteresis

The dead band between `lux_low` and `lux_high` prevents oscillations. Once the position enters this band, it stays there as long as the lux does not cross the thresholds.

## Logging

| Level | Event |
|--------|-----------|
| `DEBUG` | Sensors discovered/resolved, values read per sensor, aggregation |
| `INFO` | Position change decided (old → new, measured lux) |
| `WARNING` | No sensor found, all sensors are stale, outlier value |

## Implementation

### New files / modified files

| File | Modification |
|---------|-------------|
| `const.py` | New constants `CONF_LUX_*`, `DEFAULT_*` |
| `strategies.py` | New class `LuxTargetStrategy` |
| `coordinator.py` | Sensor resolution, freshness check, aggregation, strategy call |
| `config_flow.py` | Conditional lux block in the OptionsFlow (if strategy = "lux_target") |
| `strings.json` | Labels for the new fields |
| `tests/test_strategies.py` | ~10 unit tests |

### Strategy (pseudocode)

```python
class LuxTargetStrategy(BaseStrategy):
    name = "lux_target"
    label = "Cible lux intérieur (capteur)"

    def compute_position(self, data: dict) -> int:
        lux = data.get("lux_value")
        cur = data.get("current_position", 100)
        high = data.get("lux_high", 5000)
        low = data.get("lux_low", 3000)
        step = data.get("lux_step", 10)

        if lux is None:
            return cur

        if lux > high:
            return max(0, cur - step)
        if lux < low:
            return min(100, cur + step)
        return cur
```

## Tests

Unit cases for `LuxTargetStrategy.compute_position`:

1. `lux > high` → close by one step (`cur - step`)
2. `lux < low` → open by one step (`cur + step`)
3. `low <= lux <= high` → position unchanged
4. `lux = None` → position unchanged
5. Position already at 0, lux > high → stays at 0 (clamping)
6. Position already at 100, lux < low → stays at 100 (clamping)
7. lux == high (upper edge of the dead band) → unchanged
8. lux == low (lower edge of the dead band) → unchanged
9. configurable step (step=5, step=20)
10. lux far above the threshold → a single step per cycle (no accumulation)

## Non-goals (deliberately excluded)

- No use of the solar model (pure sensor control)
- No PID and no proportional step
- No fallback position on sensor timeout (the position is kept)
- No automatic reactivation after stale (the next fresh cycle will apply the step)
