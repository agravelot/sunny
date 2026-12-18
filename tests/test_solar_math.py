"""Unit tests for the solar computation engine."""

import math
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "custom_components" / "sunny"
sys.path.insert(0, str(SRC))

import solar_math


def approx(val: float, digits: int = 4) -> float:
    return round(val, digits)


class TestD2R:
    def test_zero(self):
        assert solar_math.d2r(0) == 0.0

    def test_180(self):
        assert approx(solar_math.d2r(180)) == approx(math.pi)

    def test_90(self):
        assert approx(solar_math.d2r(90)) == approx(math.pi / 2)

    def test_360(self):
        assert approx(solar_math.d2r(360)) == approx(2 * math.pi)

    def test_negative(self):
        assert approx(solar_math.d2r(-90)) == approx(-math.pi / 2)


class TestR2D:
    def test_zero(self):
        assert solar_math.r2d(0) == 0.0

    def test_pi(self):
        assert approx(solar_math.r2d(math.pi)) == 180.0

    def test_pi_over_2(self):
        assert approx(solar_math.r2d(math.pi / 2)) == 90.0

    def test_negative(self):
        assert approx(solar_math.r2d(-math.pi / 2)) == -90.0

    def test_two_pi(self):
        assert approx(solar_math.r2d(2 * math.pi)) == 360.0


class TestNormAngle180:
    def test_zero(self):
        assert solar_math.norm_angle180(0) == 0.0

    def test_190(self):
        assert solar_math.norm_angle180(190) == -170.0

    def test_neg_190(self):
        assert solar_math.norm_angle180(-190) == 170.0

    def test_355(self):
        assert solar_math.norm_angle180(355) == -5.0

    def test_180(self):
        assert solar_math.norm_angle180(180) == -180.0

    def test_neg_180(self):
        assert solar_math.norm_angle180(-180) == -180.0

    def test_540(self):
        assert solar_math.norm_angle180(540) == -180.0

    def test_neg_540(self):
        assert solar_math.norm_angle180(-540) == -180.0

    def test_90(self):
        assert solar_math.norm_angle180(90) == 90.0


class TestHorizonDip:
    def test_zero_altitude(self):
        assert solar_math.horizon_dip(0) == 0.0

    def test_negative_altitude(self):
        assert solar_math.horizon_dip(-10) == 0.0

    def test_200m(self):
        dip = solar_math.horizon_dip(200)
        # ~0.45° for 200m
        assert 0.4 < dip < 0.5

    def test_1000m(self):
        dip = solar_math.horizon_dip(1000)
        # ~1.0° for 1000m
        assert 0.9 < dip < 1.1

    def test_high_altitude(self):
        dip = solar_math.horizon_dip(8848)
        # ~3.0° for the Everest
        assert 2.5 < dip < 3.5


