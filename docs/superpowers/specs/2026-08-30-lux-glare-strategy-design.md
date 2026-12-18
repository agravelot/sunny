# Spec — `lux_target_glare` strategy (anti-glare)

Date: 2026-08-30

## Goal

Multi-blind lux regulation sharing one sensor: favor opening the windows **without direct sunlight** (indirect light) to limit glare, accepting residual glare once the protected windows are saturated. Symmetrical closing: sunlit windows close first.

## Context

Real use case: 3 blinds share the living room lux sensor —

- 2 living room blinds (large one facing west, small living room facing south): `lux_area_id` = living room area
- 1 kitchen blind (facing south): manual `lux_sensors` pointing at the living room sensor (the kitchen has no HA area with a sensor)

The existing `lux_target` moves all blinds by the same step in the same direction on each cycle, without considering the solar exposure specific to each window.

## Strategy (strategies.py — pure, testable without HA)

`LuxTargetGlareStrategy` class:

- `name = "lux_target_glare"`
- `label = "Cible lux anti-éblouissement (priorité sans soleil direct)"`
- Registered in `STRATEGIES` (appears automatically in the per-window select via `STRATEGY_OPTIONS`)

Inputs in `data`:

- Existing: `lux_value`, `current_position`, `lux_high`, `lux_low`, `lux_step`
- New (computed by the coordinator): `can_open`, `can_close`

Logic:

- `lux is None` → current position (unchanged)
- `lux > lux_high` and `can_close` → `max(0, cur - step)`; otherwise current position
- `lux < lux_low` and `can_open` → `min(100, cur + step)`; otherwise current position
- Dead band (`lux_low <= lux <= lux_high`) → current position

## `can_open` / `can_close` flags (coordinator.py)

Per-window tier, hard-coded:

- **Tier 0**: no direct sunlight — `lit_pct == 0` (includes `behind`, already `lit_pct = 0`)
- **Tier 1**: direct sunlight — `lit_pct > 0`

Definitions:

- **Opening**: `can_open = (tier == 0) OR (no tier 0 window of the group has headroom)` where headroom = `previous_desired < max_position`
- **Closing**: `can_close = (tier == 1) OR (no tier 1 window of the group has headroom)` where headroom = `previous_desired > min_position`

Edge cases:

- `previous_desired is None` (1st cycle) → considered **with** headroom
- Window alone in its group → `can_open = can_close = True` (behavior equivalent to `lux_target`)
- `previous_desired` is the value already clamped to min/max from the previous cycle (already stored by the coordinator)

## Grouping (coordinator.py)

- Refactor of `_compute_lux_target_position`: separate the lux resolution/aggregation (returns `lux_value` or None, keeps the existing stale/movement flags) from the position computation
- `_async_update_data` in 2 passes:
  - **Pass 1** (unchanged): solar computation per window (`compute_window` → `lit_pct`, `behind`) + lux resolution/aggregation
  - **Pass 2** (new): for the windows on a lux strategy — union of the windows whose **resolved sensor sets** intersect (handles living room via `lux_area_id` + kitchen via manual `lux_sensors` pointing at the living room sensor), computation of the `can_open`/`can_close` flags, then desired position
- Existing min/max clamp applied after the strategy
- Lux window without a resolved sensor → current fallback (position unchanged, existing warning log kept)

## UX

- No new configuration field: selection via the existing per-window select, reuses `lux_high` / `lux_low` / `lux_step`
- Current `lux_target` intact — zero regression
- HTML simulator not concerned (solar engine unchanged, the strategy sits on top of it)

## Tests (~12 new)

- Pure strategy: gating by `can_open`/`can_close`, ±step, `lux is None`, dead band
- Coordinator: grouping by intersection of resolved sensors (living-room area + manual kitchen in the same group), `lit_pct` tiering, max/min saturation, 1st cycle `None`, fallback without sensor, singleton group

## Out of scope

- Multiple tiers (> 2)
- Configurable tier threshold
- Arbitration of a single moving blind per cycle (the existing `stagger_delay` handles command simultaneity)
