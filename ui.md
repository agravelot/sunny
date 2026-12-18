I built a complete interactive simulator. What it does:

**Inputs**: latitude, date, solar hour, facade orientation (compass or free azimuth), window width/height, wall thickness (reveal), and an optional screen wall (distance D + height Hm).

**Computations** (formulas from the previous message):
- Sun position (elevation h, azimuth As) from the Earth's declination
- Azimuth offset γ, incidence angle θ, profile angle hp
- Cast shadow of the lateral reveals and of the lintel (due to the wall thickness)
- Shadow line projected by the external screen wall
- % of glazed area actually lit

**Visualization**: plan view (lateral mask, ray direction) + vertical section (lit part in amber, shaded part in gray-blue), which update in real time.

Two limits to be aware of: the model ignores the equation of time and atmospheric refraction (the hour entered is an approximate solar hour, not legal time) — if you want, I can refine it with the longitude and the time zone to convert a real local time.
