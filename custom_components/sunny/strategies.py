"""Blind control strategies."""

import math
from abc import ABC, abstractmethod

try:
    from .solar_math import _ray_box_intersect
except ImportError:
    from solar_math import _ray_box_intersect


# HA weather condition → cloud coverage (%) when the weather entity
# does not expose the cloud_coverage attribute (e.g. met.no). The conditions
# not listed (windy, exceptional…) are considered undetermined.
_CONDITION_CLOUD_PCT: dict[str, float] = {
    "sunny": 0.0,
    "clear-night": 0.0,
    "partlycloudy": 50.0,
    "cloudy": 100.0,
    "fog": 100.0,
    "rainy": 100.0,
    "pouring": 100.0,
    "lightning": 100.0,
    "lightning-rainy": 100.0,
    "snowy": 100.0,
    "snowy-rainy": 100.0,
    "hail": 100.0,
}


def _as_float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def cloud_fraction(cloud_coverage, weather_condition) -> float | None:
    """Fraction of covered sky (0-1), or None if undetermined.

    Priority to the weather entity's ``cloud_coverage`` attribute; failing
    that, the condition (``rainy``, ``cloudy``…). None ⇒ no attenuation applied.
    """
    value = _as_float(cloud_coverage)
    if value is not None:
        return max(0.0, min(1.0, value / 100.0))
    if weather_condition in _CONDITION_CLOUD_PCT:
        return _CONDITION_CLOUD_PCT[weather_condition] / 100.0
    return None


def apply_cloud_factor(
    lit_pct: float,
    cloud_factor,
    cloud_coverage,
    weather_condition,
) -> float:
    """Reduce the estimated direct sunlight according to cloud coverage.

    ``cloud_factor`` (0-100) is the cloud influence: 0 ignores them, 100
    cancels all direct sunlight under a fully covered sky. Sunlight is purely
    geometric; it is here that it is corrected for clouds, once for all
    strategies.
    """
    factor = _as_float(cloud_factor)
    if not factor or factor <= 0:
        return lit_pct
    fraction = cloud_fraction(cloud_coverage, weather_condition)
    if fraction is None:
        return lit_pct
    return lit_pct * (1.0 - fraction * factor / 100.0)


class BaseStrategy(ABC):
    """Base class for a control strategy."""

    name: str
    label: str = ""

    @abstractmethod
    def compute_position(self, data: dict) -> int:
        """Compute the blind's desired position (0=closed, 100=open)."""


def _lit_at_cover_position(
    data: dict, cover_pos: float, mask: list[list[bool]] | None = None
) -> float:
    """Compute the lighting percentage if the blind is at cover_pos %.

    Use a precomputed shadow mask (reveal shadows + 3D obstacles)
    and apply the blind model (tilt / lift) on top. `mask` allows
    reusing an already built mask (searches call it in a loop).
    """
    Hw = data.get("window_height", 1.0)
    W = data.get("window_width", 1.0)
    tilt_threshold = data.get("tilt_threshold", 5.0)
    slat_transmission = data.get("slat_transmission", 5.0)
    area = W * Hw
    if area <= 0:
        return 0.0

    if data.get("behind") or data.get("lit_pct", 0) == 0:
        return 0.0

    mask = mask if mask is not None else _build_shadow_mask(data)
    if not mask:
        return 0.0

    nx = len(mask)
    nz = len(mask[0])
    cell_area = area / (nx * nz)

    # Blind bottom position (from the top)
    if tilt_threshold <= 0 or tilt_threshold >= 100:
        y_cover = Hw * (1.0 - cover_pos / 100.0)
    else:
        effective_pos = (cover_pos - tilt_threshold) / (100.0 - tilt_threshold) * 100.0
        y_cover = Hw * (1.0 - effective_pos / 100.0)

    # Blind height from the bottom: Hw - y_cover
    store_bottom_from_bottom = Hw - y_cover

    lit_area = 0.0
    for ix in range(nx):
        for iz in range(nz):
            if not mask[ix][iz]:
                continue
            z_w = (iz + 0.5) * Hw / nz

            if tilt_threshold <= 0 or tilt_threshold >= 100:
                if z_w < store_bottom_from_bottom:
                    lit_area += cell_area
            elif cover_pos <= tilt_threshold:
                transmission = (cover_pos / tilt_threshold) * (slat_transmission / 100.0)
                lit_area += cell_area * transmission
            else:
                if z_w < store_bottom_from_bottom:
                    lit_area += cell_area
                else:
                    lit_area += cell_area * (slat_transmission / 100.0)

    return (lit_area / area * 100.0) if area > 0 else 0.0


def _build_shadow_mask(data: dict) -> list[list[bool]]:
    """Build a boolean nx × nz mask: True = not shaded.

    Combine the reveal shadows (d_lat, d_vert) and the 3D obstacles.
    """
    W = data.get("window_width", 1.0)
    Hw = data.get("window_height", 1.0)
    d_lat = data.get("d_lat", 0.0)
    d_vert = data.get("d_vert", 0.0)
    obstacles = data.get("obstacles", [])
    gamma = data.get("gamma", 0.0)
    h = data.get("solar_altitude", 0.0)

    resolution = 100
    nx = max(1, int(W * resolution))
    nz = max(1, int(Hw * resolution))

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
            if gamma >= 0:
                if x_w > W - d_lat:
                    continue
            else:
                if x_w < d_lat:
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

    Scan the grid from bottom to top and return the position where the
    bottom of the blind covers all unshaded points.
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