class TestComputeWindow:
    def test_behind_azimuth(self):
        """Sun behind the wall (gamma > 90°)."""
        result = solar_math.compute_window(h=45, As=300, An=180, W=2, Hw=1.5, e=0.25)
        assert result["behind"] is True
        assert result["lit_pct"] == 0.0
        assert result["d_lat"] == 0.0
        assert result["d_vert"] == 0.0

    def test_behind_below_horizon(self):
        """Sun below the horizon."""
        result = solar_math.compute_window(h=-10, As=180, An=180, W=2, Hw=1.5, e=0.25)
        assert result["behind"] is True
        assert result["lit_pct"] == 0.0

    def test_full_sun(self):
        """Full sun, no reveal."""
        result = solar_math.compute_window(h=45, As=180, An=180, W=2, Hw=1.5, e=0)
        assert result["behind"] is False
        assert result["gamma"] == 0.0
        assert approx(result["hp"]) == 45.0
        assert result["d_lat"] == 0.0
        assert result["d_vert"] == 0.0
        assert approx(result["lit_pct"]) == 100.0

    def test_wall_shadow(self):
        """Cast shadow of the reveal."""
        result = solar_math.compute_window(h=45, As=210, An=180, W=2, Hw=1.5, e=0.5)
        # gamma = 30°, d_lat = 0.5 * tan(30°) ≈ 0.289
        assert result["behind"] is False
        assert approx(result["gamma"]) == 30.0
        assert result["d_lat"] > 0
        assert result["d_vert"] > 0
        assert 0 < result["lit_pct"] < 100

    def test_wall_shadow_sun_from_left(self):
        """Negative azimuth (sun to the left of the normal)."""
        result = solar_math.compute_window(h=45, As=150, An=180, W=2, Hw=1.5, e=0.5)
        # gamma = -30°
        assert result["behind"] is False
        assert approx(result["gamma"]) == -30.0
        assert result["d_lat"] > 0
        assert 0 < result["lit_pct"] < 100

    def test_zero_area(self):
        """Zero-size window."""
        result = solar_math.compute_window(h=45, As=180, An=180, W=0, Hw=0, e=0.25)
        assert result["behind"] is False
        assert result["lit_pct"] == 0.0
        assert result["lit_area_m2"] == 0.0

    def test_negative_elevation_above_dip(self):
        """Sun just below the horizon but above the dip."""
        # altitude 500m + ground 1500m = 2000m -> dip ≈ 40'
        # h = -0.5°, dip = 1.44° => h > -dip so NOT behind
        result = solar_math.compute_window(
            h=-0.5,
            As=180,
            An=180,
            W=2,
            Hw=1.5,
            e=0.25,
            altitude=500,
            ground_altitude=1500,
        )
        assert result["behind"] is False

    def test_negative_elevation_below_dip(self):
        """Sun below the horizon dip."""
        # h = -3°, dip ≈ 40' => h < -dip => behind
        result = solar_math.compute_window(
            h=-3,
            As=180,
            An=180,
            W=2,
            Hw=1.5,
            e=0.25,
            altitude=10,
            ground_altitude=208,
        )
        assert result["behind"] is True

    def test_horizontal_sun_equator(self):
        """Sun at the horizon (h=0)."""
        result = solar_math.compute_window(
            h=0,
            As=180,
            An=180,
            W=2,
            Hw=1.5,
            e=0,
        )
        # h=0, dip=0, gamma=0 -> behind if h <= -dip -> 0 <= 0 -> behind
        assert result["behind"] is True

    def test_compute_theta(self):
        """Check the presence and range of theta."""
        result = solar_math.compute_window(h=45, As=180, An=180, W=2, Hw=1.5, e=0)
        assert result["theta"] is not None
        assert 0 <= result["theta"] <= 90

    def test_total_altitude(self):
        """Check the total altitude computation."""
        result = solar_math.compute_window(
            h=45,
            As=180,
            An=180,
            W=2,
            Hw=1.5,
            e=0.25,
            altitude=10,
            ground_altitude=208,
        )
        assert result["total_altitude"] == 218
        assert result["ground_altitude"] == 208

    def test_reveal_shadow_one_side_only(self):
        """The lateral reveal shadow must only be on the sun side, not on both sides."""
        result = solar_math.compute_window(
            h=45,
            As=110,
            An=180,  # gamma = -70°, sun on the left
            W=1.5,
            Hw=1.5,
            e=0.30,
        )
        assert result["behind"] is False
        assert result["gamma"] == -70.0
        assert result["d_lat"] > 0
        # With the symmetric bug: 1.5 - 2*0.824 ≈ -0.15 → 0%
        # With the asymmetric fix: 1.5 - 0.824 = 0.676 → ~19% (d_vert ~0.877)
        assert result["lit_pct"] > 10

    def test_reveal_shadow_symmetry(self):
        """Sun on the left vs sun on the right: lit_pct must be identical."""
        left = solar_math.compute_window(
            h=45,
            As=120,
            An=180,  # gamma = -60°
            W=2,
            Hw=1.5,
            e=0.25,
        )
        right = solar_math.compute_window(
            h=45,
            As=240,
            An=180,  # gamma = +60°
            W=2,
            Hw=1.5,
            e=0.25,
        )
        assert left["behind"] is False
        assert right["behind"] is False
        assert left["lit_pct"] > 0
        assert left["lit_pct"] == right["lit_pct"]


