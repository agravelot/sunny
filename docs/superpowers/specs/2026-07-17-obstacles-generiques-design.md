# Generic 3D obstacles

**Date:** 2026-07-17
**Status:** design approved, awaiting implementation

## Context

The Sunny integration currently models a single type of obstruction: an infinitely
wide horizontal screen wall (`screen_distance` / `screen_height`). This model does
not cover the case of a building wing casting shade laterally onto the window, nor
other types of 3D obstruction.

The single screen wall is replaced by a system of generic 3D obstacles, each
obstacle being an axis-aligned box defined by 2 opposite corners.

## 1. Data model

### Coordinates local to the window

| Axis | Meaning | Positive towards |
|-----|--------------|-------------|
| `x` | left / right along the facade | right |
| `y` | distance from the facade | outside |
| `z` | height from the bottom of the window | up |

Origin `(0, 0, 0)` = bottom-left corner of the window, on the facade plane.

### Obstacle = axis-aligned 3D box, defined by 2 opposite corners

```json
{"x1": -10, "y1": 0, "z1": 0, "x2": 0.5, "y2": 3, "z2": 6}
```

| Param | Meaning |
|-------|--------------|
| `x1, x2` | left/right positions (m) |
| `y1, y2` | distances from the facade (m) |
| `z1, z2` | heights from the bottom of the window (m) |

The box occupies `[min(x1,x2), max(x1,x2)] × [min(y1,y2), max(y1,y2)] × [min(z1,z2), max(z1,z2)]`.
The corners may be given in any order — `min`/`max` normalizes.

The `(x1,y1,z1), (x2,y2,z2)` representation leaves the door open to oriented
boxes in the future (the 2 points would then be the corners of a rotated box).

### Examples

**Left wing**
```json
{"x1": -10, "y1": 0, "z1": 0, "x2": 0.5, "y2": 3, "z2": 6}
```
→ box from x=-10 to x=0.5, y=0 to y=3, z=0 to z=6

**Facing wall (equivalent of the former screen)**
```json
{"x1": -10000, "y1": 5, "z1": 0, "x2": 10000, "y2": 5.01, "z2": 3}
```
→ vertical plane, infinitely wide horizontally, at 5m, height 3m

### Storage in the config

Each window has an `obstacles` field (list, empty by default):

```python
CONF_OBSTACLES = "obstacles"
DEFAULT_OBSTACLES: list[dict] = []
```

The `screen_distance` and `screen_height` fields are **removed**.

### Constants

```python
CONF_OBSTACLES = "obstacles"
CONF_OBSTACLE_X1 = "ox1"
CONF_OBSTACLE_Y1 = "oy1"
CONF_OBSTACLE_Z1 = "oz1"
CONF_OBSTACLE_X2 = "ox2"
CONF_OBSTACLE_Y2 = "oy2"
CONF_OBSTACLE_Z2 = "oz2"

DEFAULT_OBSTACLE_X1 = 0.0
DEFAULT_OBSTACLE_Y1 = 0.0
DEFAULT_OBSTACLE_Z1 = 0.0
DEFAULT_OBSTACLE_X2 = 1.0
DEFAULT_OBSTACLE_Y2 = 1.0
DEFAULT_OBSTACLE_Z2 = 1.0
```

### Automatic migration

At startup (`__init__.py`), if a window has `screen_distance > 0`:

```python
obstacle_frontal = {
    "x1": -10000, "y1": screen_distance, "z1": 0,
    "x2": 10000,  "y2": screen_distance + 0.01, "z2": screen_height,
}
```

The former `screen_distance` and `screen_height` fields are removed from the saved
config via `hass.config_entries.async_update_entry()`. The migration is idempotent
(detects the presence of `obstacles` to avoid a double conversion).

## 2. Shadow computation (`solar_math.py`)

### New signature

```python
def compute_window(
    h: float, As: float, An: float,
    W: float, Hw: float,
    e: float = 0.25,
    obstacles: list[dict] | None = None,
    altitude: float = 0.0,
    ground_altitude: float = 0.0,
) -> dict:
```

`D` and `Hm` are removed, replaced by `obstacles`.

### Algorithm

1. Horizon dip, γ, behind → unchanged
2. If `behind=True` → immediate return (unchanged)
3. Computation of θ, hp, d_lat, d_vert (reveal shadows) → unchanged
4. **Obstacles step**:
   - Resolution proportional to size: `nx = max(1, int(W × R))`, `nz = max(1, int(Hw × R))` with `R = 100` pts/m
   - For each cell `(ix, iz)` → central point `(x_w, 0, z_w)`
   - Ray towards the sun: direction `(sin(γ)·cos(h), cos(γ)·cos(h), sin(h))`
   - Ray-box intersection (slab method) against each obstacle
   - If the ray intersects an obstacle → point in shadow