def search_cover_position(data: dict, target_pct: float) -> int:
    """Optimized binary search (5% + binary) for the blind position
    giving at least target_pct % of sunlight. Return 0-100."""
    if data.get("behind") or data.get("lit_pct", 0) == 0:
        return 100

    # The shadow mask depends only on the window data: constant
    # throughout the search. It is computed once and passed to the
    # calls instead of rebuilding it (~28×/window/refresh).
    mask = _build_shadow_mask(data)

    # Step 1: scan in 5 % steps
    lo, hi = 100, 0
    found = False
    prev_lit = _lit_at_cover_position(data, 0, mask)
    if prev_lit >= target_pct:
        return 0  # even fully closed, enough light (rare case)

    for p in range(5, 101, 5):
        lit = _lit_at_cover_position(data, p, mask)
        if prev_lit < target_pct <= lit:
            lo, hi = p - 5, p
            found = True
            break
        prev_lit = lit

    if not found:
        # Target unreachable: the maximum light (blind open) is below
        # target_pct. Opening wide gives the maximum available; closing
        # would go against the strategy's intent.
        return 100

    # Step 2: binary search in [lo, hi] to find the minimum >= target_pct
    for _ in range(8):
        mid = (lo + hi) / 2.0
        lit = _lit_at_cover_position(data, mid, mask)
        if lit >= target_pct:
            hi = mid
        else:
            lo = mid

    return min(100, max(0, round((lo + hi) / 2.0)))


def search_cover_position_max(data: dict, max_pct: float) -> int:
    """Search the most open position whose lighting stays ≤ max_pct.

    Unlike search_cover_position (which guarantees AT LEAST target_pct),
    this variant caps sunlight: close just enough to never
    exceed max_pct. Return 0-100."""
    if data.get("behind") or data.get("lit_pct", 0) == 0:
        return 100

    # Constant mask during the search: computed once (cf. above).
    mask = _build_shadow_mask(data)

    # Even fully open, we stay under the ceiling: open wide.
    if _lit_at_cover_position(data, 100, mask) <= max_pct:
        return 100

    # Even fully closed, we exceed the ceiling: cannot do better.
    if _lit_at_cover_position(data, 0, mask) > max_pct:
        return 0

    # Step 1: scan in 5 % steps to locate the crossing.
    lo, hi = 0, 100
    for p in range(5, 101, 5):
        if _lit_at_cover_position(data, p, mask) > max_pct:
            lo, hi = p - 5, p
            break

    # Step 2: binary search for the most open position ≤ max_pct.
    for _ in range(8):
        mid = (lo + hi) / 2.0
        if _lit_at_cover_position(data, mid, mask) <= max_pct:
            lo = mid
        else:
            hi = mid

    return min(100, max(0, round(lo)))


def compute_glare_flags(
    groups: list[list[str]],
    tiers: dict[str, int],
    open_margins: dict[str, bool],
    close_margins: dict[str, bool],
) -> dict[str, dict[str, bool]]:
    """Compute the can_open / can_close flags for the anti-glare priority.

    Tier 0 = no direct sunlight, tier 1 = direct sunlight.

    - Opening: a tier 0 window always opens; a tier 1 window
      opens only when no tier 0 window in its group has margin.
    - Closing: a tier 1 window always closes; a tier 0 window
      closes only when no tier 1 window in its group has margin.
    """
    flags: dict[str, dict[str, bool]] = {}
    for group in groups:
        tier0 = [n for n in group if tiers.get(n, 0) == 0]
        tier1 = [n for n in group if tiers.get(n, 0) == 1]
        tier0_saturated_open = all(not open_margins.get(n, False) for n in tier0)
        tier1_saturated_close = all(not close_margins.get(n, False) for n in tier1)
        for name in group:
            tier = tiers.get(name, 0)
            flags[name] = {
                "can_open": tier == 0 or tier0_saturated_open,
                "can_close": tier == 1 or tier1_saturated_close,
            }
    return flags


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------


class BlockAllStrategy(BaseStrategy):
    """Block all direct sunlight — summer / heatwave."""

    name = "block_all"
    label = "Bloquer tout soleil direct (été/canicule)"

    def compute_position(self, data: dict) -> int:
        return _block_all_position(data)


class WinterPassiveStrategy(BaseStrategy):
    """Passive solar heating — winter: open if sun, closed otherwise."""

    name = "winter_passive"
    label = "Chauffage passif hiver (soleil=ouvert, sinon=fermé)"

    def compute_position(self, data: dict) -> int:
        lit_pct = data.get("lit_pct", 0)
        if lit_pct > 0:
            return 100
        return 0


