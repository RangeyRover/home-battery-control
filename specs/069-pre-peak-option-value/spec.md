# Feature Specification: Pre-Peak Stored-Energy Option Value (`069-pre-peak-option-value`)

**Feature Branch**: `069-pre-peak-option-value`  
**Created**: 2026-12-14  
**Status**: Approved by User  

## Problem Statement

When daytime grid import prices (e.g. `$0.26–$0.30/kWh` at `14:00–15:30`) are close to overnight grid import prices (e.g. `$0.29–$0.31/kWh` at `23:00–05:30`), round-trip efficiency losses (`~10%`) make daytime grid charging appear `1–3¢/kWh` more expensive than buying direct from the grid overnight.

As a result, the LP solver charges only enough energy to survive the forecast evening peak (e.g., stopping at `65.9%` SoC at `15:30`), leaving the battery partially empty entering the `16:00–21:00` peak window. In South Australia (and similar wholesale markets), entering the evening peak partially empty eliminates the battery's **option value**:
- Zero spare capacity to export if the grid experiences an unforecast evening price spike (`$1–$15/kWh`).
- Zero buffer if hot-afternoon AC load exceeds forecast or an outage occurs.
- Meanwhile, the downside of arriving full is minimal (~`1–3¢/kWh`), because any unused energy simply offsets overnight grid imports.

## Goals

1. **Soft Pre-Peak Option Value**: Credit stored energy `b[pre_peak_step]` at the upcoming afternoon peak-entry boundary (default `16:00`, reusing `CONF_GUARD_DAYTIME_DEADLINE`) with a modest soft option value (default **`$0.08/kWh`**, configurable via `CONF_PRE_PEAK_OPTION_VALUE`, `0.0` to disable).
2. **Economic Guardrail (Not a Hard Constraint)**:
   - When daytime prices are within ~`6–8¢/kWh` of overnight prices (after RTE), the LP prefers charging to arrive near-full (`90–100%`) at `16:00`.
   - When daytime prices are genuinely expensive relative to overnight (e.g. `$0.45` daytime vs `$0.25` overnight), the real price gap outweighs `$0.08/kWh` so the LP does **not** waste money charging.
   - Never causes LP infeasibility (pure objective term on `b[pre_peak_step]`).
3. **Pure Meter-Cost Reporting**: Just like `terminal_value` (`obj[b+n]`), `pre_peak_option_value` guides the optimization objective only and does **not** alter `Cost` or `Cumul. Cost` reported in the plan table.

## Functional Requirements

- **FR-001**: Define `CONF_PRE_PEAK_OPTION_VALUE = "pre_peak_option_value"`, `DEFAULT_PRE_PEAK_OPTION_VALUE = 0.08`, `CONF_PRE_PEAK_TIME = "pre_peak_time"`, and `DEFAULT_PRE_PEAK_TIME = "16:00"` in `const.py` (decoupled from legacy `CONF_GUARD_DAYTIME_DEADLINE` values).
- **FR-002**: Add optional `pre_peak_step: int | None = None` and `pre_peak_option_value: float = 0.0` to `SolverInputs` (`fsm/base.py`) and `LinearBatteryController.propose_state_of_charge(...)` (`fsm/lin_fsm.py`).
- **FR-003**: In `LinearBatteryController.propose_state_of_charge(...)`, when `pre_peak_step is not None` and `0 < pre_peak_step < n` and `math.isfinite(pre_peak_option_value)` and `pre_peak_option_value > 0.0`, apply `obj[b + pre_peak_step] -= pre_peak_option_value`.
- **FR-004**: In `HBCDataUpdateCoordinator._async_update_data()`, resolve the first upcoming non-synthetic step matching `CONF_GUARD_DAYTIME_DEADLINE` (`16:00`) where `0 < step < len(extended_rates_timeline)` and pass `pre_peak_step` and `pre_peak_option_value` into `_build_solver_inputs(...)` (skipping if `pricing_mode == PRICING_MODE_FIXED_TOU` or `pre_peak_option_value <= 0`).
- **FR-005**: Existing callers omitting `pre_peak_step` / `pre_peak_option_value` preserve 100% identical behavior.

## Acceptance Criteria

1. **13:45 SA Hot-Afternoon Replay**: Reproducing the exact `13:45` screenshot (`44.0%` SoC, `$0.26–$0.30` afternoon vs `$0.29–$0.31` overnight, `$0.60` evening peak):
   - With `pre_peak_option_value = 0.0`: LP stops near `~65–70%` at `16:00`.
   - With `pre_peak_option_value = 0.08`: LP charges earlier (`14:00–15:30`) and enters `16:00` substantially fuller (`> 85%`, near `95–100%` within inverter/charger limits).
2. **Expensive-Daytime Restraint**: When afternoon import is `$0.50` and overnight is `$0.20`, `pre_peak_option_value = 0.08` does **not** force daytime grid charging.
3. **Meter Cost Integrity**: `cumulative_cost` in `extract(x)` reflects true meter cash flows (unaffected by the `$0.08/kWh` option credit).
4. **Zero Regressions**: All existing pytest (396+), ruff, ESLint, and JS tests pass.
