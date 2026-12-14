# Tasks: `068-export-realization-tracker`

## Phase 1 — Specification & Design
- [x] T001 Create branch `068-export-realization-tracker`
- [x] T002 Write `specs/068-export-realization-tracker/spec.md`
- [x] T003 Write `specs/068-export-realization-tracker/plan.md`
- [x] T004 Write `specs/068-export-realization-tracker/tasks.md`
- [x] T005 Obtain user approval of spec & plan before modifying code

## Phase 2 — Implementation (TDD)
- [x] T006 Create `custom_components/house_battery_control/export_credibility.py` (`ExportCredibilityTracker`)
- [x] T007 Add `export_credibility_weights` to `SolverInputs` (`fsm/base.py`) and wire into `LinearBatteryController` / `LinearBatteryStateMachine` (`fsm/lin_fsm.py`)
- [x] T008 Wire `ExportCredibilityTracker` into `HBCDataUpdateCoordinator` (`coordinator.py`): observation, weight building, HA `Store` persistence, and `coordinator.data` exposure
- [x] T009 Verify telemetry & debug snapshot exposure (`_build_telemetry_payload`, `_solver_snapshot`, `coordinator.data`)
- [x] T010 Create comprehensive unit & LP replay tests in `tests/test_export_credibility.py`

## Phase 3 — Verification
- [x] T011 Run full `pytest`, `ruff check custom_components/ tests/`, `npm run lint:js`, and `npm test`
- [x] T012 Record validation results in `specs/068-export-realization-tracker/validation.md`
