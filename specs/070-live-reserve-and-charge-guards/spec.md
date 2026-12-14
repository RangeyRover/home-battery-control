# Feature Specification: Live Reserve Entity Sync & Charge Guards (`070-live-reserve-and-charge-guards`)

**Feature Branch**: `070-live-reserve-and-charge-guards`  
**Created**: 2026-12-15  
**Status**: Approved by User  

## Problem Statement

Live HAOS overnight history (`2026-12-14` → `2026-12-15`) revealed three operational gaps:

1. **Static Reserve Mismatch**: HBC reads a fixed `CONF_RESERVE_SOC` integer from config flow. When an external HA automation dynamically adjusts `number.powerwall_2_backup_reserve` (e.g. holding `15–30%` overnight and dropping to `5%` during a live Amber spike), HBC's LP solver does not know the live reserve floor and cannot immediately re-solve to export into the newly unlocked capacity.
2. **Speculative Spike-Price Grid Charging**: At `07:10:29` (`Import = $1.89/kWh`) and `07:15:29` (`Import = $0.56/kWh`), HBC entered `CHARGE_GRID` chasing an unbinding `NEAR_REALTIME` (`≤ 30 min`) P5MIN continuation spike forecast that immediately collapsed to `$0.37` → `$0.14`.
3. **Overnight Standby-Drift `CHARGE_GRID` Pulses**: Every hour overnight (`00:56`, `01:28`, `02:39`, `04:14`, `05:32`, `06:35`), Powerwall standby drift nudged SoC to `4.95%` (`0.05%` below the `5.0%` reserve floor), causing the LP's hard lower bound `b[1] >= reserve` to fire a 13-second `-6.39 kW` `CHARGE_GRID` burst.

## Functional Requirements

- **FR-001 (Constants)**: Define in `const.py`:
  - `CONF_RESERVE_SOC_ENTITY = "reserve_soc_entity"`
  - `CONF_MAX_GRID_CHARGE_PRICE = "max_grid_charge_price"`
  - `DEFAULT_MAX_GRID_CHARGE_PRICE = 0.50` (`$/kWh`, `0.0` disables cap)
  - `RESERVE_SOC_DEADBAND_PCT = 0.5` (`%` SoC)
- **FR-002 (Live Reserve Sync)**:
  - Expose optional `CONF_RESERVE_SOC_ENTITY` (`EntitySelector` for `number`, `input_number`, `sensor`) and `CONF_MAX_GRID_CHARGE_PRICE` (`NumberSelector`, `0.0–5.0`, step `0.05`) in Options Flow (with translations in `strings.json` and `translations/en.json`).
  - Subscribe to state changes on `CONF_RESERVE_SOC_ENTITY` in `HBCDataUpdateCoordinator` so live reserve drops (e.g. `20% → 5%` on spike) trigger immediate FSM recalculation.
  - Resolve `effective_reserve_soc` from `CONF_RESERVE_SOC_ENTITY` when configured and numeric (`0..100`), falling back cleanly to static `CONF_RESERVE_SOC` if unset, unavailable, or non-numeric.
- **FR-003 (Max Grid-Charge Price Cap)**:
  - Pass `max_grid_charge_price` into `LinearBatteryController.propose_state_of_charge(...)` (default `0.0` for legacy direct callers; coordinator passes `CONF_MAX_GRID_CHARGE_PRICE` defaulting to `0.50`).
  - For any step `i` where `max_grid_charge_price > 0.0` and `price_buy[i] > max_grid_charge_price` (and `i` is not already in `no_import_steps`), cap grid import to `bounds[g+i] = (0, deficit)` so grid-to-battery charging is blocked while house-load import and solar-to-battery charging remain fully allowed.
  - Track exact per-step reachable stored energy (`reachable[i+1] = min(capacity, reachable[i] + max_charge_i * eta_in)`) when setting `bounds[b+i]` and `guard_deadline_steps` so blocking grid-charge during spikes can never make the LP infeasible when `current < reserve`.
- **FR-004 (Reserve Floor Deadband)**:
  - In `LinearBatteryController.propose_state_of_charge(...)`, when `0 < (reserve - current) <= capacity * (RESERVE_SOC_DEADBAND_PCT / 100.0)` (i.e. within `0.5%` below `reserve_soc`), clamp `effective_reserve = current` so standby drift (e.g. `4.95%` vs `5.0%`) stays quietly in `SELF_CONSUMPTION` without firing `CHARGE_GRID` pulses.

## Acceptance Criteria

1. **Live Reserve Sync**: Coordinator reads live `%` from `reserve_soc_entity` (`20.0` → `5.0`), subscribes to it in `_tracked_entities`, and falls back to static `CONF_RESERVE_SOC` when unavailable.
2. **Spike-Charge Blocked**: Reproducing the `07:10` `$1.89/kWh` import + `$20/kWh` forecast continuation spike scenario produces `SELF_CONSUMPTION` (zero `grid_charge_kwh`) with `max_grid_charge_price = 0.50`, remains feasible even when `current < reserve`, and still allows grid import to cover house load and solar charging.
3. **Standby Drift Deadband**: At `SoC = 4.95%` with `reserve_soc = 5.0%` (and `SoC = 19.7%` with `reserve_soc = 20.0%`), LP stays in `SELF_CONSUMPTION` (zero `CHARGE_GRID`). At `SoC = 15.0%` with `reserve_soc = 20.0%` (genuinely below reserve by `> 0.5%`) and cheap import (`$0.20`), LP still restores reserve normally.
4. **Zero Regressions**: All existing pytest (400+), ruff, ESLint, and JS tests pass.
