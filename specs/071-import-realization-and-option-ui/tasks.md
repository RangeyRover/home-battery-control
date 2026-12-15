# Tasks: `071-import-realization-and-option-ui`

- [x] T001 Create branch `071-import-realization-and-option-ui` and write `spec.md`, `plan.md`, `tasks.md`
- [x] T002 Bump `DEFAULT_PRE_PEAK_OPTION_VALUE = 0.12` in `const.py` and expose in `config_flow.py` / translations
- [x] T003 Add symmetric import realization tracking & `build_import_weights` to `export_credibility.py`
- [x] T004 Wire `import_credibility_weights` into `fsm/base.py`, `fsm/lin_fsm.py`, and `coordinator.py`
- [x] T005 Add comprehensive tests in `tests/test_import_realization.py`
- [x] T006 Run full test suite (`pytest -n auto -q`, `ruff`, `npm run lint:js`, `npm test`) and write `validation.md`
