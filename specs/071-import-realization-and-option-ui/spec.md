# Feature Specification: Symmetric Import Realization Tracker & Pre-Peak Option Value UI (`071-import-realization-and-option-ui`)

**Feature Branch**: `071-import-realization-and-option-ui`  
**Created**: 2026-12-15  
**Status**: Approved by User  

## Problem Statement

Live HAOS history from `14:25–15:25` on `2026-12-15` exposed two related causes of afternoon charge procrastination:

1. **Symmetric Import Forecast Mirage**: Live 5-minute import prices settled at `$0.362–$0.478/kWh` for an entire hour while Amber's `+5–25 min` forecast continuously promised `$0.313/kWh`. Because the LP solver treated future import promises as 100% certain, it procrastinated charging right up to the `16:00` cliff (`$0.46 → $0.58 → $0.69/kWh`).
2. **Pre-Peak Option Value Tuning**: At `$0.362` live vs `$0.292` overnight (`90%` RTE), the net afternoon-vs-overnight cost gap was `9.9¢/kWh`, just above the hardcoded `$0.08/kWh` default — leaving the battery half-empty entering the evening peak with no UI control to adjust willingness-to-pay.

## Functional Requirements

- **FR-001 (Pre-Peak Option Value Default & UI)**:
  - Raise `DEFAULT_PRE_PEAK_OPTION_VALUE` from `0.08` to `0.12` (`$/kWh`) in `const.py`.
  - Expose `CONF_PRE_PEAK_OPTION_VALUE` as an optional `NumberSelector` (`0.0–0.50`, step `0.01`, `0.0` = disabled) in Config & Options Flow (`config_flow.py`, `strings.json`, `translations/en.json`).
- **FR-002 (Symmetric Import Realization Tracker)**:
  - Extend `ExportCredibilityTracker` (`export_credibility.py`) to also track upstream **import** forecast realization across the same two horizons (`short`: `15–30 min`, `medium`: `35–90 min`, write-once capture, noise floor `$0.15/kWh`):
    - Per-sample ratio: `clamp(actual_import / forecast_import, 1.0, 1.50)` (asymmetric safety: **never** discount future import below `1.0`, only inflate when actuals settle higher than forecast).
    - EMA update (`alpha = 0.25`), clamped to `[1.0, 1.50]`, with 12-hour idle recovery half-life back toward `1.0`.
    - Persist `import_short_factor`, `import_medium_factor`, sample counts, and timestamps in `to_dict()` / `load_from_dict()` (backward-compatible) and expose them in `diagnostics()`.
  - Provide `build_import_weights(rates_timeline, now, pricing_mode) -> list[float]`:
    - Always `1.0` for index `0` (live settlement), `PRICING_MODE_FIXED_TOU`, `synthetic=True`, or `import_price <= 0`.
    - `import_short_factor` for `0 < lead_mins <= 30.0`, `import_medium_factor` for `lead_mins > 30.0`.
- **FR-003 (LP Solver Integration)**:
  - Add optional `import_credibility_weights: list[float] | None = None` to `SolverInputs` (`fsm/base.py`) and `LinearBatteryController.propose_state_of_charge(...)` (`fsm/lin_fsm.py`).
  - For `i > 0` and `price_buy[i] > 0.0` and `1.0 <= weight[i] <= 1.50`, set `obj[g+i] = price_buy[i] * weight[i]`.
  - Keep `price_buy[0]`, negative import tariffs (`price_buy[i] <= 0`), `max_grid_charge_price` comparisons, and `extract(x)` meter cash flow calculations 100% untouched.
- **FR-004 (Coordinator Wiring)**:
  - Pass `current_import_price=current_price` to `self.export_credibility.observe_and_update(...)` and pass `import_credibility_weights` into `_build_solver_inputs(...)`.

## Acceptance Criteria

1. **14:25–15:25 Afternoon Procrastination Fixed**: Reproducing `$0.362` live vs `$0.313` forecast `+5–25m` with `import_short_factor ≈ 1.18` causes the LP to charge immediately at `$0.362` instead of procrastinating for a phantom `$0.313`.
2. **Never Discounts Future Import**: Even when actuals settle *below* forecast, `import_short_factor` and `import_medium_factor` never drop below `1.0`.
3. **Negative Import Tariffs Untouched**: Negative `price_buy[i]` is never scaled by `import_credibility_weights`.
4. **Zero Regressions**: All existing pytest (405+), ruff, ESLint, and JS tests pass.