def _frontal_obstacle(distance, height):
    """Build a frontal obstacle equivalent to the former screen wall."""
    return {
        "x1": -10000,
        "y1": distance,
        "z1": 0,
        "x2": 10000,
        "y2": distance + 0.001,
        "z2": height,
    }


class TestObstacles:
    def test_no_obstacles_full_sun(self):
        """No obstacles, full sun."""
        result = solar_math.compute_window(
            h=45,
            As=180,
            An=180,
            W=2,
            Hw=1.5,
            e=0,
            obstacles=[],
        )
        assert result["lit_pct"] == 100.0

    def test_frontal_blocks_all(self):
        """Frontal obstacle blocking the whole window (equivalent to screen_blocks_all)."""
        result = solar_math.compute_window(
            h=5,
            As=180,
            An=180,
            W=2,
            Hw=1.5,
            e=0,
            obstacles=[_frontal_obstacle(5, 2)],
        )
        assert result["behind"] is False
        assert result["lit_pct"] == 0.0

    def test_frontal_partial(self):
        """Partial frontal obstacle (equivalent to screen_partial)."""
        result = solar_math.compute_window(
            h=30,
            As=180,
            An=180,
            W=2,
            Hw=1.5,
            e=0,
            obstacles=[_frontal_obstacle(3, 2)],
        )
        assert result["behind"] is False
        assert 0 < result["lit_pct"] < 100

    def test_frontal_visible(self):
        """Low frontal obstacle, high sun: does not block (equivalent to screen_partial_visible)."""
        result = solar_math.compute_window(
            h=60,
            As=180,
            An=180,
            W=2,
            Hw=1.5,
            e=0,
            obstacles=[_frontal_obstacle(3, 1)],
        )
        assert result["behind"] is False
        assert result["lit_pct"] == 100.0

    def test_frontal_upper_part(self):
        """Frontal obstacle blocks the upper part (equivalent to screen_blocks_upper_part)."""
        result = solar_math.compute_window(
            h=30,
            As=180,
            An=180,
            W=2,
            Hw=1.5,
            e=0,
            obstacles=[_frontal_obstacle(2, 1.5)],
        )
        assert result["behind"] is False
        assert 0 < result["lit_pct"] < 100

    def test_lateral_wing_left_gamma_negative(self):
        """Wing on the left, sun on the left (γ < 0): partial shadow."""
        result = solar_math.compute_window(
            h=45,
            As=150,
            An=180,  # gamma = -30
            W=2,
            Hw=1.5,
            e=0,
            obstacles=[
                {
                    "x1": -10,
                    "y1": 0,
                    "z1": 0,
                    "x2": 0.5,
                    "y2": 3,
                    "z2": 6,
                }
            ],
        )
        assert result["behind"] is False
        assert 0 < result["lit_pct"] < 100

    def test_lateral_wing_left_gamma_positive(self):
        """Wing on the left, sun on the right (γ > 0): no shadow."""
        result = solar_math.compute_window(
            h=45,
            As=210,
            An=180,  # gamma = +30
            W=2,
            Hw=1.5,
            e=0,
            obstacles=[
                {
                    "x1": -10,
                    "y1": 0,
                    "z1": 0,
                    "x2": 0.5,
                    "y2": 3,
                    "z2": 6,
                }
            ],
        )
        assert result["behind"] is False
        assert result["lit_pct"] == 100.0

    def test_lateral_wing_right_gamma_positive(self):
        """Wing on the right, sun on the right (γ > 0): partial shadow."""
        result = solar_math.compute_window(
            h=45,
            As=210,
            An=180,  # gamma = +30
            W=2,
            Hw=1.5,
            e=0,
            obstacles=[
                {
                    "x1": 1.5,
                    "y1": 0,
                    "z1": 0,
                    "x2": 10000,
                    "y2": 3,
                    "z2": 6,
                }
            ],
        )
        assert result["behind"] is False
        assert 0 < result["lit_pct"] < 100

    def test_obstacle_ui_format_keys(self):
        """An obstacle entered via the UI (ox1…) must not crash and must give the
        same result as the canonical format."""
        ui = {"ox1": -10, "oy1": 0, "oz1": 0, "ox2": 0.5, "oy2": 3, "oz2": 6}
        canonical = {"x1": -10, "y1": 0, "z1": 0, "x2": 0.5, "y2": 3, "z2": 6}
        result_ui = solar_math.compute_window(
            h=45,
            As=150,
            An=180,
            W=2,
            Hw=1.5,
            e=0,
            obstacles=[ui],
        )
        result_canonical = solar_math.compute_window(
            h=45,
            As=150,
            An=180,
            W=2,
            Hw=1.5,
            e=0,
            obstacles=[canonical],
        )
        assert result_ui["lit_pct"] == result_canonical["lit_pct"]
        assert 0 < result_ui["lit_pct"] < 100

    def test_zero_thickness_wing_blocks(self):
        """A zero-thickness wing (x1 == x2) must still block the sun."""
        no_obs = solar_math.compute_window(
            h=24.6,
            As=97.01,
            An=165,
            W=1.4,
            Hw=1.9,
            e=0.26,
            obstacles=[],
        )
        result = solar_math.compute_window(
            h=24.6,
            As=97.01,
            An=165,
            W=1.4,
            Hw=1.9,
            e=0.26,
            obstacles=[
                {
                    "x1": -8.34,
                    "y1": 0,
                    "z1": 0,
                    "x2": -8.34,
                    "y2": 8.72,
                    "z2": 8,
                }
            ],
        )
        assert result["lit_pct"] < no_obs["lit_pct"]
        assert result["lit_pct"] == 0.0

    def test_multiple_obstacles_combined(self):
        """Frontal wall + lateral wing: cumulative shadows."""
        result = solar_math.compute_window(
            h=15,
            As=150,
            An=180,  # gamma = -30, low sun on the left
            W=2,
            Hw=1.5,
            e=0,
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
            h=45,
            As=180,
            An=180,
            W=4,
            Hw=3,
            e=0,
            obstacles=[],
        )
        assert approx(result_big["lit_pct"]) == 100.0
        # Small window: must also work
        result_small = solar_math.compute_window(
            h=45,
            As=180,
            An=180,
            W=0.5,
            Hw=0.4,
            e=0,
            obstacles=[],
        )
        assert approx(result_small["lit_pct"]) == 100.0


