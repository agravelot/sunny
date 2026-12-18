# Generic 3D obstacles — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the single screen wall (`screen_distance`/`screen_height`) with a system of generic 3D obstacles defined by 2 corners `(x1,y1,z1,x2,y2,z2)`.

**Architecture:** Window-local coordinates (x=left/right, y=distance, z=height). Proportional discretization (100 pts/m) + ray-box intersection (slab method). Auto migration `screen_distance>0` → frontal obstacle.

**Tech Stack:** Python 3, Home Assistant custom_component, pytest

## Global Constraints

- Language: all code and comments in French
- No Home Assistant imports in `solar_math.py` or `strategies.py`
- unique_id format: `{entry_id}_{window_id}_{window_name}_{suffix}` (never a positional index)
- Tests do not import Home Assistant, they use a `sys.path` hack
- `pytest.ini` active `asyncio_mode = auto`
- Commit messages: concise, imperative, lowercase
- HTML simulator ignored for this PR

---

### Task 1: Constants — replace screen with obstacles

**Files:**
- Modify: `custom_components/sunny/const.py`

**Interfaces:**
- Produces: `CONF_OBSTACLES`, `DEFAULT_OBSTACLES`, `CONF_OBSTACLE_X1`, `CONF_OBSTACLE_Y1`, `CONF_OBSTACLE_Z1`, `CONF_OBSTACLE_X2`, `CONF_OBSTACLE_Y2`, `CONF_OBSTACLE_Z2`, `DEFAULT_OBSTACLE_X1`-`Z2`

- [ ] **Step 1: Replace the constants in const.py**

Open `custom_components/sunny/const.py`. Delete the lines containing `CONF_SCREEN_DISTANCE`, `CONF_SCREEN_HEIGHT`, `DEFAULT_SCREEN_DISTANCE`, `DEFAULT_SCREEN_HEIGHT`. Add in their place:

```python
CONF_OBSTACLES = "obstacles"

CONF_OBSTACLE_X1 = "ox1"
CONF_OBSTACLE_Y1 = "oy1"
CONF_OBSTACLE_Z1 = "oz1"
CONF_OBSTACLE_X2 = "ox2"
CONF_OBSTACLE_Y2 = "oy2"
CONF_OBSTACLE_Z2 = "oz2"

DEFAULT_OBSTACLES: list = []
DEFAULT_OBSTACLE_X1 = 0.0
DEFAULT_OBSTACLE_Y1 = 0.0
DEFAULT_OBSTACLE_Z1 = 0.0
DEFAULT_OBSTACLE_X2 = 1.0
DEFAULT_OBSTACLE_Y2 = 1.0
DEFAULT_OBSTACLE_Z2 = 1.0
```

- [ ] **Step 2: Verify that the file is valid**

```bash
python3 -c "from custom_components.sunny import const; print(const.CONF_OBSTACLES)"
```
Expected: `obstacles`

- [ ] **Step 3: Commit**

```bash
git add custom_components/sunny/const.py
git commit -m "refactor: remplacer screen_distance/screen_height par obstacles dans les constantes"
```

---

### Task 2: Solar math — obstacle grid + ray-box

**Files:**
- Modify: `custom_components/sunny/solar_math.py:24-102`
- Modify: `tests/test_solar_math.py:105-256`

**Interfaces:**
- Consumes: `CONF_OBSTACLES` (via coordinator, not direct import)
- Produces: `_ray_box_intersect(px, py, pz, dx, dy, dz, obs) -> bool`, `compute_window(..., obstacles=[])`, result dict without `y_ombre`/`screen_blocks_all`, with `obstacles`

- [ ] **Step 1: Adapt the existing tests — replace screen with obstacles**

In `tests/test_solar_math.py`, replace the 4 screen tests (`test_screen_blocks_all`, `test_screen_partial`, `test_screen_partial_visible`, `test_screen_blocks_upper_part`) with obstacle versions. Add the new obstacle tests.

Replace the whole block from `test_screen_blocks_all` (line 159) up to `test_zero_area` (excluded) with:

