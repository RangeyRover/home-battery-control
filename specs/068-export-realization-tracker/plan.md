# Implementation Plan: Empirical Export Forecast Realization Tracker (`068-export-realization-tracker`)

## Architecture Overview

```
Amber/AEMO raw rates
  └─► pretreat_rates_timeline()  [Feature 066: static spike regime caps]
        └─► ExportCredibilityTracker.observe_and_update(now, rates_timeline, current_export_price)
              ├─ Settles slot_key (5-min UTC boundary) vs stored short (15–30m) & medium (35–90m) forecasts
              ├─ Updates short_factor & medium_factor EMAs (alpha=0.25, floor=0.35, cap=1.0, 12h idle half-life)
              └─ Records new upcoming slot predictions (write-once per slot/bucket)
        └─► ExportCredibilityTracker.build_weights(extended_rates_timeline, now, pricing_mode)
              └─► SolverInputs.export_credibility_weights
                    └─► LinearBatteryController.propose_state_of_charge()
                          └─ Applies weight ONLY to positive price_sell[i] on dg+i (i >= 1)
```

## Planned File Changes

1. **`custom_components/house_battery_control/export_credibility.py`** *(New)*
   - Constants: `MIN_TRACKED_EXPORT_PRICE = 0.15`, `EMA_ALPHA = 0.25`, `MIN_SAMPLE_RATIO = 0.25`, `FACTOR_FLOOR = 0.35`, `FACTOR_CAP = 1.0`, `IDLE_HALF_LIFE_HOURS = 12.0`, `SHORT_MIN_LEAD_MINS = 15.0`, `SHORT_MAX_LEAD_MINS = 30.0`, `MEDIUM_MIN_LEAD_MINS = 35.0`, `MEDIUM_MAX_LEAD_MINS = 90.0`.
   - Class `ExportCredibilityTracker`:
     - `observe_and_update(now, rates_timeline, current_export_price, pricing_mode)`
     - `build_weights(rates_timeline, now, pricing_mode) -> list[float]`
     - `to_dict() -> dict` / `load_from_dict(data: dict)` for HA `Store` persistence
     - `diagnostics() -> dict` for coordinator/diagnostics observability
2. **`custom_components/house_battery_control/fsm/base.py`**
   - Add optional field `export_credibility_weights: list[float] | None = None` to `SolverInputs`.
3. **`custom_components/house_battery_control/fsm/lin_fsm.py`**
   - Accept optional `export_credibility_weights: list[float] | None = None` in `LinearBatteryController.propose_state_of_charge(...)` and pass it from `LinearBatteryStateMachine.calculate_next_state(...)`.
   - Apply weight strictly to `dg+i` when `price_sell[i] > 0` (`weight = 1.0` for `i == 0` or invalid/missing weights).
   - Keep `price_buy[i]`, `s+i`, and negative `price_sell[i]` completely unchanged.
4. **`custom_components/house_battery_control/coordinator.py`**
   - Instantiate `self.export_credibility = ExportCredibilityTracker()` in `__init__`.
   - Restore persisted tracker state in `async_load_stored_costs()` and include `export_credibility` in `Store` saves.
   - Call `self.export_credibility.observe_and_update(...)` in `_async_update_data` using post-pretreatment `rates_timeline` and live `current_export_price`.
   - Pass `export_credibility_weights` into `SolverInputs` via `_build_solver_inputs(...)`.
   - Include `"export_credibility": self.export_credibility.diagnostics()` in `coordinator.data`.
5. **`custom_components/house_battery_control/diagnostics.py`**
   - Expose `export_credibility` snapshot in diagnostics output (if not already automatically forwarded from `coordinator.data`).
6. **`tests/test_export_credibility.py`** *(New)*
   - Unit tests for:
     - Write-once capture in short (`15–30m`) and medium (`35–90m`) windows without late-stage overwrite
     - EMA convergence under sustained over-promising (e.g., `$1.00` forecast → `$0.50` actual)
     - Low-price noise filtering (`forecast < $0.15` ignored)
     - Upward surprise capping (sample clamped to `1.0`, factor never exceeds `1.0`)
     - Idle 12-hour half-life recovery toward `1.0`
     - Fixed TOU and synthetic row bypass (weights = `1.0`)
     - Persistence round-trip (`to_dict` / `load_from_dict`)
     - End-to-end LP solver test reproducing the exact `20:10` SA screenshot (`$0.56` live vs `$0.75–$1.14` forecast): verifies LP holds when factors = `1.0`, flips to `DISCHARGE_GRID` at `20:10` once credibility drops, and still reserves SoC for high-import house load
     - Negative-tariff invariance test (negative `price_sell` never discounted)

## Verification Plan

- `pytest tests/test_export_credibility.py -v`
- Full `pytest -q` (all 387+ existing tests + new tests)
- `ruff check custom_components/ tests/`
- `npm run lint:js && npm test`
