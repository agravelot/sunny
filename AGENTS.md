# AGENTS.md

## Language

Code comments and documentation are in **English**. User-facing UI strings (`strings.json`, `services.yaml`, entity display names, the simulator's interface) are in **French**. Commit messages can be in French or English.

## Project purpose

Home Assistant custom integration to automatically control blinds/shutters based on sunlight, weather, and season.

## Commands

```bash
python3 -m pytest tests/ -v    # 400 unit tests (solar_math + strategies + coordinator + switch + number + button + services)
ruff check .                   # lint (config in ruff.toml)
ruff format --check .          # formatting
```

GitHub CI also validates HACS (`hacs/action`) and hassfest (`home-assistant/actions/hassfest`), and runs both ruff commands. No typecheck, no build. Pre-commit runs `ruff --fix` and `ruff-format`.

## Architecture

```
custom_components/sunny/
  __init__.py       # setup entry, window ID migration
  config_flow.py    # ConfigFlow (creation) + OptionsFlow (edit/delete)
  const.py          # constants (CONF_*, DEFAULT_*)
  coordinator.py    # DataUpdateCoordinator, recomputes sunlight for all windows
  manifest.json     # HA / HACS metadata
  sensor.py         # 4 sensors per window (sun, position, strategy, cloud)
  select.py         # 1 strategy selector per window
  number.py         # 3 number entities per window (min_position, max_position, max_illumination)
  button.py         # 1 button entity per window (reset_bounds)
  switch.py         # 1 auto-control switch per window
  solar_math.py     # pure solar geometry calculations (no HA imports)
  strategies.py     # 12 control strategies + glare coordination (compute_position)
  strings.json      # UI translations
  brand/            # HA/HACS brand PNGs (icon + logo, @2x and dark variants)
assets/
  generate_brand.py # regenerates assets/*.svg and custom_components/sunny/brand/*.png
```

- Brand images have **no field in `manifest.json` or `hacs.json`** — HA/HACS render them from `custom_components/sunny/brand/`. Edit `assets/generate_brand.py` and run it (`rsvg-convert` required) rather than editing the PNGs.

- Standard HA pattern: CoordinatorEntity → `_handle_coordinator_update()` reads `coordinator.data[window_name]`
- The coordinator lives in `entry.runtime_data` (set in `async_setup_entry`, removed by HA on unload).
  Service handlers iterate `hass.config_entries.async_loaded_entries(DOMAIN)` and read `runtime_data`
  defensively (`getattr`), because non-loaded entries have no such attribute.
- `weather_entity`/`cloud_factor` are entry **data**, not options. Old entries carrying them in
  options are migrated to `data` on startup.
- Options flow: `SunnyOptionsFlow` extends `OptionsFlowWithReload` — HA reloads the entry
  itself when the flow ends with changed options → entities are recreated. There is **no**
  `add_update_listener`: option writes outside the flow (number/select/button) must update
  the value in place and refresh the coordinator, never reload the entry.
- A window without an `id` at startup triggers automatic migration in `__init__.py` (generates `id` from `cover_entity`)

## unique_id format

```
{entry_id}_{window_id}_{window_name}_{suffix}
```

- `entry_id` = HA ConfigEntry UUID
- `window_id` = `cover_entity` (e.g. `cover.living_room_blind`) — stable, never a positional index
- `window_name` = `win["name"]`
- `suffix` = `sun`, `position`, `strategy`, `cloud`, `strategy_select`, `min_position`, `max_position`, `reset_bounds`, `auto_control`

**Never use a positional index in a unique_id.** If a window is removed, indices shift and remaining entities get desynchronized.

## Manual-intervention detection

The auto-control switch must only turn itself off on a real manual intervention. Some covers (e.g. MQTT/Zigbee2MQTT) publish `current_position` = the **commanded target** immediately, before the cover physically moves. The switch therefore records the position at command time and only accepts arrival after observing actual travel, instead of treating that optimistic sample as arrival or as a manual move. Regression tests: `TestOptimisticTargetReport` in `tests/test_switch.py`.

## Geographic position

The `latitude`/`longitude` fields do **not** exist in window config. The coordinator resolves them dynamically:

- If `zone_entity` is set → `zone.attributes["latitude"]` / `zone.attributes["longitude"]`
- Otherwise → `hass.config.latitude` / `hass.config.longitude`

## Git conventions

- Single branch `main`
- `pull.rebase = true`
- Commit messages: concise, imperative, lowercase (e.g. `fix duplicate unique_id`)

## Tests

- Tests do **not** import Home Assistant (no `homeassistant.*`). `solar_math.py` and `strategies.py` have no HA dependencies.
- Direct import via `sys.path` hack:

  ```python
  SRC = Path(__file__).resolve().parent.parent / "custom_components" / "sunny"
  sys.path.insert(0, str(SRC))
  import solar_math
  ```

- `pytest.ini` enables `asyncio_mode = auto` for potential async tests.
- A file that imports `sunny.*` triggers the package `__init__` (and `coordinator`), so its HA mocks
  must include a subscriptable `DataUpdateCoordinator` (`__class_getitem__`), as the sibling files do.

## References

- `git@github.com:home-assistant/core.git` (branch `dev`): Home Assistant core. APIs, entities, config flows, helpers, loader, etc.
- `git@github.com:home-assistant/developers.home-assistant.git`: official Home Assistant development documentation (Docusaurus).

## Simulator

`simulateur_ensoleillement_fenetre.html` — standalone HTML file (~800 lines) to visualize sunlight. Opens directly in a browser. The solar calculation engine is duplicated in JavaScript — any change to `solar_math.py` must be reflected in the simulator.

## Key calculations

See `FORMULA.md` for full formulas. Summary:

- **Solar position**: `h` (elevation) and `As` (azimuth) via declination + hour angle (simplified model)
- **Azimuth offset**: `γ = As − An`. If `|γ| ≥ 90°` → sun behind the wall
- **Profile angle**: `tan hp = tan h / cos γ` — used for vertical shadows
- **Incidence angle**: `cos θ = cos h · cos γ` — Lambert's law
- **Reveal shadows**: `d_lat = e · tan(γ)`, `d_vert = e · tan(hp)`
- **Screen wall**: `y_ombre = max(0, min(Hw, Hm − D · tan(hp)))`
- **Horizon dip**: `dip = arccos(6371 / (6371 + altitude/1000))` — visible if `h > −dip`
