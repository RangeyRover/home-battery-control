# Tasks: `069-pre-peak-option-value`

- [x] T001 Commit Feature `068` and branch `069-pre-peak-option-value`
- [x] T002 Write `specs/069-pre-peak-option-value/spec.md`, `plan.md`, `tasks.md`
- [x] T003 Add `CONF_PRE_PEAK_OPTION_VALUE` & `DEFAULT_PRE_PEAK_OPTION_VALUE` to `const.py`
- [x] T004 Add `pre_peak_step` & `pre_peak_option_value` to `SolverInputs` (`fsm/base.py`) and `LinearBatteryController` (`fsm/lin_fsm.py`)
- [x] T005 Wire `pre_peak_step` & `pre_peak_option_value` resolution in `coordinator.py`
- [x] T006 Add unit & 13:45 SA screenshot replay tests in `tests/test_pre_peak_option_value.py`
- [x] T007 Run full test suite (`pytest`, `ruff`, `npm run lint:js`, `npm test`) and write `validation.md`
