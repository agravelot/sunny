# Formula for light rays through a window

Here is a complete decomposition of the problem, with the wall reveals (embrasure) and a possible external obstruction.

## Input data

**Sun position** (computed from latitude, date, time):
- **h** = solar elevation (angle above the horizon)
- **As** = solar azimuth (measured from north)

**Wall orientation:**
- **An** = azimuth of the facade normal (perpendicular to the wall, pointing outward)

**Window and wall:**
- W, H = width and height of the window
- e = wall thickness at the window (reveal depth)

**External obstruction (optional):**
- D = horizontal distance window → obstruction
- Hm = height of the top of the obstruction (relative to the reference point chosen on the window)

## 1. Azimuth relative to the facade

**γ = As − An**

If |γ| > 90°, the sun is behind the wall: no direct ray.

## 2. Incidence angle on the glazing

**cos θ = cos h · cos γ**

θ is used to compute the received energy (flux ∝ cos θ, Lambert's law).

## 3. Profile angle (the key to everything else)

**tan hp = tan h / cos γ**

This is the apparent angle of the sun "seen from the side", in the vertical plane perpendicular to the facade. All cast shadows (lintel, screen wall, awning) are computed with this angle.

## 4. Effect of the wall reveals (embrasure)

**Lateral reveals** (mask due to γ) — horizontal cast shadow:
```
d_lat = e · tan γ
W_utile = W − d_lat   (bounded between 0 and W)
```

**Lintel / sill** (mask due to hp) — vertical cast shadow:
```
d_vert = e · tan hp
H_utile = H − d_vert   (bounded between 0 and H)
```

Effectively lit area: **S_utile ≈ W_utile × H_utile**

## 5. External screen wall (distance D, height Hm)

Occlusion condition: the wall blocks the sun if

**hp_limite = arctan(Hm / D)**

- hp < hp_limite → point in the wall's shadow
- hp ≥ hp_limite → the sun passes above it

To know *which part* of the window is lit (from bottom to top), we compute the shadow height projected onto the window plane:

**y_ombre = Hm − D · tan hp**

Any point of the window with y < y_ombre is in shadow; above it, it receives the sun (subject to the masks of §4).

## 6. Synthesis: a point (x, y) of the window receives a direct ray if

1. |γ| < 90°
2. x ∈ W_utile and y ∈ H_utile (not masked by the reveals)
3. y > y_ombre (not masked by the screen wall)

And the received energy is then **E ∝ cos h · cos γ**, otherwise E = 0.

## 7. Cloud influence (optional)

`lit_pct` (§6) is purely geometric: it ignores the weather. A `cloud_factor` (0-100) makes it possible to correct the direct sunlight according to the covered-sky fraction **c** (0-1, from the `cloud_coverage` attribute of the weather entity, otherwise from the condition: `sunny` → 0, `partlycloudy` → 0.5, `cloudy`/`rainy`/`snowy`… → 1):

**lit_pct_effectif = lit_pct × (1 − c · cloud_factor / 100)**

- `cloud_factor = 0` → clouds ignored (default);
- `cloud_factor = 100` → no direct sunlight under a fully overcast sky.

The correction is applied once in the coordinator, before all strategies.

---

You are still missing the formulas to obtain h and As from the latitude/date/time (solar declination, hour angle) — do you want me to add them? I can also build you a small interactive simulator (you enter orientation, dimensions, wall thickness, distance/height of the screen wall, date/time, and it directly computes/draws which part of the window is lit).
