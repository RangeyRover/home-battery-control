# Implementation Plan: Dynamic Rolling Acquisition Cost Tracking (067)

**Branch**: `067-dynamic-acquisition-cost` | **Date**: 2026-12-10 | **Spec**: [spec.md](file:///c:/Users/markn/OneDrive%20-%20IXL%20Signalling/0-01%20AI%20Programming/AI%20Coding/House%20Battery%20Control/specs/067-dynamic-acquisition-cost/spec.md)  
**GitHub Issue**: [#33](https://github.com/RangeyRover/home-battery-control/issues/33)

## Summary

Restore dynamic rolling energy-weighted average `acquisition_cost` tracking using a standalone, pure-Python module (`acquisition_cost.py`, Strangler Pattern) invoked from `HBCDataUpdateCoordinator._async_update_data` strictly from observed live telemetry and actual elapsed wall-clock time (`dt`). Keep `lin_fsm.py` completely untouched (`0` diff). Validate with unit tests, coordinator integration tests, and a 24-hour real-world replay test against `specs/067-dynamic-acquisition-cost/fixtures/dec2026_24h_replay.json`.

## Technical Context

- **Language / Runtime**: Python 3.13, Home Assistant `DataUpdateCoordinator`, `pytest` + `pytest-asyncio`
- **Core Constraint**: `custom_components/house_battery_control/fsm/lin_fsm.py` MUST have `0` diff.
- **No Feedback Loop**: `acquisition_cost` MUST NOT be synced from `future_plan[0]["acquisition_cost"]` (Feature `025A` invariant).
- **Existing Persistence**: `self.store = Store(hass, 1, "house_battery_control.cost_data")` and `acq_drift >= 0.0001` save trigger in `coordinator.py` lines 850–860 already exist and will persist the dynamically updated `self.acquisition_cost`.

## Blast Radius Analysis

- **New module**: `custom_components/house_battery_control/acquisition_cost.py` (pure function `update_acquisition_cost`, zero HA dependencies, 100% unit-testable).
- **Modified file (1 file)**: `custom_components/house_battery_control/coordinator.py`
  - Add helper `_is_sensor_available(entity_id: str) -> bool`.
  - Track `self._last_acq_update_time: datetime | None = None` (separate from `_last_update_time` so nothing else is perturbed).
  - Call `update_acquisition_cost(...)` inside `_async_update_data` right after telemetry + `current_price` are read and **before** `FSMContext` is constructed (so the solver immediately sees the updated `acquisition_cost`).
  - Existing persistence block (`acq_drift >= 0.0001`) automatically persists changes to `.storage/house_battery_control.cost_data`.
- **Risk Level**: **LOW** (1 existing production file touched, Strangler Pattern isolates all math in a new module, `lin_fsm.py` untouched).

## Algorithm Design (`acquisition_cost.py`)

```python
MIN_CHARGE_KW = 0.05          # Ignore <50W measurement noise
FULL_SOC_TRICKLE_SOC = 99.5   # Powerwall float/cooling draw at 100% SoC
FULL_SOC_TRICKLE_KW = 0.25
MAX_DT_SECONDS = 1800.0       # Skip intervals >30 min (downtime/clock jump)

def update_acquisition_cost(
    current_acq_cost: float,
    soc_pct: float,
    capacity_kwh: float,
    battery_power_kw: float,       # positive = discharge, negative = charge
    solar_power_kw: float,
    load_power_kw: float,
    import_price: float,           # $/kWh (may be negative)
    dt_seconds: float,
    round_trip_efficiency: float = 0.88,
    grid_power_kw: float | None = None,  # optional cap on grid charge (positive = import)
) -> float:
```

1. **Input & Guard Checks**:
   - Return `current_acq_cost` unchanged if any input is non-finite, `capacity_kwh <= 0`, `dt_seconds <= 0`, `dt_seconds > MAX_DT_SECONDS`, or `round_trip_efficiency <= 0`.
   - `charge_kw = -battery_power_kw` (since `battery_power_kw < 0` means charging).
   - If `charge_kw < MIN_CHARGE_KW`: return `current_acq_cost` unchanged (discharge or idle).
   - If `soc_pct >= FULL_SOC_TRICKLE_SOC and charge_kw < FULL_SOC_TRICKLE_KW`: return `current_acq_cost` unchanged (100% float/cooling standby draw).
2. **Energy Decomposition** (matches `lin_fsm.py:263-267`):
   - `dt_hours = dt_seconds / 3600.0`
   - `eta_in = math.sqrt(min(1.0, round_trip_efficiency))`
   - `charge_kwh = charge_kw * dt_hours`
   - `stored_added_kwh = charge_kwh * eta_in`
   - `solar_surplus_kw = max(0.0, solar_power_kw - load_power_kw)`
   - `grid_charge_kw = max(0.0, charge_kw - solar_surplus_kw)`
   - If `grid_power_kw is not None`: `grid_charge_kw = min(grid_charge_kw, max(0.0, grid_power_kw))`
   - `grid_charge_kwh = grid_charge_kw * dt_hours`
3. **Rolling Weighted Average**:
   - `clamped_soc = max(0.0, min(100.0, soc_pct))`
   - `current_kwh = capacity_kwh * (clamped_soc / 100.0)`
   - `prev_kwh = max(0.0, current_kwh - stored_added_kwh)`
   - `denom = prev_kwh + stored_added_kwh`
   - If `denom <= 1e-9`: return `current_acq_cost`
   - `new_cost = (prev_kwh * current_acq_cost + grid_charge_kwh * import_price) / denom`
   - Return `new_cost`.

## Verification Strategy

1. **TDD Reproduction Test (`tests/test_acquisition_cost.py`)**:
   - Run first against current code (before implementation) to confirm failure.
   - Unit tests: pure solar charging, pure grid charging (positive & negative prices), mixed solar+grid charging, discharge/idle invariance, 0% SoC cold start, 100% float trickle ignore, `dt <= 0` / `dt > 1800s` guard, tick-rate invariance (`15s` vs `30s` vs `300s` within `$0.002/kWh`).
   - **24-Hour Dec 9–10 Replay Test**: Replay all 288 intervals of `specs/067-dynamic-acquisition-cost/fixtures/dec2026_24h_replay.json` and assert:
     - `acquisition_cost` drops from `$0.09` at `09:30` to `<= $0.00/kWh` by `15:30` (`100%` SoC).
     - `acquisition_cost` remains constant overnight during `SELF_CONSUMPTION`.
     - Feeding the tracked `20:30` `acquisition_cost` + recorded `20:30` forecast into `LinearBatteryController.propose_state_of_charge` produces `DISCHARGE_GRID` (whereas frozen `$0.09` produces `SELF_CONSUMPTION`).
2. **Coordinator Integration Tests (`tests/test_acquisition_cost.py`)**:
   - Charging telemetry updates `coordinator.acquisition_cost` and schedules storage save.
   - Unavailable battery power / SoC / import price skips update safely.
   - `acq_cost_override` still resets baseline and dynamic tracking continues from it.
   - Existing Feature `025A` tests (`test_acq_cost_not_overwritten_by_solver`, etc.) continue to pass with zero regressions.
3. **Full Test Suite & Diff Verification**:
   - Run full `pytest tests/` suite.
   - Verify `git diff custom_components/house_battery_control/fsm/lin_fsm.py` is empty (`0` diff).
