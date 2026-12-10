# Feature Specification: Dynamic Rolling Acquisition Cost Tracking

**Feature Branch**: `067-dynamic-acquisition-cost`  
**Created**: 2026-12-10  
**Status**: Ready for Planning  
**Input**: User description: "i think we may have broken the acquisition cost, it is intended to be rolling and tracking the value of the energy in the battery, so it seems this is the target of our next sprint, setyup up /github for a new sprint and using/scpeckit with the /goal of tracking acquaition cost dynamically, with a valid test against existing data, I dont mind if we syntheisize the data as id like to delete the saved backups as they are big files."

## Background

During the 2026-12-09/10 investigation, House Battery Control (HBC) failed to attempt `DISCHARGE_GRID` during the Dec 9 evening peak (`$0.185–$0.200/kWh` confirmed Amber Express FIT) despite the battery being at `90–100%` SoC after charging from `29% → 100%` on free midday solar and negative-price grid power (`-$0.05` to `-$0.17/kWh`).

Root cause analysis revealed that after Feature `025A` reverted solver-plan syncing (to eliminate a feedback loop with terminal valuation) and Feature `025C` added a one-shot manual override, **no runtime logic remained to update `acquisition_cost`**. As a result, `acquisition_cost` remained permanently frozen at its last stored value (`$0.09/kWh`). Combined with `export_margin = $0.12/kWh`, the solver's acquisition-cost export gate (`price_sell - export_margin >= acquisition_cost`) enforced a stale hard floor of `$0.21/kWh`, blocking profitable evening exports.

## User Scenarios & Testing *(mandatory)*

### User Story 1 — Rolling Weighted-Average Acquisition Cost Tracking (Priority: P1)

As a battery system owner, I want HBC to continuously track the rolling energy-weighted average acquisition cost (`$/kWh`) of the energy currently stored in my battery—accounting for free solar charging (`$0.00/kWh`), paid grid charging (at the live import price, including negative wholesale prices), and charging efficiency—so that the export profitability gate always reflects the true cost of stored energy rather than a stale static value.

**Why this priority**: A frozen acquisition cost breaks economic arbitrage: after charging from free solar or negative tariffs, an artificially high stored cost blocks profitable evening exports; conversely, after charging from expensive grid power, an artificially low stored cost risks exporting at a loss.

**Independent Test**: Feed a sequence of real or synthetic telemetry intervals (starting at `30%` SoC with `$0.09/kWh` acquisition cost, followed by solar charging at `$0.00/kWh`, grid charging at `-$0.15/kWh`, and discharging for home load) into the acquisition cost tracker and verify the resulting cost matches the exact energy-weighted average after each interval, and remains unchanged during pure discharge or idle intervals.

**Acceptance Scenarios**:

1. **Given** the battery holds `8.1 kWh` (`30%` of `27 kWh`) at `$0.09/kWh` and charges `5.0 kWh` purely from surplus solar (`grid_power <= 0`) at `93.8%` one-way efficiency, **When** the charging intervals complete, **Then** the rolling acquisition cost decreases toward `$0.00/kWh` strictly in proportion to the stored solar energy added.
2. **Given** the battery charges from the grid during a negative-price interval (`import_price = -$0.15/kWh`), **When** the interval is recorded, **Then** the grid-sourced portion of charge is weighted at `-$0.15/kWh` while any simultaneous solar surplus is weighted at `$0.00/kWh`, lowering `acquisition_cost` accordingly (including below `$0.00/kWh` when net paid to charge).
3. **Given** the battery is discharging (either for home self-consumption or grid export) or idle, **When** telemetry updates run, **Then** `acquisition_cost` remains unchanged (withdrawing energy from a mixed pool does not change the per-kWh cost of the remaining energy).
4. **Given** telemetry updates occur at irregular intervals (e.g., 15s, 30s, or 5m ticks), **When** energy added is computed, **Then** the tracker uses actual elapsed wall-clock time (or metered energy deltas), never assuming a fixed 5-minute step per tick (preventing the Feature `025` 10× over-counting bug).

---

### User Story 2 — Persistence, Restart Resilience & Manual Override Compatibility (Priority: P1)

