# Implementation Plan: Pre-Peak Stored-Energy Option Value (`069-pre-peak-option-value`)

## Planned File Changes

1. **`custom_components/house_battery_control/const.py`**
   - Add `CONF_PRE_PEAK_OPTION_VALUE = "pre_peak_option_value"` and `DEFAULT_PRE_PEAK_OPTION_VALUE = 0.08`.
2. **`custom_components/house_battery_control/fsm/base.py`**
   - Add `pre_peak_step: int | None = None` and `pre_peak_option_value: float = 0.0` to `SolverInputs`.
3. **`custom_components/house_battery_control/fsm/lin_fsm.py`**
   - Add `pre_peak_step: int | None = None` and `pre_peak_option_value: float = 0.0` to `LinearBatteryController.propose_state_of_charge(...)` and forward from `LinearBatteryStateMachine.calculate_next_state(...)`.
   - Apply `obj[b + pre_peak_step] -= pre_peak_option_value` when `pre_peak_step is not None and 0 < pre_peak_step < n and pre_peak_option_value > 0.0`.
4. **`custom_components/house_battery_control/coordinator.py`**
   - Resolve the first upcoming non-synthetic daytime peak-entry step (`CONF_GUARD_DAYTIME_DEADLINE`, default `"16:00"`) via `_resolve_deadlines_to_steps`.
   - Pass `pre_peak_step` and `pre_peak_option_value` into `_build_solver_inputs(...)` (0.0 in Fixed TOU mode).
5. **`tests/test_pre_peak_option_value.py`** *(New)*
   - Exact replay of the `13:45` SA screenshot (`44%` SoC, `$0.26–$0.30` afternoon vs `$0.29–$0.31` overnight).
   - Expensive-daytime restraint test (`$0.50` afternoon vs `$0.20` overnight → no unnecessary charging).
   - Meter cash integrity test (cumulative cost unaffected by option credit).
   - Boundary safety tests (`pre_peak_step = 0`, `pre_peak_step >= n`, `None`, `0.0`).