class ProportionalStrategy(BaseStrategy):
    """Proportional to sunlight: the more sun, the more it closes."""

    name = "proportional"
    label = "Proportionnel à l'ensoleillement"

    def compute_position(self, data: dict) -> int:
        lit_pct = data.get("lit_pct", 0)
        if lit_pct == 0:
            return 100
        pos = 100.0 - lit_pct
        return min(100, max(0, round(pos)))


class ThresholdStrategy(BaseStrategy):
    """Simple threshold: closes above a threshold, opens below."""

    name = "threshold"
    label = "Seuil (ferme si ensoleillé, ouvre si ombre)"

    def compute_position(self, data: dict) -> int:
        high = data.get("strategy_high", 50.0)
        low = data.get("strategy_low", 20.0)
        lit_pct = data.get("lit_pct", 0)
        if lit_pct >= high:
            return 0  # closed
        if lit_pct <= low:
            return 100  # open
        # intermediate zone: linear interpolation
        ratio = (lit_pct - low) / (high - low)
        return round(100.0 - ratio * 100.0)


class TemperatureGuardStrategy(BaseStrategy):
    """Temperature guard: closes if it is hot AND there is sun."""

    name = "temperature_guard"
    label = "Garde-fou température (chaud+soleil=fermé)"

    def compute_position(self, data: dict) -> int:
        temp = data.get("temperature")
        lit_pct = data.get("lit_pct", 0)
        temp_threshold = data.get("temp_threshold", 28.0)
        lit_threshold = data.get("lit_threshold", 20.0)
        if temp is not None and temp >= temp_threshold and lit_pct >= lit_threshold:
            return _block_all_position(data)
        return 100


class PrivacyNightStrategy(BaseStrategy):
    """Night privacy: closes at night, leaves open during the day."""

    name = "privacy_night"
    label = "Intimité nocturne (fermé la nuit)"

    def compute_position(self, data: dict) -> int:
        h = data.get("solar_altitude", 0)
        if h is not None and h < 0:
            return 0
        return 100


class TargetIlluminationStrategy(BaseStrategy):
    """Precise sunlight target: maintains a given lighting %."""

    name = "target_illumination"
    label = "Cible d'ensoleillement"

    def compute_position(self, data: dict) -> int:
        target = data.get("target_illumination", 30.0)
        return search_cover_position(data, target)


class MaxIlluminationStrategy(BaseStrategy):
    """Sunlight ceiling: closes to never exceed a given %."""

    name = "max_illumination"
    label = "Ensoleillement maximal (plafond, ne pas dépasser)"

    def compute_position(self, data: dict) -> int:
        target = data.get("max_illumination", 30.0)
        return search_cover_position_max(data, target)


class AlwaysClosedStrategy(BaseStrategy):
    """Always closed — thermal insulation, extended absence."""

    name = "always_closed"
    label = "Toujours fermé"

    def compute_position(self, data: dict) -> int:
        return 0


class AlwaysOpenStrategy(BaseStrategy):
    """Always open — maximum natural light."""

    name = "always_open"
    label = "Toujours ouvert"

    def compute_position(self, data: dict) -> int:
        return 100


class LuxTargetStrategy(BaseStrategy):
    """Indoor lux sensor regulation — threshold + hysteresis + fixed step."""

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


class LuxTargetGlareStrategy(BaseStrategy):
    """Anti-glare lux regulation — priority to windows without direct sunlight.

    The can_open / can_close flags are computed by the coordinator for the
    group of windows sharing a lux sensor:
    - opening: windows without direct sunlight first
    - closing: sunlit windows first
    """

    name = "lux_target_glare"
    label = "Cible lux anti-éblouissement (priorité sans soleil direct)"

    def compute_position(self, data: dict) -> int:
        lux = data.get("lux_value")
        cur = data.get("current_position", 100)
        high = data.get("lux_high", 5000)
        low = data.get("lux_low", 3000)
        step = data.get("lux_step", 10)
        can_open = data.get("can_open", True)
        can_close = data.get("can_close", True)

        if lux is None:
            return cur

        if lux > high and can_close:
            return max(0, cur - step)
        if lux < low and can_open:
            return min(100, cur + step)
        return cur


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

STRATEGIES: dict[str, BaseStrategy] = {
    "winter_passive": WinterPassiveStrategy(),
    "proportional": ProportionalStrategy(),
    "threshold": ThresholdStrategy(),
    "temperature_guard": TemperatureGuardStrategy(),
    "privacy_night": PrivacyNightStrategy(),
    "target_illumination": TargetIlluminationStrategy(),
    "max_illumination": MaxIlluminationStrategy(),
    "block_all": BlockAllStrategy(),
    "always_closed": AlwaysClosedStrategy(),
    "always_open": AlwaysOpenStrategy(),
    "lux_target": LuxTargetStrategy(),
    "lux_target_glare": LuxTargetGlareStrategy(),
}

STRATEGY_OPTIONS = {k: v.label for k, v in STRATEGIES.items()}


def get_strategy(name: str) -> BaseStrategy:
    return STRATEGIES.get(name, STRATEGIES["block_all"])
