"""Solar computation engine — port of the HTML simulator to Python."""

import math


def d2r(d: float) -> float:
    return d * math.pi / 180


def r2d(r: float) -> float:
    return r * 180 / math.pi


def norm_angle180(a: float) -> float:
    return ((a + 180) % 360 + 360) % 360 - 180


def horizon_dip(altitude_m: float) -> float:
    if altitude_m <= 0:
        return 0.0
    return r2d(math.acos(6371.0 / (6371.0 + altitude_m / 1000.0)))


def _ray_box_intersect(
    px: float,
    py: float,
    pz: float,
    dx: float,
    dy: float,
    dz: float,
    obs: dict,
) -> bool:
    """Axis-aligned ray-box intersection (slab method).

    Return True if the ray starting at (px, py, pz) in direction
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

    # <= and not <: a zero-thickness box (x1==x2, e.g. return wall)
    # gives t_near == t_far; the strict inequality silently ignored it.
    return (
        t_near <= t_far and t_near > 0.0
    )  # t_near > 0 excludes obstacles attached to the facade (wings)


def _normalize_obstacle(obs: dict) -> dict:
    """Normalize an obstacle's keys (UI format ox1… → x1…)."""
    if "x1" in obs:
        # An already normalized dict may be partial (old config or manual
        # input): fill in the missing keys to avoid a KeyError
        # in _ray_box_intersect.
        return {
            "x1": obs.get("x1", 0.0),
            "y1": obs.get("y1", 0.0),
            "z1": obs.get("z1", 0.0),
            "x2": obs.get("x2", 0.0),
            "y2": obs.get("y2", 0.0),
            "z2": obs.get("z2", 0.0),
        }
    mapping = {"x1": "ox1", "y1": "oy1", "z1": "oz1", "x2": "ox2", "y2": "oy2", "z2": "oz2"}
    return {k: obs.get(src, 0.0) for k, src in mapping.items()}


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
    relief_angle: float = 0.0,
) -> dict:
    dip = horizon_dip(ground_altitude + altitude)
    gamma = norm_angle180(As - An)
    behind = (relief_angle > 0 and h < relief_angle) or h <= -dip or abs(gamma) >= 90

    if obstacles is None:
        obstacles = []
    obstacles = [_normalize_obstacle(o) for o in obstacles]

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
        "relief_angle": relief_angle,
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

    result.update(
        {
            "hp": hp,
            "theta": theta,
            "d_lat": d_lat,
            "d_vert": d_vert,
        }
    )

    # Discretization proportional to the window size
    resolution = 100  # pts/m
    nx = max(1, int(W * resolution))
    nz = max(1, int(Hw * resolution))

    # Ray direction towards the sun from the origin (0,0,0)
    dir_x = math.sin(g_rad) * math.cos(h_rad)
    dir_y = math.cos(g_rad) * math.cos(h_rad)
    dir_z = math.sin(h_rad)

    lit_count = 0
    for ix in range(nx):
        x_w = (ix + 0.5) * W / nx
        for iz in range(nz):
            z_w = (iz + 0.5) * Hw / nz
            # Reveal shadow (one side only, the sun side)
            if gamma >= 0:
                if x_w > W - d_lat:
                    continue
            else:
                if x_w < d_lat:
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

    result.update(
        {
            "lit_area_m2": lit_area,
            "lit_pct": round(pct, 1),
        }
    )

    return result
