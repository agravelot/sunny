# lux_target strategy — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a regulation strategy driven by an indoor lux sensor (threshold + hysteresis + fixed step) with sensor selection by explicit list or HA area.

**Architecture:** Stateless `LuxTargetStrategy` strategy in `strategies.py`. The coordinator reads the state of the cover and of the sensors, checks freshness (`sensor.last_updated > cover.last_changed`), aggregates the fresh values, then delegates the computation to the strategy. The existing switch applies the position as for the other strategies.

**Tech Stack:** Python, Home Assistant DataUpdateCoordinator, voluptuous, entity_registry

## Global Constraints

- Everything in French (code, logs, UI)
- Pure strategy (no internal state)
- `sensor.last_updated > cover.last_changed` before any recomputation
- Explicit sensors (`lux_sensors`) take priority over HA area (`lux_area_id`)
- If no fresh sensor → position unchanged
- Start at 100% (open), the switch handles the incremental application
- Unit tests without Home Assistant

## Design Doc

`docs/superpowers/specs/2026-07-19-strategie-lux-target-design.md`

---

### Task 1: New constants

**Files:**
- Modify: `custom_components/sunny/const.py`

**Interfaces:**
- Produces: `CONF_LUX_SENSORS`, `CONF_LUX_AREA_ID`, `CONF_LUX_HIGH`, `CONF_LUX_LOW`, `CONF_LUX_STEP`, `DEFAULT_LUX_HIGH`, `DEFAULT_LUX_LOW`, `DEFAULT_LUX_STEP`

- [ ] **Step 1: Add the constants in const.py**

Add after the line `CONF_TARGET_ILLUMINATION = "target_illumination"`:

```python
CONF_LUX_SENSORS = "lux_sensors"
CONF_LUX_AREA_ID = "lux_area_id"
CONF_LUX_HIGH = "lux_high"
CONF_LUX_LOW = "lux_low"
CONF_LUX_STEP = "lux_step"
```

Add after the line `DEFAULT_TARGET_ILLUMINATION = 30.0`:

```python
DEFAULT_LUX_HIGH = 5000.0
DEFAULT_LUX_LOW = 3000.0
DEFAULT_LUX_STEP = 10
```

- [ ] **Step 2: Commit**

```bash
git add custom_components/sunny/const.py
git commit -m "add lux_target constants"
```

---

### Task 2: The LuxTargetStrategy class

**Files:**
- Modify: `custom_components/sunny/strategies.py:307-321`

**Interfaces:**
- Produces: `LuxTargetStrategy` class, registered in `STRATEGIES` dict and `STRATEGY_OPTIONS`
- Consumes: `BaseStrategy` (existing)

- [ ] **Step 1: Add the LuxTargetStrategy class**

Before the `# ---------------------------------------------------------------------------\n# Registry` block, after the `AlwaysOpenStrategy` class, add:

```python
class LuxTargetStrategy(BaseStrategy):
    """Regulation from an indoor lux sensor — threshold + hysteresis + fixed step."""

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

- [ ] **Step 2: Register the strategy in the dictionaries**

In `STRATEGIES`, add after `"always_open": AlwaysOpenStrategy(),`:

```python
    "lux_target": LuxTargetStrategy(),