5. Lit area = unblocked points × area of one cell
6. `lit_pct` and `lit_area_m2` computed as before

### Ray-box intersection (slab method)

For a ray `P + t·D` and a normalized box `[xmin, xmax] × [ymin, ymax] × [zmin, zmax]`:

```
tmin = max(
    (xmin - Px)/Dx if Dx>0 else (xmax - Px)/Dx,
    (ymin - Py)/Dy if Dy>0 else (ymax - Py)/Dy,
    (zmin - Pz)/Dz if Dz>0 else (zmax - Pz)/Dz,
)
tmax = min(
    (xmax - Px)/Dx if Dx>0 else (xmin - Px)/Dx,
    (ymax - Py)/Dy if Dy>0 else (ymin - Py)/Dy,
    (zmax - Pz)/Dz if Dz>0 else (zmin - Pz)/Dz,
)
intersection if tmin < tmax and tmax > 0
```

Handle `Dx == 0`, `Dy == 0`, `Dz == 0` (ray parallel to a plane of the box):
if `Px` is outside `[xmin, xmax]` → no intersection.

### Output

The `y_ombre` and `screen_blocks_all` fields are **removed** from the result dict.
All other fields remain unchanged.

New field added to the dict for the strategies:
- `obstacles`: the raw list of obstacles (for `_lit_at_cover_position`)

## 3. Strategies (`strategies.py`)

### `_lit_at_cover_position(data, cover_pos)` — rethought

Currently based on `y_ombre` (shadow band from the bottom) and `d_vert`
(band from the top). With generic obstacles, the shadow is no longer a
simple horizontal band.

**New approach:** discretization identical to `compute_window()`.

1. Extract `W`, `Hw`, `d_lat`, `d_vert`, `obstacles`, `gamma`, `hp` from the `data` dict
2. Build the `nx × nz` grid (same resolution `R=100`)
3. For each point of the grid:
   - If within the reveal shadow (d_lat / d_vert) → blocked point
   - If the ray towards the sun intersects an obstacle → blocked point
   - Otherwise: apply the cover model (tilt / lift) as currently
4. Return the average percentage

Point 3 benefits from an optimization: a `_build_shadow_mask(data)` function
builds the `nx × nz` grid of booleans (`True` = not shaded) only once.
This function is shared between `_lit_at_cover_position()`, `search_cover_position()`,
and `_block_all_position()`.

### `search_cover_position(data, target_pct)`

Replace `data.get("screen_blocks_all")` with `data.get("lit_pct", 0) == 0`.
This function is used by `TargetIlluminationStrategy` with `target_pct > 0`
→ the early return is correct: if `lit_pct == 0` (everything shaded), returns 100
(blind open, nothing to block).

The conditions become:
```python
if data.get("behind") or data.get("lit_pct", 0) == 0:
    return 100
```

### `_block_all_position(data)` — new helper

Computes the minimum blind position that blocks all direct sunlight,
whatever the shape of the shadow (horizontal band or complex 3D pattern).

Principle: find the lowest unshaded point of the window, and place the bottom
of the blind just below it. The blind covers the lit area, the shadow
covers the rest.

```python
def _block_all_position(data: dict) -> int:
    """Find the blind position that blocks all direct sunlight."""
    if data.get("behind") or data.get("lit_pct", 0) == 0:
        return 100
    Hw = data["window_height"]
    # Uses the same grid as _lit_at_cover_position
    mask = _build_shadow_mask(data)
    # Finds the minimal y (from the bottom) among the unshaded points
    nz = len(mask[0])
    for iz in range(nz):
        z = (iz + 0.5) * Hw / nz  # y from the bottom of the window
        if any(mask[ix][iz] for ix in range(len(mask))):
            # At least one unshaded point at this height
            pos = 100.0 * z / Hw
            return max(0, min(100, round(pos)))
    return 100
```

The loop iterates from bottom to top (`iz = 0` is the bottom). As soon as it finds
a row with at least one unshaded point, it positions the blind to cover from
that height on. Generalized formula of the former `pos = 100 × y_ombre / Hw`.

### `BlockAllStrategy`

**Before:** `pos = 100 * y_ombre / Hw`

**After:** `return _block_all_position(data)`

### `TemperatureGuardStrategy`

**Before:** manual computation `y_ombre / Hw`

**After:** `return _block_all_position(data)` when hot + sun,
`return 100` otherwise.

### Other strategies

| Strategy | Uses | Impact |
|-----------|---------|--------|
| `WinterPassiveStrategy` | `lit_pct` | None — already based on lit_pct |
| `ProportionalStrategy` | `lit_pct` | None |
| `ThresholdStrategy` | `lit_pct` | None |
| `TargetIlluminationStrategy` | `search_cover_position(data, target)` | None — target > 0, the search works |
| `AlwaysClosedStrategy` | nothing | None |
| `AlwaysOpenStrategy` | nothing | None |
| `PrivacyNightStrategy` | `solar_altitude` | None |