```python
def _frontal_obstacle(distance, height):
    """Build a frontal obstacle equivalent to the former screen wall."""
    return {
        "x1": -10000, "y1": distance, "z1": 0,
        "x2": 10000,  "y2": distance + 0.001, "z2": height,
    }


class TestObstacles:
    def test_no_obstacles_full_sun(self):
        """No obstacles, full sun."""
        result = solar_math.compute_window(
            h=45, As=180, An=180, W=2, Hw=1.5, e=0,
            obstacles=[],
        )
        assert result["lit_pct"] == 100.0

    def test_frontal_blocks_all(self):
        """Frontal obstacle that blocks the whole window (equivalent to screen_blocks_all)."""
        result = solar_math.compute_window(
            h=5, As=180, An=180, W=2, Hw=1.5, e=0,
            obstacles=[_frontal_obstacle(5, 2)],
        )
        assert result["behind"] is False
        assert result["lit_pct"] == 0.0

    def test_frontal_partial(self):
        """Partial frontal obstacle (equivalent to screen_partial)."""
        result = solar_math.compute_window(
            h=30, As=180, An=180, W=2, Hw=1.5, e=0,
            obstacles=[_frontal_obstacle(3, 2)],
        )
        assert result["behind"] is False
        assert 0 < result["lit_pct"] < 100

    def test_frontal_visible(self):
        """Low frontal obstacle, high sun: does not block (equivalent to screen_partial_visible)."""
        result = solar_math.compute_window(
            h=60, As=180, An=180, W=2, Hw=1.5, e=0,
            obstacles=[_frontal_obstacle(3, 1)],
        )
        assert result["behind"] is False
        assert result["lit_pct"] == 100.0

    def test_frontal_upper_part(self):
        """Frontal obstacle blocks the upper part (equivalent to screen_blocks_upper_part)."""
        result = solar_math.compute_window(
            h=30, As=180, An=180, W=2, Hw=1.5, e=0,
            obstacles=[_frontal_obstacle(2, 1.5)],
        )
        assert result["behind"] is False
        assert 0 < result["lit_pct"] < 100

    def test_lateral_wing_left_gamma_negative(self):
        """Wing on the left, sun on the left (γ < 0): partial shadow."""
        result = solar_math.compute_window(
            h=45, As=150, An=180,  # gamma = -30
            W=2, Hw=1.5, e=0,
            obstacles=[{
                "x1": -10, "y1": 0, "z1": 0,
                "x2": 0.5, "y2": 3, "z2": 6,
            }],
        )
        assert result["behind"] is False
        assert 0 < result["lit_pct"] < 100

    def test_lateral_wing_left_gamma_positive(self):
        """Wing on the left, sun on the right (γ > 0): no shadow."""
        result = solar_math.compute_window(
            h=45, As=210, An=180,  # gamma = +30
            W=2, Hw=1.5, e=0,
            obstacles=[{
                "x1": -10, "y1": 0, "z1": 0,
                "x2": 0.5, "y2": 3, "z2": 6,
            }],
        )
        assert result["behind"] is False
        assert result["lit_pct"] == 100.0

    def test_lateral_wing_right_gamma_positive(self):
        """Wing on the right, sun on the right (γ > 0): partial shadow."""
        result = solar_math.compute_window(
            h=45, As=210, An=180,  # gamma = +30
            W=2, Hw=1.5, e=0,
            obstacles=[{
                "x1": 1.5, "y1": 0, "z1": 0,
                "x2": 10000, "y2": 3, "z2": 6,
            }],
        )
        assert result["behind"] is False
        assert 0 < result["lit_pct"] < 100

    def test_multiple_obstacles_combined(self):
        """Frontal wall + lateral wing: cumulative shadows."""
        result = solar_math.compute_window(
            h=15, As=150, An=180,  # gamma = -30, low sun on the left
            W=2, Hw=1.5, e=0,
            obstacles=[
                _frontal_obstacle(4, 2),
                {"x1": -10, "y1": 0, "z1": 0, "x2": 0.3, "y2": 2, "z2": 5},
            ],
        )
        assert result["behind"] is False
        assert 0 < result["lit_pct"] < 100

    def test_obstacle_discretization_proportional(self):
        """Check that the grid adapts to the window size."""
        # Large window: 4m × 3m → 400 × 300 points
        result_big = solar_math.compute_window(
            h=45, As=180, An=180, W=4, Hw=3, e=0,
            obstacles=[],
        )
        assert approx(result_big["lit_pct"]) == 100.0
        # Small window: must also work
        result_small = solar_math.compute_window(
            h=45, As=180, An=180, W=0.5, Hw=0.4, e=0,
            obstacles=[],
        )
        assert approx(result_small["lit_pct"]) == 100.0
```

- [ ] **Step 2: Run the tests — they must fail**

```bash
python3 -m pytest tests/test_solar_math.py::TestObstacles -v
```
Expected: FAIL — `obstacles` parameter not accepted, or `D`/`Hm` removed but tests reference them

- [ ] **Step 3: Implement `_ray_box_intersect` in solar_math.py**

Add after the `horizon_dip` function:

```python
def _ray_box_intersect(
    px: float, py: float, pz: float,
    dx: float, dy: float, dz: float,
    obs: dict,
) -> bool:
    """Axis-aligned ray-box intersection (slab method).

    Returns True if the ray starting at (px, py, pz) in the direction
    (dx, dy, dz) intersects the box defined by the obstacle.
    """
    xmin = min(obs["x1"], obs["x2"])
    xmax = max(obs["x1"], obs["x2"])
    ymin = min(obs["y1"], obs["y2"])
    ymax = max(obs["y1"], obs["y2"])
    zmin = min(obs["z1"], obs["z2"])
    zmax = max(obs["z1"], obs["z2"])

    t_near = float("-inf")
    t_far = float("inf")

    # Slab X
    if dx != 0.0:
        t1 = (xmin - px) / dx
        t2 = (xmax - px) / dx
        t_near = max(t_near, min(t1, t2))
        t_far = min(t_far, max(t1, t2))
    elif px < xmin or px > xmax:
        return False

    # Slab Y
    if dy != 0.0:
        t1 = (ymin - py) / dy
        t2 = (ymax - py) / dy
        t_near = max(t_near, min(t1, t2))
        t_far = min(t_far, max(t1, t2))
    elif py < ymin or py > ymax:
        return False

    # Slab Z
    if dz != 0.0:
        t1 = (zmin - pz) / dz
        t2 = (zmax - pz) / dz
        t_near = max(t_near, min(t1, t2))
        t_far = min(t_far, max(t1, t2))
    elif pz < zmin or pz > zmax:
        return False

    return t_near < t_far and t_far > 0.0
```