As a system operator, I want the dynamically tracked acquisition cost to persist across Home Assistant restarts, ignore transient sensor dropouts, and still honour the existing one-shot `acq_cost_override` configuration option so that I retain full operational control and never lose cost basis on reboot.

**Why this priority**: Without clean persistence and sensor-drop guards, a Home Assistant restart or brief inverter/Amber outage could reset or corrupt the battery's cost basis.

**Independent Test**: Simulate (a) a charging session followed by storage save and reload, (b) an interval where battery power, SoC, or import price is `unavailable`/`unknown`, and (c) applying `acq_cost_override = True` with `$0.135/kWh`—verifying persistence, graceful skip on unavailable data, and immediate reset to the override value followed by normal dynamic tracking.

**Acceptance Scenarios**:

1. **Given** `acquisition_cost` changes by at least `$0.0001/kWh` due to charging, **When** the update completes, **Then** the new value is scheduled for persistence to storage and restored accurately on next startup.
2. **Given** the battery power, SoC, or import price sensor is `unavailable` or `unknown` (or elapsed time between ticks exceeds a sanity cap, e.g., after a multi-hour outage), **When** an update runs, **Then** `acquisition_cost` is not corrupted and retains its last valid value.
3. **Given** the user sets `acq_cost_override` in configuration options, **When** the override is applied, **Then** `acquisition_cost` immediately adopts the override value, clears the one-shot flag, and resumes dynamic rolling updates from that new baseline on subsequent charging intervals.

---

### User Story 3 — Real-World 24-Hour Replay Verification (Dec 9–10 Fixture) (Priority: P1)

As a maintainer, I want an automated regression test backed by a compact, self-contained 24-hour telemetry fixture extracted from the real Dec 9–10 Home Assistant database (`specs/067-dynamic-acquisition-cost/fixtures/dec2026_24h_replay.json`) so that we can verify end-to-end dynamic cost tracking and LP solver export unlocking without keeping multi-hundred-megabyte backup archives in the repository.

**Why this priority**: Proves the fix solves the exact real-world failure mode observed on Dec 9 evening while allowing all large `.tar` HA backups to be deleted safely.

**Independent Test**: Replay all 288 5-minute intervals of the Dec 9–10 fixture starting from `initial_acquisition_cost = $0.09/kWh` and verify that (a) by `15:30` when SoC reaches `100%`, `acquisition_cost` has dropped to `≤ $0.00/kWh`, (b) overnight self-consumption holds `acquisition_cost` constant, and (c) passing the updated `acquisition_cost` into the LP solver at Dec 9 `20:30` (`$0.193` FIT, `$0.12` export margin) produces `DISCHARGE_GRID` instead of `SELF_CONSUMPTION`.

**Acceptance Scenarios**:

1. **Given** the 24-hour Dec 9–10 replay fixture starting at `09:30` (`29.4%` SoC, `$0.09/kWh` acquisition cost), **When** replayed through the dynamic tracker through `15:30` (`100%` SoC), **Then** the tracked `acquisition_cost` drops below `$0.01/kWh` (specifically `≤ $0.00/kWh` due to negative midday grid charging + solar).
2. **Given** the tracked `acquisition_cost` at `20:30` on Dec 9, **When** evaluated by the LP solver with the recorded `20:30` Amber Express forecast and `export_margin = $0.12/kWh`, **Then** the solver selects `DISCHARGE_GRID` (exporting surplus battery energy) rather than blocking export in `SELF_CONSUMPTION`.

---

### Edge Cases

