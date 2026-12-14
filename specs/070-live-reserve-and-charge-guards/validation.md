# Validation Report: Feature `070-live-reserve-and-charge-guards`

**Branch**: `070-live-reserve-and-charge-guards` (stacked on `069-pre-peak-option-value` / `v1.10.0-beta.2`)  
**Date**: 2026-12-15  

## Summary of Changes

- Added `CONF_RESERVE_SOC_ENTITY`, `CONF_MAX_GRID_CHARGE_PRICE`, `DEFAULT_MAX_GRID_CHARGE_PRICE = 0.50`, and `RESERVE_SOC_DEADBAND_PCT = 0.5` in [`const.py`](../../custom_components/house_battery_control/const.py).
- Exposed optional `reserve_soc_entity` and `max_grid_charge_price` in Config/Options Flow ([`config_flow.py`](../../custom_components/house_battery_control/config_flow.py), [`strings.json`](../../custom_components/house_battery_control/strings.json), [`translations/en.json`](../../custom_components/house_battery_control/translations/en.json)).
- Implemented `max_grid_charge_price` cap (blocking grid-to-battery charging while preserving house-load import and solar charging), exact per-step `reachable_at` tracking, and `0.5%` SoC reserve deadband in [`fsm/lin_fsm.py`](../../custom_components/house_battery_control/fsm/lin_fsm.py).
- Wired live `reserve_soc_entity` state tracking, fallback resolution, and `max_grid_charge_price` forwarding in [`coordinator.py`](../../custom_components/house_battery_control/coordinator.py).
- Added 5 unit & scenario replay tests in [`tests/test_live_reserve_and_charge_guards.py`](../../tests/test_live_reserve_and_charge_guards.py).

## Verification Results

- `pytest tests/test_live_reserve_and_charge_guards.py -v`: **5/5 passed**
- `ruff check custom_components/ tests/`: **All checks passed**
- `npm run lint:js`: **0 errors, 0 warnings**
- `npm test`: **21/21 passed**
- Full `pytest` suite: **405 passed, 2 xfailed, 0 failed**