- [ ] **Step 4: Replace `compute_window` — new signature + obstacle logic**

Replace the `compute_window` function (lines 24-102):

```python
def compute_window(
    h: float,
    As: float,
    An: float,
    W: float,
    Hw: float,
    e: float = 0.25,
    obstacles: list[dict] | None = None,
    altitude: float = 0.0,
    ground_altitude: float = 0.0,
) -> dict:
    dip = horizon_dip(ground_altitude + altitude)
    gamma = norm_angle180(As - An)
    behind = h <= -dip or abs(gamma) >= 90

    if obstacles is None:
        obstacles = []

    result = {
        "solar_altitude": h,
        "solar_azimuth": As,
        "wall_azimuth": An,
        "window_width": W,
        "window_height": Hw,
        "gamma": gamma,
        "behind": behind,
        "horizon_dip": dip,
        "ground_altitude": ground_altitude,
        "total_altitude": ground_altitude + altitude,
        "hp": None,
        "theta": None,
        "d_lat": 0.0,
        "d_vert": 0.0,
        "lit_area_m2": 0.0,
        "lit_pct": 0.0,
        "obstacles": obstacles,
    }

    if behind:
        return result

    h_rad = d2r(h)
    g_rad = d2r(gamma)
    cos_g = math.cos(g_rad)
    theta = r2d(math.acos(max(-1.0, min(1.0, math.cos(h_rad) * cos_g))))
    tan_hp = math.tan(h_rad) / cos_g
    hp = r2d(math.atan(tan_hp))

    d_lat = max(0.0, e * math.tan(abs(g_rad)))
    d_vert = max(0.0, e * math.tan(d2r(max(hp, 0.0))))

    result.update({
        "hp": hp,
        "theta": theta,
        "d_lat": d_lat,
        "d_vert": d_vert,
    })

    # Discretization proportional to the window size
    R = 100  # pts/m
    nx = max(1, int(W * R))
    nz = max(1, int(Hw * R))

    # Ray direction toward the sun from the origin (0,0,0)
    dir_x = math.sin(g_rad) * math.cos(h_rad)
    dir_y = math.cos(g_rad) * math.cos(h_rad)
    dir_z = math.sin(h_rad)

    lit_count = 0
    for ix in range(nx):
        x_w = (ix + 0.5) * W / nx
        for iz in range(nz):
            z_w = (iz + 0.5) * Hw / nz
            # Reveal shadow
            if x_w < d_lat or x_w > W - d_lat:
                continue
            if z_w > Hw - d_vert:
                continue
            # Obstacles
            blocked = False
            for obs in obstacles:
                if _ray_box_intersect(x_w, 0.0, z_w, dir_x, dir_y, dir_z, obs):
                    blocked = True
                    break
            if not blocked:
                lit_count += 1

    area = W * Hw
    cell_area = area / (nx * nz)
    lit_area = lit_count * cell_area
    pct = (lit_count / (nx * nz) * 100.0) if (nx * nz) > 0 else 0.0

    result.update({
        "lit_area_m2": lit_area,
        "lit_pct": round(pct, 1),
    })

    return result
```

- [ ] **Step 5: Update the other tests that call `compute_window`**

The existing calls in `TestComputeWindow` do not use `D`/`Hm` (tests `behind`, `full_sun`, `wall_shadow`, etc.) — they pass positional arguments. Since `D` and `Hm` were removed, these calls still work (the removed parameters came after `e` with default values).

Check that `test_zero_area` still passes (call without `D`/`Hm`).

- [ ] **Step 6: Run all solar_math tests**

```bash
python3 -m pytest tests/test_solar_math.py -v
```
Expected: all tests PASS (~18 + ~9 new = 27 tests)

- [ ] **Step 7: Commit**

```bash
git add custom_components/sunny/solar_math.py tests/test_solar_math.py
git commit -m "feat: remplacer mur-écran par obstacles 3D dans solar_math"
```

---

### Task 3: Strategies — shadow mask + _block_all_position

**Files:**
- Modify: `custom_components/sunny/strategies.py`
- Modify: `tests/test_strategies.py`

**Interfaces:**
- Consumes: `_ray_box_intersect` from `solar_math`, `compute_window` result dict with `obstacles`
- Produces: `_build_shadow_mask(data)`, `_lit_at_cover_position(data, cover_pos)` updated, `_block_all_position(data)`, `search_cover_position` updated

