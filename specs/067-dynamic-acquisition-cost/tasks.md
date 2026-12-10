# Tasks: Dynamic Rolling Acquisition Cost Tracking (067)

**Input**: Design documents from `specs/067-dynamic-acquisition-cost/` (`spec.md`, `plan.md`, `fixtures/dec2026_24h_replay.json`)

## Phase 1: TDD Reproduction & Test Suite

- [x] **T001** Create `tests/test_acquisition_cost.py` with unit tests (solar-only, grid-only positive/negative, mixed solar+grid, discharge/idle invariance, 0% SoC, 100% trickle ignore, `dt` bounds, tick-rate invariance `15s`/`30s`/`300s`), coordinator integration tests (persistence, unavailable sensors, `acq_cost_override`), and the 24-hour Dec 9–10 replay test (`dec2026_24h_replay.json`) verifying `acquisition_cost <= $0.00` by `15:30` and `DISCHARGE_GRID` at Dec 9 `20:30`.
- [x] **T002** Run `pytest tests/test_acquisition_cost.py` before implementation to confirm TDD failure (Protocol 3).

## Phase 2: Core Implementation (Strangler Pattern)

- [x] **T003** Implement standalone pure module `custom_components/house_battery_control/acquisition_cost.py` with `update_acquisition_cost(...)` and documented constants (`MIN_CHARGE_KW`, `FULL_SOC_TRICKLE_SOC`, `FULL_SOC_TRICKLE_KW`, `MAX_DT_SECONDS`).
- [x] **T004** Wire `update_acquisition_cost` into `custom_components/house_battery_control/coordinator.py` inside `_async_update_data` (with `_is_sensor_available` guard, `self._last_acq_update_time`, before `FSMContext` creation, preserving Feature `025A` no-solver-sync invariant and existing storage persistence).

## Phase 3: Verification & Validation

- [x] **T005** Run `pytest tests/test_acquisition_cost.py` and confirm 100% pass (including 24-hour Dec 9–10 replay & LP solver export unlock).
- [x] **T006** Run full `pytest tests/` suite and confirm zero regressions.
- [x] **T007** Verify `git diff custom_components/house_battery_control/fsm/lin_fsm.py` has `0` diff and update `specs/067-dynamic-acquisition-cost/tasks.md` + `validation.md`.
