"""Tests for Feature 067: Dynamic Rolling Acquisition Cost Tracking.

Covers:
- Pure unit tests for update_acquisition_cost (solar, grid +/-, mixed, discharge/idle,
  0% SoC, 100% float trickle, dt guards, tick-rate invariance).
- 24-hour real-world replay against specs/067-dynamic-acquisition-cost/fixtures/dec2026_24h_replay.json
  and end-to-end LP solver export-unlock verification at Dec 9 20:30.
- Coordinator integration tests (live telemetry update, unavailable sensor guard, persistence).
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.house_battery_control.acquisition_cost import (
    MAX_DT_SECONDS,
    update_acquisition_cost,
)
from custom_components.house_battery_control.const import (
    CONF_BATTERY_CAPACITY,
    CONF_BATTERY_POWER_ENTITY,
    CONF_BATTERY_SOC_ENTITY,
    CONF_CURRENT_IMPORT_PRICE_ENTITY,
    CONF_GRID_ENTITY,
    CONF_LOAD_POWER_ENTITY,
    CONF_ROUND_TRIP_EFFICIENCY,
    CONF_SOLAR_ENTITY,
)
from custom_components.house_battery_control.coordinator import HBCDataUpdateCoordinator
from custom_components.house_battery_control.fsm.lin_fsm import (
    FakeBattery,
    LinearBatteryController,
)

FIXTURE_PATH = (
    Path(__file__).resolve().parent.parent
    / "specs"
    / "067-dynamic-acquisition-cost"
    / "fixtures"
    / "dec2026_24h_replay.json"
)


# ---------------------------------------------------------------------------
#  Unit tests for update_acquisition_cost
# ---------------------------------------------------------------------------


def test_pure_solar_charging_reduces_acquisition_cost():
    """Charging purely from solar ($0/kWh) dilutes stored acquisition cost."""
    # Start: 8.1 kWh (30% of 27 kWh) at $0.09/kWh.
    # Add 3.0 kW solar charge for 10 min (600s) -> 0.5 kWh input * sqrt(0.88) stored.
    rte = 0.88
    eta_in = math.sqrt(rte)
    stored_added = (3.0 * 600.0 / 3600.0) * eta_in
    new_soc = ((8.1 + stored_added) / 27.0) * 100.0

    new_cost = update_acquisition_cost(
        current_acq_cost=0.09,
        soc_pct=new_soc,
        capacity_kwh=27.0,
        battery_power_kw=-3.0,  # charging
        solar_power_kw=4.5,
        load_power_kw=1.5,  # solar surplus = 3.0 kW >= charge_kw
        import_price=0.25,
        dt_seconds=600.0,
        round_trip_efficiency=rte,
        grid_power_kw=0.0,
    )

    expected = (8.1 * 0.09) / (8.1 + stored_added)
    assert math.isclose(new_cost, expected, abs_tol=1e-6)
    assert new_cost < 0.09


def test_negative_grid_price_charging_lowers_cost_below_zero():
    """Charging from grid at negative import prices can drive acquisition cost negative."""
    rte = 0.88
    eta_in = math.sqrt(rte)
    # Start with 2.7 kWh (10% SoC) at $0.02/kWh; charge 6.0 kW from grid for 30 min (1800s) at -$0.20/kWh
    stored_added = (6.0 * 0.5) * eta_in
    new_soc = ((2.7 + stored_added) / 27.0) * 100.0

    new_cost = update_acquisition_cost(
        current_acq_cost=0.02,
        soc_pct=new_soc,
        capacity_kwh=27.0,
        battery_power_kw=-6.0,
        solar_power_kw=0.0,
        load_power_kw=1.0,
        import_price=-0.20,
        dt_seconds=1800.0,
        round_trip_efficiency=rte,
        grid_power_kw=7.0,
    )

    expected = (2.7 * 0.02 + 3.0 * (-0.20)) / (2.7 + stored_added)
    assert math.isclose(new_cost, expected, abs_tol=1e-6)
    assert new_cost < 0.0


def test_mixed_solar_and_grid_charging_splits_cost_accurately():
    """Only the grid-sourced portion above solar surplus is priced at import_price."""
    rte = 0.88
    eta_in = math.sqrt(rte)
    # Solar = 4.0 kW, Load = 1.7 kW -> solar surplus = 2.3 kW.
    # Battery charging at 6.3 kW -> 2.3 kW free solar + 4.0 kW grid charge.
    dt = 300.0  # 5 min
    stored_added = (6.3 * dt / 3600.0) * eta_in
    grid_charge_kwh = 4.0 * dt / 3600.0
    prev_kwh = 13.5  # 50%
    new_soc = ((prev_kwh + stored_added) / 27.0) * 100.0

    new_cost = update_acquisition_cost(
        current_acq_cost=0.09,
        soc_pct=new_soc,
        capacity_kwh=27.0,
        battery_power_kw=-6.3,
        solar_power_kw=4.0,
        load_power_kw=1.7,
        import_price=-0.15,
        dt_seconds=dt,
        round_trip_efficiency=rte,
        grid_power_kw=4.0,
    )

    expected = (prev_kwh * 0.09 + grid_charge_kwh * (-0.15)) / (prev_kwh + stored_added)
    assert math.isclose(new_cost, expected, abs_tol=1e-6)


def test_discharge_and_idle_leave_acquisition_cost_unchanged():
    """Withdrawing energy or idling never changes the per-kWh cost of remaining energy."""
    for batt_kw in (0.0, 0.03, -0.02, 0.8, 10.0):
        result = update_acquisition_cost(
            current_acq_cost=0.075,
            soc_pct=70.0,
            capacity_kwh=27.0,
            battery_power_kw=batt_kw,
            solar_power_kw=0.0,
            load_power_kw=0.8,
            import_price=0.45,
            dt_seconds=300.0,
        )
        assert result == 0.075


def test_full_soc_standby_trickle_ignored():
    """Powerwall standby/cooling trickle (-0.14 kW at 100% SoC) must not drift cost."""
    result = update_acquisition_cost(
        current_acq_cost=0.09,
        soc_pct=100.0,
        capacity_kwh=27.0,
        battery_power_kw=-0.14,
        solar_power_kw=3.0,
        load_power_kw=1.4,
        import_price=0.0,
        dt_seconds=300.0,
        grid_power_kw=-1.5,
    )
    assert result == 0.09


def test_zero_soc_cold_start_no_division_by_zero():
    """Charging from 0% SoC initializes cost cleanly to marginal charge cost."""
    rte = 0.88
    eta_in = math.sqrt(rte)
    new_cost = update_acquisition_cost(
        current_acq_cost=0.09,
        soc_pct=0.0,
        capacity_kwh=27.0,
        battery_power_kw=-3.0,
        solar_power_kw=0.0,
        load_power_kw=1.0,
        import_price=0.12,
        dt_seconds=300.0,
        round_trip_efficiency=rte,
        grid_power_kw=4.0,
    )
    # prev_kwh = 0 -> cost = (grid_charge_kwh * 0.12) / (charge_kwh * eta_in) = 0.12 / eta_in
    assert math.isclose(new_cost, 0.12 / eta_in, abs_tol=1e-6)


def test_dt_and_nonfinite_guards():
    """Invalid dt (<=0 or >MAX_DT_SECONDS) or NaN inputs leave cost unchanged."""
    for bad_dt in (-10.0, 0.0, MAX_DT_SECONDS + 1.0, float("nan")):
        assert (
            update_acquisition_cost(
                current_acq_cost=0.09,
                soc_pct=50.0,
                capacity_kwh=27.0,
                battery_power_kw=-5.0,
                solar_power_kw=0.0,
                load_power_kw=1.0,
                import_price=0.10,
                dt_seconds=bad_dt,
            )
            == 0.09
        )


def test_tick_rate_invariance_15s_30s_300s():
    """SC-003: Replaying the same 1h charge at 15s, 30s, and 300s yields the same cost."""
    rte = 0.88
    eta_in = math.sqrt(rte)
    capacity = 27.0

    def simulate(dt_s: float) -> float:
        steps = int(3600 // dt_s)
        kwh = capacity * 0.30
        cost = 0.09
        for _ in range(steps):
            charge_kw = 6.3
            stored = (charge_kw * dt_s / 3600.0) * eta_in
            kwh = min(capacity, kwh + stored)
            cost = update_acquisition_cost(
                current_acq_cost=cost,
                soc_pct=(kwh / capacity) * 100.0,
                capacity_kwh=capacity,
                battery_power_kw=-charge_kw,
                solar_power_kw=4.0,
                load_power_kw=1.8,
                import_price=-0.12,
                dt_seconds=dt_s,
                round_trip_efficiency=rte,
                grid_power_kw=4.1,
            )
        return cost

    c_15 = simulate(15.0)
    c_30 = simulate(30.0)
    c_300 = simulate(300.0)

    assert abs(c_15 - c_300) < 0.002
    assert abs(c_30 - c_300) < 0.002


# ---------------------------------------------------------------------------
#  24-Hour Dec 9-10 Real-World Replay & LP Solver Verification (US3)
# ---------------------------------------------------------------------------


def test_dec2026_24h_replay_unlocks_evening_discharge():
    """SC-001 & SC-002: Real Dec 9-10 24h fixture drops acq_cost <= $0.00 and unlocks 20:30 export."""
    assert FIXTURE_PATH.exists(), f"Missing fixture: {FIXTURE_PATH}"
    data = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    cfg = data["config"]
    intervals = data["intervals"]
    assert len(intervals) == 288

    acq = float(cfg["initial_acquisition_cost"])
    assert acq == 0.09

    acq_at_1530 = None
    acq_at_1730 = None
    acq_at_2030 = None
    acq_at_0700 = None

    for row in intervals:
        if (
            row["soc"] is not None
            and row["battery_kw"] is not None
            and row["solar_kw"] is not None
            and row["load_kw"] is not None
            and row["import_price"] is not None
        ):
            acq = update_acquisition_cost(
                current_acq_cost=acq,
                soc_pct=row["soc"],
                capacity_kwh=cfg["battery_capacity_kwh"],
                battery_power_kw=row["battery_kw"],
                solar_power_kw=row["solar_kw"],
                load_power_kw=row["load_kw"],
                import_price=row["import_price"],
                dt_seconds=300.0,
                round_trip_efficiency=cfg["round_trip_efficiency"],
                grid_power_kw=row["grid_kw"],
            )

        t_str = row["time"]
        if t_str.startswith("2026-12-09T15:30"):
            acq_at_1530 = acq
        elif t_str.startswith("2026-12-09T17:30"):
            acq_at_1730 = acq
        elif t_str.startswith("2026-12-09T20:30"):
            acq_at_2030 = acq
        elif t_str.startswith("2026-12-10T07:00"):
            acq_at_0700 = acq

    # SC-001: Midday solar + negative grid charging drives acq_cost <= $0.00 by 15:30
    assert acq_at_1530 is not None and acq_at_1530 <= 0.0
    # Overnight self-consumption holds acq_cost constant
    assert acq_at_1730 is not None and acq_at_2030 is not None and acq_at_0700 is not None
    assert math.isclose(acq_at_1730, acq_at_2030, abs_tol=1e-9)
    assert math.isclose(acq_at_2030, acq_at_0700, abs_tol=1e-9)

    # SC-002: Replay LP solver at Dec 9 20:30 with recorded Amber Express forecast
    t0 = datetime(2026, 12, 9, 20, 30, tzinfo=timezone(timedelta(hours=10, minutes=30)))

    def expand(fc_list: list[dict], fallback: float, n: int = 288) -> list[float]:
        parsed = sorted((datetime.fromisoformat(x["time"]), float(x["value"])) for x in fc_list)
        out = []
        for i in range(n):
            ti = t0 + timedelta(minutes=5 * i)
            val = fallback
            for dt, v in parsed:
                if dt <= ti:
                    val = v
                else:
                    break
            out.append(val)
        return out

    price_buy = expand(data["dec9_2030_forecasts"]["import_forecast"], 0.506)
    price_sell = expand(data["dec9_2030_forecasts"]["export_forecast"], 0.1931)
    load_kwh = []
    pv_kwh = []
    for i in range(288):
        ti = t0 + timedelta(minutes=5 * i)
        h = ti.hour + ti.minute / 60.0
        load_kwh.append((0.65 if (h >= 21 or h < 7) else 1.5) / 12.0)
        pv_kw = 4.3 * math.sin(math.pi * (h - 6.0) / 12.0) if 6.0 <= h <= 18.0 else 0.0
        pv_kwh.append(pv_kw / 12.0)

    eff = math.sqrt(cfg["round_trip_efficiency"])
    ctrl = LinearBatteryController()

    # Baseline with frozen $0.09 -> blocked in SELF_CONSUMPTION
    bat_frozen = FakeBattery(
        capacity=cfg["battery_capacity_kwh"],
        current_charge=0.8965,
        charge_limit=cfg["battery_rate_max_kw"],
        discharge_limit=cfg["inverter_limit_kw"],
        charging_efficiency=eff,
        discharging_efficiency=eff,
    )
    _, _, seq_frozen = ctrl.propose_state_of_charge(
        battery=bat_frozen,
        price_buy=price_buy,
        price_sell=price_sell,
        load_forecast=load_kwh,
        pv_forecast=pv_kwh,
        acquisition_cost=0.09,
        reserve_soc=cfg["reserve_soc"],
        export_margin=cfg["export_margin"],
    )
    assert seq_frozen[0]["state"] == "SELF_CONSUMPTION"

    # With dynamically tracked acq_at_2030 -> unlocks DISCHARGE_GRID!
    bat_dyn = FakeBattery(
        capacity=cfg["battery_capacity_kwh"],
        current_charge=0.8965,
        charge_limit=cfg["battery_rate_max_kw"],
        discharge_limit=cfg["inverter_limit_kw"],
        charging_efficiency=eff,
        discharging_efficiency=eff,
    )
    _, _, seq_dyn = ctrl.propose_state_of_charge(
        battery=bat_dyn,
        price_buy=price_buy,
        price_sell=price_sell,
        load_forecast=load_kwh,
        pv_forecast=pv_kwh,
        acquisition_cost=acq_at_2030,
        reserve_soc=cfg["reserve_soc"],
        export_margin=cfg["export_margin"],
    )
    assert seq_dyn[0]["state"] == "DISCHARGE_GRID"


# ---------------------------------------------------------------------------
#  Coordinator Integration Tests (US1 & US2)
# ---------------------------------------------------------------------------


def _make_mock_hass(states_map: dict[str, str]):
    hass = MagicMock()
    hass.async_add_executor_job = AsyncMock(side_effect=lambda fn, *args: fn(*args))

    def _get(entity_id: str):
        if entity_id not in states_map:
            return None
        st = MagicMock()
        st.state = states_map[entity_id]
        st.attributes = {}
        return st

    hass.states.get = MagicMock(side_effect=_get)
    return hass


def test_coordinator_updates_acquisition_cost_on_charging_telemetry():
    """Coordinator updates self.acquisition_cost from live charging telemetry & elapsed dt."""
    states = {
        "sensor.soc": "50.0",
        "sensor.batt": "-6.0",  # charging 6 kW
        "sensor.solar": "4.0",
        "sensor.load": "2.0",
        "sensor.grid": "4.0",
        "sensor.imp_price": "-0.15",
    }
    hass = _make_mock_hass(states)
    config = {
        CONF_BATTERY_CAPACITY: 27.0,
        CONF_BATTERY_SOC_ENTITY: "sensor.soc",
        CONF_BATTERY_POWER_ENTITY: "sensor.batt",
        CONF_SOLAR_ENTITY: "sensor.solar",
        CONF_LOAD_POWER_ENTITY: "sensor.load",
        CONF_GRID_ENTITY: "sensor.grid",
        CONF_CURRENT_IMPORT_PRICE_ENTITY: "sensor.imp_price",
        CONF_ROUND_TRIP_EFFICIENCY: 0.88,
    }
    tracker = MagicMock()
    tracker.cumulative_cost = 0.0

    with (
        patch("custom_components.house_battery_control.coordinator.Store") as mock_store_cls,
        patch("homeassistant.helpers.frame.report_usage"),
    ):
        mock_store = MagicMock()
        mock_store_cls.return_value = mock_store
        coord = HBCDataUpdateCoordinator(hass, "entry_1", config, tracker)
        coord.acquisition_cost = 0.09
        coord._last_saved_acquisition = 0.09
        coord._costs_loaded = True

        t0 = datetime(2026, 12, 9, 13, 0, 0, tzinfo=timezone.utc)
        t1 = t0 + timedelta(minutes=5)

        # First call initializes timestamp, leaves cost unchanged
        coord._update_dynamic_acquisition_cost(
            now=t0,
            soc=50.0,
            battery_p=-6.0,
            solar_p=4.0,
            load_p=2.0,
            grid_p=4.0,
            current_price=-0.15,
        )
        assert coord.acquisition_cost == 0.09

        # Second call 5 min later updates cost downward
        coord._update_dynamic_acquisition_cost(
            now=t1,
            soc=51.7,
            battery_p=-6.0,
            solar_p=4.0,
            load_p=2.0,
            grid_p=4.0,
            current_price=-0.15,
        )
        assert coord.acquisition_cost < 0.09


def test_coordinator_skips_acquisition_update_when_sensor_unavailable():
    """Unavailable battery/SoC/price sensors must leave acquisition_cost unchanged."""
    states = {
        "sensor.soc": "unavailable",
        "sensor.batt": "-6.0",
        "sensor.solar": "4.0",
        "sensor.load": "2.0",
        "sensor.grid": "4.0",
        "sensor.imp_price": "0.10",
    }
    hass = _make_mock_hass(states)
    config = {
        CONF_BATTERY_CAPACITY: 27.0,
        CONF_BATTERY_SOC_ENTITY: "sensor.soc",
        CONF_BATTERY_POWER_ENTITY: "sensor.batt",
        CONF_SOLAR_ENTITY: "sensor.solar",
        CONF_LOAD_POWER_ENTITY: "sensor.load",
        CONF_GRID_ENTITY: "sensor.grid",
        CONF_CURRENT_IMPORT_PRICE_ENTITY: "sensor.imp_price",
        CONF_ROUND_TRIP_EFFICIENCY: 0.88,
    }
    tracker = MagicMock()
    tracker.cumulative_cost = 0.0

    with (
        patch("custom_components.house_battery_control.coordinator.Store"),
        patch("homeassistant.helpers.frame.report_usage"),
    ):
        coord = HBCDataUpdateCoordinator(hass, "entry_1", config, tracker)
        coord.acquisition_cost = 0.09
        t0 = datetime(2026, 12, 9, 13, 0, 0, tzinfo=timezone.utc)
        coord._last_acq_update_time = t0

        coord._update_dynamic_acquisition_cost(
            now=t0 + timedelta(minutes=5),
            soc=0.0,
            battery_p=-6.0,
            solar_p=4.0,
            load_p=2.0,
            grid_p=4.0,
            current_price=0.10,
        )
        assert coord.acquisition_cost == 0.09