## 4. Config flow (`config_flow.py`)

### Removal of the screen fields

Remove `CONF_SCREEN_DISTANCE` and `CONF_SCREEN_HEIGHT` from `_build_window_schema()`.

### Obstacles submenu

In `SunnyOptionsFlow.async_step_init()`, add `"obstacles"` to the actions.
The `obstacles` action + selection of a window leads to `async_step_obstacles()`.

```
async_step_obstacles(window_idx) :
  → list of the obstacles of window_idx with:
    - obstacle N: "edit" / "delete" buttons
    - "+ Ajouter un obstacle"
    - "← Retour"
```

```
async_step_add_obstacle() :
  → 6-field form: x1, y1, z1, x2, y2, z2
  → validation: valid numbers, no min/max constraint
  → back to async_step_obstacles
```

```
async_step_edit_obstacle(obstacle_idx) :
  → form pre-filled with the current values
  → back to async_step_obstacles
```

### Field ranges in the form

| Field | Range | Default |
|-------|-------|--------|
| `x1` | -100 to 100 | 0 |
| `y1` | 0 to 50 | 0 |
| `z1` | 0 to 50 | 0 |
| `x2` | -100 to 100 | 1 |
| `y2` | 0 to 50 | 1 |
| `z2` | 0 to 50 | 1 |

### `strings.json` — translations to add

```json
"obstacles": {
    "title": "Obstacles de la fenêtre",
    "data": {
        "ox1": "x1 — gauche/droite début (m)",
        "oy1": "y1 — distance façade début (m)",
        "oz1": "z1 — hauteur début (m)",
        "ox2": "x2 — gauche/droite fin (m)",
        "oy2": "y2 — distance façade fin (m)",
        "oz2": "z2 — hauteur fin (m)"
    }
}
```

```json
"selector": {
    "action": {
        "options": {
            "obstacles": "Gérer les obstacles"
        }
    }
}
```

## 5. Simulator

**Ignored for now** — will be updated in a separate PR.

## 6. Impacted files

| File | Change |
|---------|-----------|
| `const.py` | Replace `CONF_SCREEN_*` / `DEFAULT_SCREEN_*` with `CONF_OBSTACLES` + obstacle constants |
| `solar_math.py` | `compute_window()`: replace `D, Hm` with `obstacles`, add grid + ray-box, remove `y_ombre`/`screen_blocks_all`, add `obstacles` to the result |
| `strategies.py` | `_lit_at_cover_position()` rethought via grid + shadow_mask, new helper `_block_all_position()`, replace `screen_blocks_all` with `lit_pct == 0` |
| `coordinator.py` | Read `obstacles` instead of `sd, sh`, pass it to `compute_window()`, add `obstacles` to the `data` dict |
| `config_flow.py` | Remove screen fields from `_build_window_schema()`, add obstacles submenu (3 steps) |
| `__init__.py` | Auto migration `screen_distance > 0` → `obstacles` |
| `sensor.py` | Remove `screen_blocks_all` from `extra_state_attributes` |
| `strings.json` | Remove the `screen_distance`/`screen_height` translations, add the obstacle ones |
| `simulateur_ensoleillement_fenetre.html` | **Ignored for now** (user request) |
| `tests/test_solar_math.py` | New obstacle tests, delete `screen_*` tests |
| `tests/test_strategies.py` | Adapt test data (obstacles instead of y_ombre/screen_blocks_all) |

## 7. Test plan

### New tests `test_solar_math.py`

- `test_no_obstacles_full_sun` — empty list, 100% lit
- `test_single_frontal_wall` — equivalent of the former screen wall via obstacle `(x1=-10000, x2=10000, y1=D, y2=D+0.01, z1=0, z2=Hm)`
- `test_single_lateral_wing_left` — wing on the left, γ < 0 → partial shadow
- `test_single_lateral_wing_right` — wing on the right, γ > 0 → partial shadow
- `test_lateral_wing_behind` — γ opposite to the wing → no shadow
- `test_multiple_obstacles_combined` — frontal wall + lateral wing, cumulative shadows
- `test_obstacle_discretization_resolution` — nx/nz proportional to W/Hw
- `test_migration_screen_to_obstacle` — screen_distance > 0 converted correctly

### Tests to adapt `test_strategies.py`

- Fixtures: replace `y_ombre`/`screen_blocks_all` with `obstacles` data
  producing the same `lit_pct`
- `BlockAll` tests: check that `_block_all_position(data)` gives the same result
  as the former `100 * y_ombre / Hw` for an equivalent frontal obstacle
- `TemperatureGuard` tests: same

### Tests to delete

- Tests specific to `screen_distance`/`screen_height`/`y_ombre` in `test_solar_math.py`