class TestNormalizeObstacle:
    """Regression: an already-normalized but partial obstacle must not
    raise KeyError in _ray_box_intersect."""

    def test_partial_normalized_dict_is_completed(self):
        obs = solar_math._normalize_obstacle({"x1": 1.0, "y1": 2.0})
        assert obs == {
            "x1": 1.0,
            "y1": 2.0,
            "z1": 0.0,
            "x2": 0.0,
            "y2": 0.0,
            "z2": 0.0,
        }

    def test_partial_obstacle_usable_in_compute_window(self):
        # {"x1":0,"y1":0} alone: without hardening, KeyError on z1…
        result = solar_math.compute_window(
            h=30,
            As=180,
            An=180,
            W=2,
            Hw=1.5,
            e=0,
            obstacles=[{"x1": 0.0, "y1": 0.0}],
        )
        assert "lit_pct" in result

    def test_ui_format_is_normalized(self):
        obs = solar_math._normalize_obstacle(
            {
                "ox1": 1,
                "oy1": 2,
                "oz1": 3,
                "ox2": 4,
                "oy2": 5,
                "oz2": 6,
            }
        )
        assert obs == {"x1": 1, "y1": 2, "z1": 3, "x2": 4, "y2": 5, "z2": 6}


class TestReliefAngle:
    def test_relief_blocks_sun_below(self):
        """Sun below the relief angle → behind."""
        result = solar_math.compute_window(
            h=2,
            As=180,
            An=180,
            W=2,
            Hw=1.5,
            e=0,
            relief_angle=5.0,
        )
        assert result["behind"] is True
        assert result["lit_pct"] == 0.0

    def test_relief_passes_sun_above(self):
        """Sun above the relief angle → not behind."""
        result = solar_math.compute_window(
            h=10,
            As=180,
            An=180,
            W=2,
            Hw=1.5,
            e=0,
            relief_angle=5.0,
        )
        assert result["behind"] is False
        assert result["lit_pct"] > 0

    def test_relief_zero_no_effect(self):
        """relief_angle=0 does not block (backward compatibility)."""
        result = solar_math.compute_window(
            h=0.5,
            As=180,
            An=180,
            W=2,
            Hw=1.5,
            e=0,
            relief_angle=0.0,
        )
        assert result["behind"] is False
        assert result["lit_pct"] > 0

    def test_relief_at_exact_boundary(self):
        """h == relief_angle → not behind (strictly less required)."""
        result = solar_math.compute_window(
            h=5,
            As=180,
            An=180,
            W=2,
            Hw=1.5,
            e=0,
            relief_angle=5.0,
        )
        assert result["behind"] is False

    def test_relief_combined_with_dip(self):
        """relief_angle and horizon dip combined."""
        # altitude 2000m → dip ≈ 1.44°, relief_angle=3
        # h=2 > dip(-1.44) BUT h=2 < relief_angle(3) → behind
        result = solar_math.compute_window(
            h=2,
            As=180,
            An=180,
            W=2,
            Hw=1.5,
            e=0.25,
            altitude=500,
            ground_altitude=1500,
            relief_angle=3.0,
        )
        assert result["behind"] is True
        assert result["lit_pct"] == 0.0

    def test_relief_combined_with_azimuth_block(self):
        """relief_angle AND azimuth behind."""
        result = solar_math.compute_window(
            h=10,
            As=300,
            An=180,
            W=2,
            Hw=1.5,
            e=0.25,
            relief_angle=5.0,
        )
        assert result["behind"] is True  # azimuth block takes priority

    def test_relief_angle_in_result(self):
        """relief_angle is present in the result dict."""
        result = solar_math.compute_window(
            h=45,
            As=180,
            An=180,
            W=2,
            Hw=1.5,
            e=0,
            relief_angle=3.0,
        )
        assert result["relief_angle"] == 3.0

    def test_default_relief_angle_zero(self):
        """The relief_angle default in compute_window is 0."""
        result = solar_math.compute_window(
            h=0.5,
            As=180,
            An=180,
            W=2,
            Hw=1.5,
            e=0,
        )
        assert result["relief_angle"] == 0.0
        assert result["behind"] is False

    def test_relief_blocks_ignores_obstacles(self):
        """When relief blocks, obstacles are not evaluated (early exit)."""
        result = solar_math.compute_window(
            h=3,
            As=180,
            An=180,
            W=2,
            Hw=1.5,
            e=0,
            relief_angle=5.0,
            obstacles=[_frontal_obstacle(1, 10)],
        )
        assert result["behind"] is True
        assert result["lit_pct"] == 0.0
        assert len(result["obstacles"]) == 1

    def test_obstacles_block_when_relief_does_not(self):
        """Sun above the relief but obstacles present → partial shadow."""
        result = solar_math.compute_window(
            h=10,
            As=180,
            An=180,
            W=2,
            Hw=1.5,
            e=0,
            relief_angle=5.0,
            obstacles=[_frontal_obstacle(3, 2)],
        )
        assert result["behind"] is False
        assert 0 < result["lit_pct"] < 100

    def test_relief_and_frontal_obstacle_both_pass(self):
        """Neither relief nor the obstacle block → full sun."""
        result = solar_math.compute_window(
            h=60,
            As=180,
            An=180,
            W=2,
            Hw=1.5,
            e=0,
            relief_angle=3.0,
            obstacles=[_frontal_obstacle(3, 1)],
        )
        assert result["behind"] is False
        assert result["lit_pct"] == 100.0
