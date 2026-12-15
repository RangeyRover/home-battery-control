# Implementation Plan: Symmetric Import Realization Tracker & Pre-Peak Option Value UI (`071-import-realization-and-option-ui`)

## Planned File Changes

1. **`custom_components/house_battery_control/const.py`**
   - Update `DEFAULT_PRE_PEAK_OPTION_VALUE = 0.12`.
2. **`custom_components/house_battery_control/config_flow.py`, `strings.json`, `translations/en.json`**
   - Expose `CONF_PRE_PEAK_OPTION_VALUE` (`0.0–0.50`, step `0.01`, default `DEFAULT_PRE_PEAK_OPTION_VALUE`) in Config & Options Flow next to `CONF_MAX_GRID_CHARGE_PRICE`.
3. **`custom_components/house_battery_control/export_credibility.py`**
   - Add `IMPORT_FACTOR_FLOOR = 1.0`, `IMPORT_FACTOR_CAP = 1.50`.
   - Track `import_short_factor`, `import_medium_factor`, `samples_import_short`, `samples_import_medium`, pending dicts, and 12h idle recovery back toward `1.0`.
   - Add optional `current_import_price: float | None = None` to `observe_and_update(...)` (backward-compatible!).
   - Add `build_import_weights(rates_timeline, now, pricing_mode) -> list[float]`.
   - Extend `to_dict()`, `load_from_dict()`, and `diagnostics()`.
4. **`custom_components/house_battery_control/fsm/base.py` & `fsm/lin_fsm.py`**
   - Add `import_credibility_weights: list[float] | None = None` to `SolverInputs` and `LinearBatteryController.propose_state_of_charge(...)`.
   - Apply `obj[g+i] = price_buy[i] * w_imp` strictly for `i > 0` and `price_buy[i] > 0.0` (`1.0 <= w_imp <= 1.50`).
5. **`custom_components/house_battery_control/coordinator.py`**
   - Pass `current_import_price=current_price` into `observe_and_update(...)` and `import_credibility_weights` into `_build_solver_inputs(...)`.
6. **`tests/test_import_realization.py`** *(New)*
   - Unit & LP replay tests for import mirage convergence, `>= 1.0` floor, idle recovery, negative-tariff invariance, persistence, and exact `15:10` `$0.362 vs $0.313` afternoon charge replay.