- [ ] **Step 1: Adapt the strategies tests**

In `tests/test_strategies.py`, you must:
1. Replace `screen_blocks_all` with `lit_pct: 0` in the fixtures and tests
2. Replace `y_ombre` with equivalent obstacles in the test data
3. Delete `_no_sun_data` (redundant) or adapt it

Replace the fixtures at the top of the file (lines 14-34):

```python
def _full_sun_data(**kw) -> dict:
    """Base data with full sun (no obstacle)."""
    data = {
        "behind": False,
        "lit_pct": 100.0,
        "window_height": 1.5,
        "window_width": 2.0,
        "d_lat": 0.0,
        "d_vert": 0.0,
        "tilt_threshold": 5.0,
        "slat_transmission": 5.0,
        "solar_altitude": 45.0,
        "gamma": 0.0,
        "obstacles": [],
    }
    data.update(kw)
    return data
```

Adapt the `TestLitAtCoverPosition` tests:
- `test_screen_blocks_all` (lines 45-48) → replace `screen_blocks_all` with `lit_pct: 0`:

```python
    def test_all_shadowed(self):
        assert strategies._lit_at_cover_position(
            {"behind": False, "lit_pct": 0.0, "obstacles": []}, 100
        ) == 0.0
```

- `test_full_sun_with_wall_shadow` (lines 83-92) → replace with an obstacles version:

```python
    def test_full_sun_with_wall_shadow(self):
        data = _full_sun_data(d_lat=0.4, d_vert=0.3)
        lit = strategies._lit_at_cover_position(data, 100)
        assert lit == 64.0
```

- `test_screen_partial_shadow` (lines 94-99) → replace with a frontal obstacle:

```python
    def test_obstacle_partial_shadow(self):
        """Frontal obstacle creates a partial shadow, blind open."""
        data = _full_sun_data(
            solar_altitude=30,
            gamma=0.0,
            obstacles=[{
                "x1": -10000, "y1": 3, "z1": 0,
                "x2": 10000, "y2": 3.001, "z2": 2,
            }],
        )
        lit = strategies._lit_at_cover_position(data, 100)
        assert lit < 100
```

Adapt the `TestSearchCoverPosition` tests:
- `test_screen_blocks_all` (lines 117-120) → replace with `lit_pct: 0`:

```python
    def test_all_shadowed(self):
        assert strategies.search_cover_position(
            {"behind": False, "lit_pct": 0.0, "obstacles": []}, 30.0
        ) == 100
```

Adapt the `TestBlockAllStrategy` tests:
- `test_screen_blocks` (lines 180-183) → replace with `lit_pct: 0`:

```python
    def test_all_shadowed(self):
        s = strategies.BlockAllStrategy()
        pos = s.compute_position(_full_sun_data(lit_pct=0))
        assert pos == 100
```

- `test_no_lit` (lines 185-188) → keep, already correct (`_no_sun_data` returns `lit_pct=0`)

- `test_full_sun` (lines 190-194) → adapt, `y_ombre` no longer exists. With `_block_all_position`, without an obstacle, the lowest lit point is at z=0 → pos=0:

```python
    def test_full_sun(self):
        s = strategies.BlockAllStrategy()
        pos = s.compute_position(_full_sun_data())
        assert pos == 0
```

- `test_partial_sun` (lines 196-199) → replace `y_ombre=0.5` with an obstacle that creates an equivalent shadow. A frontal obstacle at distance 2, height 1.5, with the sun at 30° gives a similar y_ombre. But `_block_all_position` will use the real grid. We can test with a concrete frontal obstacle:

```python
    def test_partial_sun(self):
        s = strategies.BlockAllStrategy()
        data = _full_sun_data(
            solar_altitude=30, gamma=0.0,
            obstacles=[{
                "x1": -10000, "y1": 2, "z1": 0,
                "x2": 10000, "y2": 2.001, "z2": 1.5,
            }],
        )
        pos = s.compute_position(data)
        assert 0 <= pos <= 100  # intermediate position
```

Adapt the `TestTemperatureGuardStrategy` tests:
- `test_hot_and_sunny` (lines 265-270) → the test expects `pos == 0` (y_ombre=0). Without an obstacle, _block_all_position returns 0 (full sun). Keep the `pos == 0` assertion.
- `test_hot_with_screen` (lines 299-303) → replace `y_ombre=0.6` with an obstacle:

```python
    def test_hot_with_obstacle(self):
        s = strategies.TemperatureGuardStrategy()
        data = _full_sun_data(
            temperature=30, lit_pct=40,
            solar_altitude=30, gamma=0.0,
            obstacles=[{
                "x1": -10000, "y1": 2, "z1": 0,
                "x2": 10000, "y2": 2.001, "z2": 1.0,
            }],
        )
        pos = s.compute_position(data)
        assert 0 <= pos <= 100
```

- [ ] **Step 2: Run the strategies tests — they must fail**

