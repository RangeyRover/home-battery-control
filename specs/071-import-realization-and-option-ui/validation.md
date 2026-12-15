# Validation Report: Feature `071-import-realization-and-option-ui`

**Branch**: `071-import-realization-and-option-ui` (stacked on `070-live-reserve-and-charge-guards` / `v1.10.0-beta.3`)  
**Date**: 2026-12-15  

## Summary of Changes

- Raised `DEFAULT_PRE_PEAK_OPTION_VALUE` to `0.12` (`$/kWh`) in [`const.py`](../../custom_components/house_battery_control/const.py) and exposed `pre_peak_option_value` (`0.0–0.50`, step `0.01`) in Config & Options Flow ([`config_flow.py`](../../custom_components/house_battery_control/config_flow.py), [`strings.json`](../../custom_components/house_battery_control/strings.json), [`translations/en.json`](../../custom_components/house_battery_control/translations/en.json)).
- Extended [`export_credibility.py`](../../custom_components/house_battery_control/export_credibility.py) with symmetric import forecast realization (`import_short_factor`, `import_medium_factor`, `[1.0, 1.50]`, 12h idle half-life recovery, `build_import_weights`, persistence, and diagnostics).
- Wired `import_credibility_weights` into [`fsm/base.py`](../../custom_components/house_battery_control/fsm/base.py), [`fsm/lin_fsm.py`](../../custom_components/house_battery_control/fsm/lin_fsm.py), and [`coordinator.py`](../../custom_components/house_battery_control/coordinator.py).
- Added 7 unit & replay tests in [`tests/test_import_realization.py`](../../tests/test_import_realization.py) including exact reproduction of today's `15:10` `$0.362 vs $0.313` afternoon procrastination scenario.

## Verification Results

- `pytest tests/test_import_realization.py tests/test_export_credibility.py tests/test_pre_peak_option_value.py tests/test_live_reserve_and_charge_guards.py tests/test_config_flow.py -q`: **45 passed**
- `ruff check custom_components/ tests/`: **All checks passed**
- `npm run lint:js`: **0 errors, 0 warnings**
- `npm test`: **21/21 passed**
- Full `pytest` suite: **412 passed, 2 xfailed, 0 failed**