```

In `STRATEGY_OPTIONS`, the comprehension `{k: v.label for k, v in STRATEGIES.items()}` automatically includes the new entry. Check that line 323 is indeed:

```python
STRATEGY_OPTIONS = {k: v.label for k, v in STRATEGIES.items()}
```

- [ ] **Step 3: Commit**

```bash
git add custom_components/sunny/strategies.py
git commit -m "add LuxTargetStrategy for lux-based regulation"
```

---

### Task 3: Coordinator — sensor reading and freshness

**Files:**
- Modify: `custom_components/sunny/coordinator.py`

**Interfaces:**
- Consumes: `CONF_LUX_*`, `DEFAULT_LUX_*` from `const.py`, `LuxTargetStrategy` from `strategies.py`
- Modifies: `_async_update_data` to handle lux_target windows

- [ ] **Step 1: Add the imports**

After `from .const import (` add the new constants:

```python
    CONF_LUX_SENSORS,
    CONF_LUX_AREA_ID,
    CONF_LUX_HIGH,
    CONF_LUX_LOW,
    CONF_LUX_STEP,
    DEFAULT_LUX_HIGH,
    DEFAULT_LUX_LOW,
    DEFAULT_LUX_STEP,
```

Add the entity registry import at the top of the file:

```python
from homeassistant.helpers import entity_registry as er
```

- [ ] **Step 2: Add the `_resolve_lux_sensors` helper method**

In the `SunnyCoordinator` class, before `_async_update_data`, add:

```python
    def _resolve_lux_sensors(self, win: dict) -> list[str]:
        """Resolve the list of lux sensors for a window.

        Priority: lux_sensors (explicit) > lux_area_id (HA area discovery).
        """
        explicit = win.get("lux_sensors", [])
        if explicit:
            return [e for e in explicit if isinstance(e, str) and e]

        area_id = win.get("lux_area_id")
        if not area_id:
            return []

        ent_reg = er.async_get(self.hass)
        sensors = []
        for entity in ent_reg.entities.values():
            if (
                entity.domain == "sensor"
                and entity.area_id == area_id
                and entity.device_class == "illuminance"
                and not entity.disabled
            ):
                sensors.append(entity.entity_id)
        return sensors
```

- [ ] **Step 3: Add the `_compute_lux_target_position` helper method**

In the `SunnyCoordinator` class, after `_resolve_lux_sensors`, add:

```python
    def _compute_lux_target_position(self, win: dict, strategy) -> int:
        """Compute the position for a window in the lux_target strategy.

        Returns the unchanged position if no sensor is fresh.
        """
        cover_entity = win.get("cover_entity", "")
        cover_state = self.hass.states.get(cover_entity)
        current_position = 100
        cover_last_changed = None
        if cover_state is not None:
            pos = cover_state.attributes.get("current_position")
            if pos is not None:
                try:
                    current_position = int(float(pos))
                except (ValueError, TypeError):
                    pass
            cover_last_changed = cover_state.last_changed

        sensor_ids = self._resolve_lux_sensors(win)
        if not sensor_ids:
            _LOGGER.warning(
                "Aucun capteur lux trouvé pour la fenêtre '%s' (lux_sensors=%s, lux_area_id=%s)",
                win.get("name", "Inconnue"),
                win.get("lux_sensors", []),
                win.get("lux_area_id"),
            )
            return current_position

        fresh_values = []
        stale_count = 0
        for sid in sensor_ids:
            sensor_state = self.hass.states.get(sid)
            if sensor_state is None:
                _LOGGER.debug("Capteur lux '%s' introuvable", sid)
                continue
            if cover_last_changed is not None and sensor_state.last_updated <= cover_last_changed:
                stale_count += 1
                _LOGGER.debug(
                    "Capteur lux '%s' stale (last_updated=%s <= cover.last_changed=%s)",
                    sid, sensor_state.last_updated, cover_last_changed,
                )
                continue
            try:
                val = float(sensor_state.state)
                fresh_values.append(val)
                _LOGGER.debug(
                    "Capteur lux '%s' frais : %s lx (last_updated=%s)",
                    sid, val, sensor_state.last_updated,
                )
            except (ValueError, TypeError):
                _LOGGER.debug("Capteur lux '%s' valeur non numérique: %s", sid, sensor_state.state)

        if not fresh_values:
            _LOGGER.info(
                "Aucun capteur frais pour la fenêtre '%s' (%d stale sur %d), position inchangée à %d",
                win.get("name", "Inconnue"), stale_count, len(sensor_ids), current_position,
            )
            return current_position

        lux_value = sum(fresh_values) / len(fresh_values)
        _LOGGER.debug(
            "Lux agrégé pour '%s': %.0f lx (moyenne de %d capteurs)",
            win.get("name", "Inconnue"), lux_value, len(fresh_values),
        )

        data = {
            "lux_value": lux_value,
            "current_position": current_position,
            "lux_high": win.get("lux_high", DEFAULT_LUX_HIGH),
            "lux_low": win.get("lux_low", DEFAULT_LUX_LOW),
            "lux_step": win.get("lux_step", DEFAULT_LUX_STEP),
        }
        new_position = strategy.compute_position(data)
        if new_position != current_position:
            _LOGGER.info(
                "Lux target '%s': lux=%.0f lx, position %d → %d",
                win.get("name", "Inconnue"), lux_value, current_position, new_position,
            )
        return new_position
```

- [ ] **Step 4: Modify `_async_update_data` for the lux_target windows**

In the `for idx, win in enumerate(windows):` loop, after the line `strategy_name = win.get("strategy", "block_all")` and before `strategy = get_strategy(strategy_name)`, add the special handling for lux_target. Replace the block:

```python
            strategy_name = win.get("strategy", "block_all")
            strategy = get_strategy(strategy_name)
            data["strategy"] = strategy_name
            data["desired_position"] = strategy.compute_position(data)
```

with:

```python
            strategy_name = win.get("strategy", "block_all")
            strategy = get_strategy(strategy_name)
            data["strategy"] = strategy_name
            if strategy_name == "lux_target":
                data["desired_position"] = self._compute_lux_target_position(win, strategy)
            else:
                data["desired_position"] = strategy.compute_position(data)
```

- [ ] **Step 5: Commit**

```bash
git add custom_components/sunny/coordinator.py
git commit -m "add lux sensor resolution and freshness check in coordinator"
```

---

### Task 4: Config flow — lux_target fields

**Files:**
- Modify: `custom_components/sunny/config_flow.py`

**Interfaces:**
- Consumes: `CONF_LUX_*`, `DEFAULT_LUX_*` from `const.py`
- Modifies: `_build_window_schema` to add lux fields

- [ ] **Step 1: Update the imports**

In the import from `.const`, add the new constants:

```python
    CONF_LUX_SENSORS,
    CONF_LUX_AREA_ID,
    CONF_LUX_HIGH,
    CONF_LUX_LOW,
    CONF_LUX_STEP,
    DEFAULT_LUX_HIGH,
    DEFAULT_LUX_LOW,
    DEFAULT_LUX_STEP,
```

In the `homeassistant.helpers.selector` import, add:

```python
from homeassistant.helpers.selector import (
    AreaSelector,
    AreaSelectorConfig,
    EntitySelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    EntitySelectorConfig,
)
```

- [ ] **Step 2: Add the lux fields in `_build_window_schema`**

In `_build_window_schema`, after the `zone_entity` block, add the lux fields:

```python
        vol.Optional(CONF_LUX_SENSORS, default=defaults.get(CONF_LUX_SENSORS, [])):
            EntitySelector(EntitySelectorConfig(domain="sensor", multiple=True)),
        vol.Optional(CONF_LUX_AREA_ID, default=defaults.get(CONF_LUX_AREA_ID)):
            AreaSelector(AreaSelectorConfig()),
        vol.Optional(CONF_LUX_HIGH, default=defaults.get(CONF_LUX_HIGH, DEFAULT_LUX_HIGH)):
            vol.All(vol.Coerce(float), vol.Range(min=100, max=100000)),
        vol.Optional(CONF_LUX_LOW, default=defaults.get(CONF_LUX_LOW, DEFAULT_LUX_LOW)):
            vol.All(vol.Coerce(float), vol.Range(min=100, max=100000)),
        vol.Optional(CONF_LUX_STEP, default=defaults.get(CONF_LUX_STEP, DEFAULT_LUX_STEP)):
            vol.All(vol.Coerce(int), vol.Range(min=1, max=50)),
```

- [ ] **Step 3: Commit**

```bash
git add custom_components/sunny/config_flow.py
git commit -m "add lux_target fields to config flow"
```

---

### Task 5: strings.json translations

**Files:**
- Modify: `custom_components/sunny/strings.json`

**Interfaces:**
- Produces: UI labels for the new fields

- [ ] **Step 1: Add the translations in strings.json**

In each `data` block (step `window`, `edit_window`, `add_window`), add before the last line (before `"zone_entity"` in `window`/`edit_window`, before `"target_illumination"` in `add_window`):

```
          "lux_sensors": "Capteurs lux",
          "lux_area_id": "Zone HA (alternative aux capteurs)",
          "lux_high": "Seuil haut lux (lx)",
          "lux_low": "Seuil bas lux (lx)",
          "lux_step": "Pas d'ajustement (%)"
```

- [ ] **Step 2: Commit**

```bash
git add custom_components/sunny/strings.json
git commit -m "add lux_target UI translations"
```

---

### Task 6: Unit tests

**Files:**
- Modify: `tests/test_strategies.py`

**Interfaces:**
- Consumes: `LuxTargetStrategy` from `strategies`

- [ ] **Step 1: Add the LuxTargetStrategy test class**

Before the `TestRegistry` class (line 388), add:

```python
class TestLuxTargetStrategy:
    def test_lux_above_high_closes(self):
        s = strategies.LuxTargetStrategy()
        data = {"lux_value": 6000, "current_position": 50, "lux_high": 5000, "lux_low": 3000, "lux_step": 10}
        assert s.compute_position(data) == 40

    def test_lux_below_low_opens(self):
        s = strategies.LuxTargetStrategy()
        data = {"lux_value": 2000, "current_position": 50, "lux_high": 5000, "lux_low": 3000, "lux_step": 10}
        assert s.compute_position(data) == 60

    def test_lux_in_deadzone_unchanged(self):
        s = strategies.LuxTargetStrategy()
        data = {"lux_value": 4000, "current_position": 50, "lux_high": 5000, "lux_low": 3000, "lux_step": 10}
        assert s.compute_position(data) == 50

    def test_lux_none_unchanged(self):
        s = strategies.LuxTargetStrategy()
        data = {"lux_value": None, "current_position": 50, "lux_high": 5000, "lux_low": 3000, "lux_step": 10}
        assert s.compute_position(data) == 50

    def test_already_closed_stays_closed(self):
        s = strategies.LuxTargetStrategy()
        data = {"lux_value": 6000, "current_position": 0, "lux_high": 5000, "lux_low": 3000, "lux_step": 10}
        assert s.compute_position(data) == 0

    def test_already_open_stays_open(self):
        s = strategies.LuxTargetStrategy()
        data = {"lux_value": 2000, "current_position": 100, "lux_high": 5000, "lux_low": 3000, "lux_step": 10}
        assert s.compute_position(data) == 100

    def test_clamp_near_zero(self):
        s = strategies.LuxTargetStrategy()
        data = {"lux_value": 6000, "current_position": 5, "lux_high": 5000, "lux_low": 3000, "lux_step": 10}
        assert s.compute_position(data) == 0

    def test_clamp_near_hundred(self):
        s = strategies.LuxTargetStrategy()
        data = {"lux_value": 2000, "current_position": 95, "lux_high": 5000, "lux_low": 3000, "lux_step": 10}
        assert s.compute_position(data) == 100

    def test_custom_step(self):
        s = strategies.LuxTargetStrategy()
        data = {"lux_value": 6000, "current_position": 50, "lux_high": 5000, "lux_low": 3000, "lux_step": 20}
        assert s.compute_position(data) == 30

    def test_custom_thresholds(self):
        s = strategies.LuxTargetStrategy()
        data = {"lux_value": 900, "current_position": 50, "lux_high": 1000, "lux_low": 500, "lux_step": 10}
        assert s.compute_position(data) == 50  # inside the dead zone [500, 1000]

    def test_at_exact_high_boundary(self):
        s = strategies.LuxTargetStrategy()
        data = {"lux_value": 5000, "current_position": 50, "lux_high": 5000, "lux_low": 3000, "lux_step": 10}
        assert s.compute_position(data) == 50  # lux == high → inside the dead zone

    def test_at_exact_low_boundary(self):
        s = strategies.LuxTargetStrategy()
        data = {"lux_value": 3000, "current_position": 50, "lux_high": 5000, "lux_low": 3000, "lux_step": 10}
        assert s.compute_position(data) == 50  # lux == low → inside the dead zone

    def test_defaults_applied(self):
        s = strategies.LuxTargetStrategy()
        pos = s.compute_position({"lux_value": 6000, "current_position": 50})
        assert pos == 40  # defaults: high=5000, low=3000, step=10

    def test_no_current_position_defaults_to_100(self):
        s = strategies.LuxTargetStrategy()
        data = {"lux_value": 2000, "lux_high": 5000, "lux_low": 3000, "lux_step": 10}
        assert s.compute_position(data) == 100  # current_position defaults to 100 → already at max
```

- [ ] **Step 2: Update the registry test**

In `TestRegistry.test_strategies_dict`, update the `assert len(strategies.STRATEGIES) == 9` to `== 10` and add the check:

```python
    def test_strategies_dict(self):
        assert "block_all" in strategies.STRATEGIES
        assert "winter_passive" in strategies.STRATEGIES
        assert "proportional" in strategies.STRATEGIES
        assert "threshold" in strategies.STRATEGIES
        assert "temperature_guard" in strategies.STRATEGIES
        assert "privacy_night" in strategies.STRATEGIES
        assert "target_illumination" in strategies.STRATEGIES
        assert "always_closed" in strategies.STRATEGIES
        assert "always_open" in strategies.STRATEGIES
        assert "lux_target" in strategies.STRATEGIES
        assert len(strategies.STRATEGIES) == 10
```

- [ ] **Step 3: Run the tests and verify**

```bash
python3 -m pytest tests/test_strategies.py -v
```

Expected: 14 new tests + 52 existing = 66 PASS

- [ ] **Step 4: Commit**

```bash
git add tests/test_strategies.py
git commit -m "add LuxTargetStrategy unit tests"
```

---

### Task 7: Global verification

**Files:**
- None (read-only check)

- [ ] **Step 1: Run all tests**

```bash
python3 -m pytest tests/ -v
```

Expected: 88 existing tests + 14 new = ~102 PASS

- [ ] **Step 2: Verify the import of the strategies module**

```bash
python3 -c "import sys; sys.path.insert(0, 'custom_components/sunny'); import strategies; s = strategies.LuxTargetStrategy(); print(s.name, s.label)"
```

Expected: `lux_target Cible lux intérieur (capteur)`

- [ ] **Step 3: Final commit if there are residual modifications**

```bash
git status
```