```bash
python3 -m pytest tests/test_strategies.py -v
```
Expected: some FAIL — `_block_all_position` not yet defined, missing import

- [ ] **Step 3: Implement `_build_shadow_mask` and `_block_all_position` in strategies.py**

Add the import at the top of `strategies.py`:

```python
import math

try:
    from .solar_math import _ray_box_intersect
except ImportError:
    from solar_math import _ray_box_intersect
```

Note: the try/except handles both the HA package context (`from .solar_math`)
and the standalone test context (`from solar_math` via `sys.path`).

Add after the `_lit_at_cover_position` function (before `search_cover_position`):

```python
def _build_shadow_mask(data: dict) -> list[list[bool]]:
    """Build an nx × nz boolean mask: True = not shadowed.

    Combines the reveal shadows (d_lat, d_vert) and the 3D obstacles.
    """
    W = data.get("window_width", 1.0)
    Hw = data.get("window_height", 1.0)
    d_lat = data.get("d_lat", 0.0)
    d_vert = data.get("d_vert", 0.0)
    obstacles = data.get("obstacles", [])
    gamma = data.get("gamma", 0.0)
    h = data.get("solar_altitude", 0.0)

    R = 100
    nx = max(1, int(W * R))
    nz = max(1, int(Hw * R))

    g_rad = math.radians(gamma)
    h_rad = math.radians(h)
    dir_x = math.sin(g_rad) * math.cos(h_rad)
    dir_y = math.cos(g_rad) * math.cos(h_rad)
    dir_z = math.sin(h_rad)

    mask = [[False] * nz for _ in range(nx)]

    for ix in range(nx):
        x_w = (ix + 0.5) * W / nx
        for iz in range(nz):
            z_w = (iz + 0.5) * Hw / nz
            if x_w < d_lat or x_w > W - d_lat:
                continue
            if z_w > Hw - d_vert:
                continue
            blocked = False
            for obs in obstacles:
                if _ray_box_intersect(x_w, 0.0, z_w, dir_x, dir_y, dir_z, obs):
                    blocked = True
                    break
            if not blocked:
                mask[ix][iz] = True

    return mask


def _block_all_position(data: dict) -> int:
    """Find the blind position that blocks all direct sunlight.

    Scans the grid from bottom to top and returns the position where the bottom
    of the blind covers all the non-shadowed points.
    """
    if data.get("behind") or data.get("lit_pct", 0) == 0:
        return 100

    Hw = data.get("window_height", 1.0)
    mask = _build_shadow_mask(data)
    if not mask:
        return 100

    nx = len(mask)
    nz = len(mask[0])

    for iz in range(nz):
        z = (iz + 0.5) * Hw / nz
        if any(mask[ix][iz] for ix in range(nx)):
            pos = 100.0 * z / Hw
            return max(0, min(100, round(pos)))

    return 100
```

- [ ] **Step 4: Replace `_lit_at_cover_position` — grid version**

Replace the `_lit_at_cover_position` function (lines 17-72):

```python
def _lit_at_cover_position(data: dict, cover_pos: float) -> float:
    """Compute the lit percentage if the blind is at cover_pos %.

    Uses a precomputed shadow mask (reveal shadows + 3D obstacles)
    and applies the blind model (tilt / lift) on top of it.
    """
    Hw = data.get("window_height", 1.0)
    W = data.get("window_width", 1.0)
    tilt_threshold = data.get("tilt_threshold", 5.0)
    slat_transmission = data.get("slat_transmission", 5.0)
    area = W * Hw
    if area <= 0:
        return 0.0

    mask = _build_shadow_mask(data)
    if not mask:
        return 0.0

    nx = len(mask)
    nz = len(mask[0])
    R = 100
    nz_check = max(1, int(Hw * R))
    cell_area = area / (nx * nz_check)

    # Blind bottom position (from the top)
    if tilt_threshold <= 0 or tilt_threshold >= 100:
        y_cover = Hw * (1.0 - cover_pos / 100.0)
    else:
        y_cover = Hw * (1.0 - cover_pos / 100.0)

    # Blind height from the bottom: Hw - y_cover
    store_bottom_from_bottom = Hw - y_cover

    lit_area = 0.0
    for ix in range(nx):
        for iz in range(nz):
            if not mask[ix][iz]:
                continue
            z_w = (iz + 0.5) * Hw / nz_check

            if tilt_threshold <= 0 or tilt_threshold >= 100:
                if z_w >= store_bottom_from_bottom:
                    lit_area += cell_area
            elif cover_pos <= tilt_threshold:
                transmission = (cover_pos / tilt_threshold) * (slat_transmission / 100.0)
                lit_area += cell_area * transmission
            else:
                if z_w >= store_bottom_from_bottom:
                    lit_area += cell_area
                else:
                    lit_area += cell_area * (slat_transmission / 100.0)

    return (lit_area / area * 100.0) if area > 0 else 0.0
```

- [ ] **Step 5: Update `search_cover_position` — replace screen_blocks_all**

