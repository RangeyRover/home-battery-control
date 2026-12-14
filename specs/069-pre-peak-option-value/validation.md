# Validation Report: Feature `069-pre-peak-option-value`

**Branch**: `069-pre-peak-option-value` (stacked on `068-export-realization-tracker`)  
**Date**: 2026-12-14  

## Summary of Changes

- Added `CONF_PRE_PEAK_OPTION_VALUE = "pre_peak_option_value"` and `DEFAULT_PRE_PEAK_OPTION_VALUE = 0.08` to [`const.py`](../../custom_components/house_battery_control/const.py).
- Added optional `pre_peak_step` and `pre_peak_option_value` to `SolverInputs` ([`fsm/base.py`](../../custom_components/house_battery_control/fsm/base.py)) and `LinearBatteryController.propose_state_of_charge` ([`fsm/lin_fsm.py`](../../custom_components/house_battery_control/fsm/lin_fsm.py)), applying `obj[b + pre_peak_step] -= pre_peak_option_value` without affecting meter cash flow reporting.
- Resolved the upcoming non-synthetic `16:00` (`CONF_GUARD_DAYTIME_DEADLINE`) step in [`coordinator.py`](../../custom_components/house_battery_control/coordinator.py) (bypassed in Fixed TOU mode).
- Added 4 tests in [`tests/test_pre_peak_option_value.py`](../../tests/test_pre_peak_option_value.py), including exact reproduction of the 13:45 SA hot-afternoon screenshot (charging to ≥88% by 16:00 instead of stopping at ~66%, while refusing to charge when daytime is genuinely expensive).

## Verification Results

- `pytest tests/test_pre_peak_option_value.py tests/test_export_credibility.py tests/test_coordinator.py -q`: **60 passed**
- `ruff check custom_components/ tests/`: **All checks passed**
- `npm run lint:js`: **0 errors, 0 warnings**
- `npm test`: **21/21 passed across 6 test files**
- Full `pytest` suite: **400 passed, 2 xfailed, 0 failed**
