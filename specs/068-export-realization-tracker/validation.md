# Validation Report: Feature `068-export-realization-tracker`

**Branch**: `068-export-realization-tracker`  
**Date**: 2026-12-12  

## Summary of Changes

- Added [`custom_components/house_battery_control/export_credibility.py`](../../custom_components/house_battery_control/export_credibility.py) implementing `ExportCredibilityTracker` (two horizon EMA buckets: `short_factor` for 5–30 min P5MIN and `medium_factor` for >30 min P30, write-once capture in `15–30m` and `35–90m` windows, `$0.15` noise floor, `alpha = 0.25`, floor `0.35`, cap `1.0`, 12-hour idle recovery half-life).
- Added optional `export_credibility_weights` to `SolverInputs` in [`fsm/base.py`](../../custom_components/house_battery_control/fsm/base.py) and wired asymmetric export-only weighting (`dg+i`, `i >= 1`, `price_sell[i] > 0`) into [`fsm/lin_fsm.py`](../../custom_components/house_battery_control/fsm/lin_fsm.py).
- Wired observation, weight generation, `Store` persistence, debug snapshot capture, and telemetry exposure into [`coordinator.py`](../../custom_components/house_battery_control/coordinator.py).
- Added 9 unit & end-to-end LP replay tests in [`tests/test_export_credibility.py`](../../tests/test_export_credibility.py), including exact reproduction of the 20:10 SA evening mirage scenario (`$0.56` live vs `$0.75–$1.14` forecast).

## Verification Results

- `pytest tests/test_coordinator.py tests/test_export_credibility.py -v`: **56 passed**
- `ruff check custom_components/ tests/`: **All checks passed**
- `npm run lint:js`: **0 errors, 0 warnings**
- `npm test`: **21/21 passed across 6 test files**
- Full `pytest` suite: **396 passed, 2 xfailed, 0 failed**