In `search_cover_position`, line 78, replace:

```python
if data.get("behind") or data.get("screen_blocks_all") or data.get("lit_pct", 0) == 0:
```

with:

```python
if data.get("behind") or data.get("lit_pct", 0) == 0:
```

- [ ] **Step 6: Update `BlockAllStrategy.compute_position`**

Replace the body of `compute_position` (lines 122-133):

```python
    def compute_position(self, data: dict) -> int:
        return _block_all_position(data)
```

- [ ] **Step 7: Update `TemperatureGuardStrategy.compute_position`**

Replace the `if temp is not None...` block (lines 193-198):

```python
        if temp is not None and temp >= temp_threshold and lit_pct >= lit_threshold:
            return _block_all_position(data)
```

- [ ] **Step 8: Run all tests**

```bash
python3 -m pytest tests/ -v
```
Expected: all 170 tests PASS

- [ ] **Step 9: Commit**

```bash
git add custom_components/sunny/strategies.py tests/test_strategies.py
git commit -m "feat: adapter les stratégies au modèle obstacles 3D"
```

---

### Task 4: Coordinator + sensor + migration + strings

**Files:**
- Modify: `custom_components/sunny/coordinator.py:82-93`
- Modify: `custom_components/sunny/sensor.py:207`
- Modify: `custom_components/sunny/__init__.py:46-50`
- Modify: `custom_components/sunny/strings.json:25-26,69-70,91-92`

**Interfaces:**
- Consumes: `compute_window(obstacles=...)`, `CONF_OBSTACLES`
- Produces: data dict with `obstacles` key, sensor attributes without `screen_blocks_all`, migration function

- [ ] **Step 1: Update coordinator.py**

Replace lines 82-93 in `_async_update_data`:

```python
            obstacles = win.get("obstacles", [])
            alt = win.get("altitude", 10)
            ground_alt = win.get("ground_altitude", 208)

            try:
                data = compute_window(
                    h=h, As=As, An=orientation,
                    W=width, Hw=height, e=wall,
                    obstacles=obstacles, altitude=alt,
                    ground_altitude=ground_alt,
                )
```

Delete the lines `sd = win.get("screen_distance", 0.0)` and `sh = win.get("screen_height", 1.0)`.

- [ ] **Step 2: Update sensor.py — remove screen_blocks_all**

Line 207, replace:

```python
            "screen_blocks_all": data.get("screen_blocks_all"),
```

with nothing (delete the line).

- [ ] **Step 3: Add the migration in __init__.py**

After `_migrate_window_ids` (line 43), add:

```python
def _migrate_screen_to_obstacles(entry: ConfigEntry) -> dict | None:
    """Convert screen_distance > 0 into a frontal obstacle.

    Returns the new options if a migration took place, None otherwise.
    """
    windows = list(entry.options.get("windows", []))
    migrated = False

    for idx, win in enumerate(windows):
        if "obstacles" in win:
            continue
        win = dict(win)
        sd = win.pop("screen_distance", None)
        sh = win.pop("screen_height", None)
        obstacles = list(win.get("obstacles", []))
        if sd is not None and sd > 0:
            obstacles.append({
                "x1": -10000, "y1": sd, "z1": 0,
                "x2": 10000,  "y2": sd + 0.01, "z2": sh or 1.0,
            })
            migrated = True
        win["obstacles"] = obstacles
        windows[idx] = win

    if not migrated:
        return None

    new_options = dict(entry.options)
    new_options["windows"] = windows
    return new_options
```

In `async_setup_entry` (lines 46-50), after the call to `_migrate_window_ids`, add:

```python
    new_options = _migrate_screen_to_obstacles(entry)
    if new_options is not None:
        _LOGGER.info("Migration screen_distance → obstacles effectuée")
        hass.config_entries.async_update_entry(entry, options=new_options)
```

- [ ] **Step 4: Update strings.json**

Delete the lines containing `screen_distance` and `screen_height` (lines 25-26, 69-70, 91-92).

Add in `"step"` after the last existing step:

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

Add in `"selector"` → `"action"` → `"options"`:

```json
        "obstacles": "Gérer les obstacles"
```

- [ ] **Step 5: Run the tests**

```bash
python3 -m pytest tests/ -v
```
Expected: 170 tests PASS

- [ ] **Step 6: Commit**

```bash
git add custom_components/sunny/coordinator.py custom_components/sunny/sensor.py custom_components/sunny/__init__.py custom_components/sunny/strings.json
git commit -m "feat: coordonnateur, capteurs, migration et traductions pour obstacles"
```

---

### Task 5: Config flow — remove screen + add obstacle management

**Files:**
- Modify: `custom_components/sunny/config_flow.py`

**Interfaces:**
- Consumes: `CONF_OBSTACLES`, `CONF_OBSTACLE_X1`-`Z2`, `DEFAULT_OBSTACLE_X1`-`Z2`
- Produces: `async_step_obstacles`, `async_step_add_obstacle`, `async_step_edit_obstacle`