- **Near-empty battery (`SoC ≈ 0%`)**: If stored energy is `<= 0` when charging begins, the new acquisition cost MUST equal the marginal cost of the incoming charge without division-by-zero errors.
- **Simultaneous solar + grid charging**: When charging faster than net solar surplus (e.g., `6.3 kW` battery charge while solar surplus after house load is `2.3 kW`), only the grid-sourced portion (`4.0 kW`) is priced at `import_price`; the solar-sourced portion (`2.3 kW`) is priced at `$0.00/kWh`.
- **Negative wholesale import prices**: Charging from the grid at negative prices reduces `acquisition_cost` (and may drive it negative); the solver's existing `price_sell > max(0, export_margin)` boundary continues to prevent exporting at negative/unprofitable feed-in tariffs.
- **Zero or huge elapsed `dt`**: If `dt <= 0` or `dt > 1800s` (e.g., clock jump or HA downtime > 30 min), the interval is skipped safely without distorting the weighted average.
- **No feedback loop with LP solver**: `acquisition_cost` MUST be updated strictly from observed real-world telemetry/energy flows, NEVER synced back from `future_plan[0]["acquisition_cost"]` (preserving the Feature `025A` invariant).
- **Immutable LP Solver Core (`lin_fsm.py`)**: The LP solver's existing acquisition-cost gate and objective math remain unchanged (`0` diff to `lin_fsm.py`).

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The system MUST dynamically update `acquisition_cost` (`$/kWh`) whenever the battery is charging, using an energy-weighted rolling average of existing stored energy (`E_prev`) and newly stored charge energy (`E_stored = E_charge * eta_in`).
- **FR-002**: During charging, the system MUST attribute charge energy up to available solar surplus (`max(0, solar_kw - load_kw)`) at `$0.00/kWh`, and any remaining charge energy drawn from the grid (`grid_charge_kwh = max(0, charge_kwh - solar_surplus_kwh)`) at the live `import_price` (`$/kWh`).
- **FR-003**: Energy integration MUST use actual elapsed time (`dt` in hours) between consecutive valid telemetry ticks (capped to prevent outage spikes), never assuming a fixed 5-minute interval per coordinator refresh.
- **FR-004**: During battery discharge or idle intervals (`battery_power >= 0` in discharge-positive convention, or negligible charge below noise threshold), `acquisition_cost` MUST remain unchanged.
- **FR-005**: The system MUST NOT sync `acquisition_cost` from the LP solver's `future_plan` output (preventing any terminal-valuation feedback loop).
- **FR-006**: Updated `acquisition_cost` values MUST persist to `.storage/house_battery_control.cost_data` whenever drift exceeds `$0.0001/kWh`, and restore cleanly on startup.
- **FR-007**: The existing one-shot `acq_cost_override` configuration option MUST continue to reset `acquisition_cost` immediately and resume dynamic tracking from the overridden baseline.
- **FR-008**: The system MUST gracefully skip acquisition-cost updates when required telemetry sensors (SoC, battery power, or import price during grid charge) are unavailable or invalid.
- **FR-009**: The `lin_fsm.py` LP solver core MUST NOT be modified.

### Key Entities

- **Battery Energy Inventory (`E_prev`)**: Current stored energy in kWh (`capacity_kwh * soc / 100.0`).
- **Rolling Acquisition Cost (`acquisition_cost`)**: Energy-weighted average cost basis (`$/kWh`) of energy currently stored in the battery, persisted in `.storage/house_battery_control.cost_data` and exposed via API/dashboard.
- **24-Hour Replay Fixture**: Compact JSON dataset (`specs/067-dynamic-acquisition-cost/fixtures/dec2026_24h_replay.json`) capturing 288 5-minute telemetry intervals and the Dec 9 `20:30` forecast snapshot.

## Assumptions

- Battery power convention inside the coordinator (after applying `battery_power_invert`) is **positive = discharging, negative = charging**.
- One-way charging efficiency is `eta_in = sqrt(round_trip_efficiency)` (matching the LP solver's battery model).
- Allowing `acquisition_cost` to go negative during negative-price grid charging accurately reflects being paid to charge and is already safely bounded by the LP solver's `price_sell > max(0, export_margin)` export floor.
- The `export_margin` config setting (`$0.12/kWh`) remains user-configurable and unchanged by this feature.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Replaying the 24-hour Dec 9–10 telemetry fixture lowers `acquisition_cost` from `$0.09/kWh` at `09:30` to `≤ $0.00/kWh` by `15:30` (`100%` SoC) and holds it constant overnight during self-consumption.
- **SC-002**: With the dynamically tracked Dec 9 evening `acquisition_cost`, the LP solver selects `DISCHARGE_GRID` at Dec 9 `20:30` (`$0.193` FIT, `$0.12` export margin), eliminating the false export block.
- **SC-003**: Tick-rate invariance: replaying the same charging profile at `15s`, `30s`, and `300s` sampling intervals produces the same final `acquisition_cost` within `$0.002/kWh`.
- **SC-004**: 100% of existing unit and integration tests pass with zero regressions and `0` lines changed in `lin_fsm.py`.
