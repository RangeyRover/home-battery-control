# Validation Report: Feature 067 — Dynamic Rolling Acquisition Cost Tracking

**Branch**: `067-dynamic-acquisition-cost`  
**Date**: 2026-12-10  
**GitHub Issue**: [#33](https://github.com/RangeyRover/home-battery-control/issues/33)

## Requirements Traceability

| Requirement | Status | Verification |
| :--- | :--- | :--- |
| **FR-001** Energy-weighted rolling average on charge | PASS | `tests/test_acquisition_cost.py` (solar, grid, mixed, 24h replay) |
| **FR-002** Solar surplus at `$0/kWh`, grid charge at live `import_price` | PASS | `test_pure_solar_charging_reduces_acquisition_cost`, `test_mixed_solar_and_grid_charging_splits_cost_accurately`, `test_negative_grid_price_charging_lowers_cost_below_zero` |
| **FR-003** Elapsed wall-clock `dt` (tick-rate invariant) | PASS | `test_tick_rate_invariance_15s_30s_300s`, `test_dt_and_nonfinite_guards` |
| **FR-004** Unchanged during discharge/idle/100% trickle | PASS | `test_discharge_and_idle_leave_acquisition_cost_unchanged`, `test_full_soc_standby_trickle_ignored` |
| **FR-005** No solver `future_plan` feedback loop | PASS | `tests/test_coordinator.py::TestAcquisitionCostTracker` (025A tests pass) |
| **FR-006** Storage persistence on drift `>= 0.0001` | PASS | Existing persistence block in `coordinator.py` L894–904 preserved |
| **FR-007** `acq_cost_override` compatibility | PASS | Existing override tests in `tests/test_coordinator.py` pass |
| **FR-008** Graceful skip on unavailable sensors | PASS | `test_coordinator_skips_acquisition_update_when_sensor_unavailable` |
| **FR-009** `lin_fsm.py` untouched (`0` diff) | PASS | `git diff --stat custom_components/house_battery_control/fsm/lin_fsm.py` empty |

## Test Results

- `pytest tests/test_acquisition_cost.py -v`: **11 passed**
- `pytest tests/ -q`: **387 passed, 2 xfailed** (0 regressions vs 376 baseline)
- `ruff check custom_components/house_battery_control/acquisition_cost.py tests/test_acquisition_cost.py`: **0 errors**