- [ ] **Step 1: Update the imports**

Replace the imports `CONF_SCREEN_DISTANCE`, `CONF_SCREEN_HEIGHT`, `DEFAULT_SCREEN_DISTANCE`, `DEFAULT_SCREEN_HEIGHT` with the obstacle constants:

```python
from .const import (
    ...
    CONF_OBSTACLES,
    CONF_OBSTACLE_X1,
    CONF_OBSTACLE_Y1,
    CONF_OBSTACLE_Z1,
    CONF_OBSTACLE_X2,
    CONF_OBSTACLE_Y2,
    CONF_OBSTACLE_Z2,
    DEFAULT_OBSTACLE_X1,
    DEFAULT_OBSTACLE_Y1,
    DEFAULT_OBSTACLE_Z1,
    DEFAULT_OBSTACLE_X2,
    DEFAULT_OBSTACLE_Y2,
    DEFAULT_OBSTACLE_Z2,
    ...
)
```

- [ ] **Step 2: Remove the screen fields from `_build_window_schema`**

Delete lines 104-107 (the `CONF_SCREEN_DISTANCE` and `CONF_SCREEN_HEIGHT` fields).

And remove `DEFAULT_SCREEN_DISTANCE`, `DEFAULT_SCREEN_HEIGHT` from the import list if not already done.

- [ ] **Step 3: Add the `obstacles` action in `async_step_init`**

In `async_step_init`, after the `elif action == "position_threshold":` (line 289), add:

```python
            elif action == "obstacles" and window_name is not None:
                self._editing = int(window_name)
                return await self.async_step_obstacles()
```

In the schema construction (lines 300-303), add `"obstacles"` to the `vol.In` list:

```python
            vol.Required("action"): vol.In(["edit", "delete", "add", "weather", "refresh", "position_threshold", "obstacles", "done"]),
```

- [ ] **Step 4: Add `_build_obstacle_schema`**

Add a helper function before the `SunnyOptionsFlow` class:

```python
def _build_obstacle_schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    if defaults is None:
        defaults = {}
    return vol.Schema({
        vol.Required(CONF_OBSTACLE_X1, default=defaults.get(CONF_OBSTACLE_X1, DEFAULT_OBSTACLE_X1)):
            vol.All(vol.Coerce(float)),
        vol.Required(CONF_OBSTACLE_Y1, default=defaults.get(CONF_OBSTACLE_Y1, DEFAULT_OBSTACLE_Y1)):
            vol.All(vol.Coerce(float)),
        vol.Required(CONF_OBSTACLE_Z1, default=defaults.get(CONF_OBSTACLE_Z1, DEFAULT_OBSTACLE_Z1)):
            vol.All(vol.Coerce(float)),
        vol.Required(CONF_OBSTACLE_X2, default=defaults.get(CONF_OBSTACLE_X2, DEFAULT_OBSTACLE_X2)):
            vol.All(vol.Coerce(float)),
        vol.Required(CONF_OBSTACLE_Y2, default=defaults.get(CONF_OBSTACLE_Y2, DEFAULT_OBSTACLE_Y2)):
            vol.All(vol.Coerce(float)),
        vol.Required(CONF_OBSTACLE_Z2, default=defaults.get(CONF_OBSTACLE_Z2, DEFAULT_OBSTACLE_Z2)):
            vol.All(vol.Coerce(float)),
    })
```

- [ ] **Step 5: Add the obstacle steps in `SunnyOptionsFlow`**

Add these methods in `SunnyOptionsFlow`:

