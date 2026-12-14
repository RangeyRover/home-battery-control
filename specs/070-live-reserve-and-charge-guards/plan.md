# Implementation Plan: Live Reserve Entity Sync & Charge Guards (`070-live-reserve-and-charge-guards`)

## Planned File Changes

1. **`custom_components/house_battery_control/const.py`**
   - Add `CONF_RESERVE_SOC_ENTITY`, `CONF_MAX_GRID_CHARGE_PRICE`, `DEFAULT_MAX_GRID_CHARGE_PRICE = 0.50`, `RESERVE_SOC_DEADBAND_PCT = 0.5`.
2. **`custom_components/house_battery_control/config_flow.py`, `strings.json`, `translations/en.json`**
   - Add optional `CONF_RESERVE_SOC_ENTITY` (`EntitySelector` for `["number", "input_number", "sensor"]`) and `CONF_MAX_GRID_CHARGE_PRICE` (`NumberSelector`, `0.0–5.0`, step `0.05`) in Options Flow Step 2 (next to `CONF_RESERVE_SOC`).
3. **`custom_components/house_battery_control/fsm/lin_fsm.py`**
   - Add `max_grid_charge_price: float = 0.0` parameter to `LinearBatteryController.propose_state_of_charge(...)` and forward `float(context.config.get("max_grid_charge_price", 0.0))` from `LinearBatteryStateMachine.calculate_next_state(...)`.
   - Cap `bounds[g+i] = (0, deficit)` when `max_grid_charge_price > 0.0 and price_buy[i] > max_grid_charge_price` (not in `blocked`).
   - Apply `RESERVE_SOC_DEADBAND_PCT` (`0.5%`) deadband to `effective_reserve`.
   - Compute exact cumulative `reachable[i]` array respecting per-step `max_charge[i]` (solar-only when grid-charge is blocked) for both `bounds[b+i]` and `guard_deadline_steps`.
4. **`custom_components/house_battery_control/coordinator.py`**
   - Add `CONF_RESERVE_SOC_ENTITY` to `telemetry_entities` listener list.
   - Add helper `_get_effective_reserve_soc()` reading live entity value (clamped `0..100`) with fallback to static `CONF_RESERVE_SOC`.
   - Pass `reserve_soc = effective_reserve_soc` and `max_grid_charge_price` into `fsm_context.config` and expose `reserve_soc` in `_solver_snapshot` and `coordinator.data`.
5. **`tests/test_live_reserve_and_charge_guards.py`** *(New)*
   - Unit & integration tests for all three goals + infeasibility safety + deadband boundary behavior.
