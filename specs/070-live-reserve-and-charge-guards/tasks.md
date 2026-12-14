# Tasks: `070-live-reserve-and-charge-guards`

- [x] T001 Create branch `070-live-reserve-and-charge-guards` and write `spec.md`, `plan.md`, `tasks.md`
- [x] T002 Add constants to `const.py`
- [x] T003 Add Options Flow fields & translations (`config_flow.py`, `strings.json`, `translations/en.json`)
- [x] T004 Implement `max_grid_charge_price`, exact `reachable` tracking, and `0.5%` reserve deadband in `fsm/lin_fsm.py`
- [x] T005 Wire live `reserve_soc_entity` sync & `max_grid_charge_price` in `coordinator.py`
- [x] T006 Add comprehensive tests in `tests/test_live_reserve_and_charge_guards.py`
- [x] T007 Run full test suite (`pytest`, `ruff`, `npm run lint:js`, `npm test`) and write `validation.md`