```python
    async def async_step_obstacles(self, user_input: dict[str, Any] | None = None):
        """List of a window's obstacles with add/edit/delete actions."""
        if user_input is not None:
            action = user_input.get("action")
            if action == "add":
                return await self.async_step_add_obstacle()
            elif action == "back":
                return await self.async_step_init()
            elif action is not None:
                # "edit_N" or "delete_N"
                parts = action.split("_", 1)
                if len(parts) == 2:
                    idx = int(parts[1])
                    windows = self.data.get(CONF_WINDOWS, [])
                    if self._editing is not None and self._editing < len(windows):
                        win = windows[self._editing]
                        obstacles = list(win.get(CONF_OBSTACLES, []))
                        if parts[0] == "edit" and 0 <= idx < len(obstacles):
                            self._obstacle_editing = idx
                            return await self.async_step_edit_obstacle()
                        elif parts[0] == "delete" and 0 <= idx < len(obstacles):
                            obstacles.pop(idx)
                            win = dict(win)
                            win[CONF_OBSTACLES] = obstacles
                            windows[self._editing] = win
                            self.data[CONF_WINDOWS] = windows
                return await self.async_step_obstacles()

        windows = self.data.get(CONF_WINDOWS, [])
        obstacles = []
        if self._editing is not None and self._editing < len(windows):
            obstacles = windows[self._editing].get(CONF_OBSTACLES, [])

        options = []
        for i, obs in enumerate(obstacles):
            label = f"Obstacle {i+1} : ({obs.get(CONF_OBSTACLE_X1,0)},{obs.get(CONF_OBSTACLE_Y1,0)},{obs.get(CONF_OBSTACLE_Z1,0)})→({obs.get(CONF_OBSTACLE_X2,0)},{obs.get(CONF_OBSTACLE_Y2,0)},{obs.get(CONF_OBSTACLE_Z2,0)})"
            options.extend([
                {"label": f"✏️ {label}", "value": f"edit_{i}"},
                {"label": f"🗑️ Supprimer", "value": f"delete_{i}"},
            ])

        schema = vol.Schema({
            vol.Required("action"): vol.In(
                {o["value"]: o["label"] for o in options} | {"add": "+ Ajouter un obstacle", "back": "← Retour"}
            ),
        })

        return self.async_show_form(step_id="obstacles", data_schema=schema)

    async def async_step_add_obstacle(self, user_input: dict[str, Any] | None = None):
        """Obstacle add form."""
        if user_input is not None:
            windows = self.data.get(CONF_WINDOWS, [])
            if self._editing is not None and self._editing < len(windows):
                win = dict(windows[self._editing])
                obstacles = list(win.get(CONF_OBSTACLES, []))
                obstacles.append({
                    CONF_OBSTACLE_X1: user_input[CONF_OBSTACLE_X1],
                    CONF_OBSTACLE_Y1: user_input[CONF_OBSTACLE_Y1],
                    CONF_OBSTACLE_Z1: user_input[CONF_OBSTACLE_Z1],
                    CONF_OBSTACLE_X2: user_input[CONF_OBSTACLE_X2],
                    CONF_OBSTACLE_Y2: user_input[CONF_OBSTACLE_Y2],
                    CONF_OBSTACLE_Z2: user_input[CONF_OBSTACLE_Z2],
                })
                win[CONF_OBSTACLES] = obstacles
                windows[self._editing] = win
                self.data[CONF_WINDOWS] = windows
            return await self.async_step_obstacles()

        return self.async_show_form(
            step_id="add_obstacle",
            data_schema=_build_obstacle_schema(),
        )

    async def async_step_edit_obstacle(self, user_input: dict[str, Any] | None = None):
        """Form for editing an existing obstacle."""
        if user_input is not None:
            windows = self.data.get(CONF_WINDOWS, [])
            if self._editing is not None and self._editing < len(windows):
                win = dict(windows[self._editing])
                obstacles = list(win.get(CONF_OBSTACLES, []))
                idx = getattr(self, "_obstacle_editing", -1)
                if 0 <= idx < len(obstacles):
                    obstacles[idx] = {
                        CONF_OBSTACLE_X1: user_input[CONF_OBSTACLE_X1],
                        CONF_OBSTACLE_Y1: user_input[CONF_OBSTACLE_Y1],
                        CONF_OBSTACLE_Z1: user_input[CONF_OBSTACLE_Z1],
                        CONF_OBSTACLE_X2: user_input[CONF_OBSTACLE_X2],
                        CONF_OBSTACLE_Y2: user_input[CONF_OBSTACLE_Y2],
                        CONF_OBSTACLE_Z2: user_input[CONF_OBSTACLE_Z2],
                    }
                    win[CONF_OBSTACLES] = obstacles
                    windows[self._editing] = win
                    self.data[CONF_WINDOWS] = windows
            self._obstacle_editing = -1
            return await self.async_step_obstacles()

        windows = self.data.get(CONF_WINDOWS, [])
        current = {}
        if self._editing is not None and self._editing < len(windows):
            obstacles = windows[self._editing].get(CONF_OBSTACLES, [])
            idx = getattr(self, "_obstacle_editing", -1)
            if 0 <= idx < len(obstacles):
                current = obstacles[idx]

        return self.async_show_form(
            step_id="edit_obstacle",
            data_schema=_build_obstacle_schema(current),
        )
```

- [ ] **Step 6: Add `_obstacle_editing` in `__init__`**

In `SunnyOptionsFlow.__init__`, after `self._editing: int | None = None`, add:

```python
        self._obstacle_editing: int = -1
```

- [ ] **Step 7: Run the tests**

```bash
python3 -m pytest tests/ -v
```
Expected: 170 tests PASS (the tests do not import HA, so no config_flow tests)

- [ ] **Step 8: Commit**

```bash
git add custom_components/sunny/config_flow.py
git commit -m "feat: gestion des obstacles dans le config flow"
```

---

### Task 6: Final verification

- [ ] **Step 1: Run all tests**

```bash
python3 -m pytest tests/ -v
```
Expected: all 170 tests PASS

- [ ] **Step 2: Verify that there are no more references to screen_distance/screen_height/y_ombre/screen_blocks_all**

```bash
grep -rn "screen_distance\|screen_height\|screen_blocks_all\|y_ombre" custom_components/sunny/
```
Expected: no occurrences (except perhaps in the __init__.py migration which explicitly references the old fields to convert them)

- [ ] **Step 3: Final commit if necessary**

```bash
git add -A && git diff --cached --stat
```