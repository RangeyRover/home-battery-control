# Feature Specification: Empirical Export Forecast Realization ("Cry Wolf") Tracker (`068-export-realization-tracker`)

**Feature Branch**: `068-export-realization-tracker`  
**Created**: 2026-12-12  
**Status**: Draft — Pending Approval  

## Problem Statement

During wholesale evening peaks (particularly in South Australia under Amber Electric / AEMO pre-dispatch), energy providers routinely forecast elevated future Feed-in Tariffs (FiT) 20–70 minutes ahead (e.g., `$0.75–$1.14/kWh`) while each 5-minute dispatch interval settles significantly lower (e.g., `$0.50–$0.60/kWh`).

Because [`LinearBatteryController.propose_state_of_charge`](../../custom_components/house_battery_control/fsm/lin_fsm.py) values future forecast export prices (`i >= 1`) with the exact same 100% certainty as the live 5-minute settlement price (`i = 0`), the LP solver repeatedly holds battery capacity in `SELF_CONSUMPTION` waiting for a receding future peak that continuously rebids downward. Over a 2-hour peak window, this causes **receding-horizon starvation**: the battery refuses guaranteed profitable exports now until the peak ends and FiT collapses.

## Goals

1. **Empirical Realization Scoring**: Continuously compare previously recorded future export forecasts (post-`spike_credibility` pre-treatment) against actual live settled export prices (`i = 0`) when those 5-minute slots arrive.
2. **Horizon-Separated Credibility Factors**: Maintain two independent exponentially weighted moving average (EMA) realization factors:
   - **`short_factor`** (P5MIN horizon, lead time `5–30` minutes, sampled when target slots are `15–30` minutes ahead)
   - **`medium_factor`** (P30 horizon, lead time `>30` minutes, sampled when target slots are `35–90` minutes ahead)
3. **Asymmetric Export-Only Discounting**: Apply the credibility weights **only** to positive future discretionary battery export (`dg+i`, `i >= 1`) in the LP solver objective:
   - Slot `i = 0` (live settlement) is **always** `1.0` (never discounted).
   - `price_buy` (import prices) is **never** discounted (import spike protection and house-load reservation remain 100% intact).
   - Negative or zero export tariffs (`price_sell[i] <= 0`) are **never** discounted (negative-tariff curtailment math remains 100% intact).
   - Synthetic tomorrow outlook rows (`synthetic: True`) and `PRICING_MODE_FIXED_TOU` always use weight `1.0`.
   - Plan table / UI display prices and cumulative cost math retain the true forecast prices (not distorted by the solver's risk weights).
4. **Fast Adaptation & Gentle Recovery**:
   - Fast EMA response (`alpha = 0.25`, floor `0.35`, cap `1.0`) so 30–45 minutes of consistent over-promising lowers the factor enough to break receding-horizon deadlocks.
   - Ignore low-value daytime noise by only sampling slots where `forecast_export >= $0.15/kWh`.
   - Natural exponential recovery toward `1.0` during quiet/idle periods (12-hour half-life) so a prior evening's penalty decays cleanly when markets normalize.
5. **Persistence & Observability**:
   - Persist `short_factor`, `medium_factor`, and `last_sample_ts` in the coordinator's existing Home Assistant `Store` alongside `acquisition_cost` (backward-compatible).
   - Expose tracker telemetry (`short_factor`, `medium_factor`, `samples_short`, `samples_medium`, `pending_slots`) in `coordinator.data` and diagnostics.

## Functional Requirements

- **FR-001**: Implement a pure-Python `ExportCredibilityTracker` class in `custom_components/house_battery_control/export_credibility.py` with zero Home Assistant runtime dependencies.
- **FR-002**: On each update with UTC timestamp `now`, post-pretreatment `rates_timeline`, and live `current_export_price`:
  1. Floor `now` to the current 5-minute UTC slot boundary (`slot_key`).
  2. Settle any stored `short` or `medium` forecast recorded for `slot_key` (at most once per 5-minute slot) when `forecast >= 0.15`.
  3. Compute `sample_ratio = clamp(max(0.0, current_export_price) / forecast, 0.25, 1.0)`.
  4. Update the bucket's EMA: `factor = clamp(alpha * sample_ratio + (1 - alpha) * factor, 0.35, 1.0)` with `alpha = 0.25`.
  5. Apply idle recovery toward `1.0` with a 12-hour half-life based on elapsed time since each bucket's last settlement sample (no decay during active sampling).
  6. Record new predictions from `rates_timeline` for upcoming non-synthetic slots with `export_price >= 0.15`:
     - `short` bucket: first observation when `15.0 <= lead_mins <= 30.0` (do not overwrite once captured for that `slot_key`, so late-stage collapse at `+5m` does not mask the earlier mirage).
     - `medium` bucket: first observation when `35.0 <= lead_mins <= 90.0` (do not overwrite once captured for that `slot_key`).
  7. Prune expired pending predictions older than `slot_key`.
- **FR-003**: Provide `build_weights(rates_timeline, now, pricing_mode) -> list[float]` returning a weight per solver step:
  - Always `1.0` for `PRICING_MODE_FIXED_TOU`, for index `0`, for `synthetic=True`, or when `export_price <= 0`.
  - `short_factor` for `0 < lead_mins <= 30.0`.
  - `medium_factor` for `lead_mins > 30.0`.
- **FR-004**: Add optional `export_credibility_weights: list[float] | None = None` to `SolverInputs` (`fsm/base.py`) and `LinearBatteryController.propose_state_of_charge` (`fsm/lin_fsm.py`). When provided, compute `eff_sell = price_sell[i] * weight[i] if price_sell[i] > 0 else price_sell[i]` for `obj[dg+i]` and `bounds[dg+i]`. Existing callers omitting this argument preserve 100% identical behavior.
- **FR-005**: Persist tracker state in `HBCDataUpdateCoordinator.store` alongside `acquisition_cost` and restore on startup via `async_load_stored_costs()`.
- **FR-006**: Expose `export_credibility` summary dict in `coordinator.data` and `diagnostics.py`.

## Acceptance Criteria

1. **Mirage Deadlock Broken**: Replaying a 2-hour rolling mirage scenario matching the live SA screenshot (`$0.56` actual vs `$0.75–$1.14` forecast 25–70 min out) drops `short_factor` and `medium_factor` within 30–50 minutes so the LP flips from `SELF_CONSUMPTION` to `DISCHARGE_GRID` at `$0.56` while still reserving sufficient SoC to cover house load during high-import slots.
2. **Honest Market Preserved**: When forecasts settle at ≥95% of predicted values, both factors stay near `1.0` and the LP still waits for genuine future peaks.
3. **Safety Invariants**:
   - `price_buy` is untouched.
   - Negative export tariffs (`price_sell <= 0`) are untouched.
   - `PRICING_MODE_FIXED_TOU` always produces all-`1.0` weights.
   - All existing pytest (387+), ruff, ESLint, and JS tests pass with zero regressions.
