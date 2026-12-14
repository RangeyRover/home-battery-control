"""Tests for Feature 070: Live Reserve Entity Sync & Charge Guards."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from custom_components.house_battery_control.const import (
    CONF_RESERVE_SOC,
    CONF_RESERVE_SOC_ENTITY,
    DEFAULT_MAX_GRID_CHARGE_PRICE,
)
from custom_components.house_battery_control.coordinator import HBCDataUpdateCoordinator
from custom_components.house_battery_control.fsm.base import FSMContext, SolverInputs
from custom_components.house_battery_control.fsm.lin_fsm import (
    FakeBattery,
    LinearBatteryController,
    LinearBatteryStateMachine,
)


def test_max_grid_charge_price_blocks_0710_spike_chasing_charge():
    """Reproduces 07:10 ($1.89 import + $20 forecast spike): cap blocks CHARGE_GRID."""
    price_buy = [1.89, 25.0, 25.0, 0.56, 0.25, 0.25]
    price_sell = [1.57, 20.0, 20.0, 0.37, 0.10, 0.10]
    load_kwh = [0.5 / 12.0] * 6
    pv_kwh = [0.0] * 6
    base_cfg = {
        "capacity_kwh": 27.0,
        "battery_rate_max": 6.3,
        "inverter_limit": 10.0,
        "reserve_soc": 5.0,
        "export_margin": 0.01,
        "round_trip_efficiency": 0.90,
    }
    fsm = LinearBatteryStateMachine()

    # Without cap (0.0): LP gambles on CHARGE_GRID at $1.89 to resell at $20
    ctx_uncapped = FSMContext(
        soc=5.0,
        solar_production=0.0,
        load_power=0.5,
        grid_voltage=240.0,
        current_price=1.89,
        forecast_solar=[],
        forecast_load=[],
        forecast_price=[],
        config={**base_cfg, "max_grid_charge_price": 0.0},
        current_export_price=1.57,
        solver_inputs=SolverInputs(
            price_buy=price_buy, price_sell=price_sell, load_kwh=load_kwh, pv_kwh=pv_kwh
        ),
    )
    res_uncapped = fsm.calculate_next_state(ctx_uncapped)
    assert res_uncapped.state == "CHARGE_GRID"

    # With $0.50 cap: blocks CHARGE_GRID at $1.89, stays SELF_CONSUMPTION
    ctx_capped = FSMContext(
        soc=5.0,
        solar_production=0.0,
        load_power=0.5,
        grid_voltage=240.0,
        current_price=1.89,
        forecast_solar=[],
        forecast_load=[],
        forecast_price=[],
        config={**base_cfg, "max_grid_charge_price": DEFAULT_MAX_GRID_CHARGE_PRICE},
        current_export_price=1.57,
        solver_inputs=SolverInputs(
            price_buy=price_buy, price_sell=price_sell, load_kwh=load_kwh, pv_kwh=pv_kwh
        ),
    )
    res_capped = fsm.calculate_next_state(ctx_capped)
    assert res_capped.state == "SELF_CONSUMPTION"
    assert res_capped.future_plan is not None
    assert res_capped.future_plan[0]["grid_charge_kwh"] < 1e-5
    assert res_capped.future_plan[0]["grid_import_kwh"] == pytest.approx(load_kwh[0], abs=1e-4)


def test_max_grid_charge_price_stays_feasible_when_below_reserve():
    """Being below reserve during a $1.89 spike must stay feasible and wait for cheap grid."""
    ctrl = LinearBatteryController()
    battery = FakeBattery(
        capacity=27.0,
        current_charge=0.10,  # 10% SoC, well below 20% reserve
        charge_limit=6.3,
        discharge_limit=10.0,
    )
    price_buy = [1.89, 1.89, 1.89] + [0.20] * 6
    price_sell = [1.50, 1.50, 1.50] + [0.05] * 6
    load_kwh = [0.6 / 12.0] * 9
    pv_kwh = [0.0] * 9

    _, _, rows = ctrl.propose_state_of_charge(
        battery=battery,
        price_buy=price_buy,
        price_sell=price_sell,
        load_forecast=load_kwh,
        pv_forecast=pv_kwh,
        reserve_soc=20.0,
        max_grid_charge_price=0.50,
    )
    assert len(rows) == 9
    # Zero grid charging during $1.89 steps 0..2
    assert all(rows[i]["grid_charge_kwh"] < 1e-5 for i in range(3))
    # Charges back up once price drops to $0.20
    assert rows[3]["grid_charge_kwh"] > 0.1
    assert rows[-1]["target_soc"] >= 19.9


def test_max_grid_charge_price_still_allows_solar_charging():
    """High grid import price blocks grid charging but still allows free solar charging."""
    ctrl = LinearBatteryController()
    battery = FakeBattery(
        capacity=27.0,
        current_charge=0.30,
        charge_limit=6.3,
        discharge_limit=10.0,
    )
    price_buy = [1.50, 1.50, 1.50, 1.50]
    price_sell = [0.10, 0.10, 0.10, 0.10]
    load_kwh = [1.0 / 12.0] * 4
    pv_kwh = [4.0 / 12.0] * 4  # 3 kW surplus solar

    _, _, rows = ctrl.propose_state_of_charge(
        battery=battery,
        price_buy=price_buy,
        price_sell=price_sell,
        load_forecast=load_kwh,
        pv_forecast=pv_kwh,
        reserve_soc=20.0,
        max_grid_charge_price=0.50,
    )
    assert len(rows) == 4
    assert rows[0]["grid_charge_kwh"] < 1e-5
    assert rows[0]["charge_kwh"] > 0.1  # Charged from solar surplus
    assert rows[-1]["target_soc"] > 30.0


def test_reserve_floor_deadband_suppresses_overnight_standby_drift_pulses():
    """Standby drift <= 0.5% below reserve stays SELF_CONSUMPTION; > 0.5% restores reserve."""
    ctrl = LinearBatteryController()
    price_buy = [0.29] * 6
    price_sell = [0.12] * 6
    load_kwh = [0.5 / 12.0] * 6
    pv_kwh = [0.0] * 6

    # 1. 4.95% SoC vs 5.0% reserve (0.05% drift <= 0.5%) -> NO CHARGE_GRID pulse
    bat_drift_5 = FakeBattery(capacity=27.0, current_charge=0.0495, charge_limit=6.3, discharge_limit=10.0)
    _, _, rows_5 = ctrl.propose_state_of_charge(
        bat_drift_5, price_buy, price_sell, load_kwh, pv_kwh, reserve_soc=5.0
    )
    assert rows_5[0]["state"] == "SELF_CONSUMPTION"
    assert rows_5[0]["grid_charge_kwh"] < 1e-5

    # 2. 19.7% SoC vs 20.0% reserve (0.3% drift <= 0.5%) -> NO CHARGE_GRID pulse
    bat_drift_20 = FakeBattery(capacity=27.0, current_charge=0.197, charge_limit=6.3, discharge_limit=10.0)
    _, _, rows_20 = ctrl.propose_state_of_charge(
        bat_drift_20, price_buy, price_sell, load_kwh, pv_kwh, reserve_soc=20.0
    )
    assert rows_20[0]["state"] == "SELF_CONSUMPTION"
    assert rows_20[0]["grid_charge_kwh"] < 1e-5

    # 3. 15.0% SoC vs 20.0% reserve (5.0% > 0.5%) -> restores reserve normally
    bat_below = FakeBattery(capacity=27.0, current_charge=0.15, charge_limit=6.3, discharge_limit=10.0)
    _, _, rows_below = ctrl.propose_state_of_charge(
        bat_below, price_buy, price_sell, load_kwh, pv_kwh, reserve_soc=20.0
    )
    assert rows_below[0]["state"] == "CHARGE_GRID"
    assert rows_below[-1]["target_soc"] >= 19.9


def test_coordinator_live_reserve_entity_sync_and_fallback():
    """Coordinator reads live reserve entity and falls back cleanly when unavailable."""
    coord = HBCDataUpdateCoordinator.__new__(HBCDataUpdateCoordinator)
    coord.hass = MagicMock()
    coord.config = {
        CONF_RESERVE_SOC: 10.0,
        CONF_RESERVE_SOC_ENTITY: "number.powerwall_2_backup_reserve",
    }

    # Live entity = 20.0
    state_obj = MagicMock()
    state_obj.state = "20.0"
    coord.hass.states.get.return_value = state_obj
    assert coord._get_effective_reserve_soc() == pytest.approx(20.0)

    # Spike drops live entity -> 5.0
    state_obj.state = "5.0"
    assert coord._get_effective_reserve_soc() == pytest.approx(5.0)

    # Unavailable -> falls back to static 10.0
    state_obj.state = "unavailable"
    assert coord._get_effective_reserve_soc() == pytest.approx(10.0)

    # Unset entity -> static 10.0
    coord.config = {CONF_RESERVE_SOC: 10.0}
    assert coord._get_effective_reserve_soc() == pytest.approx(10.0)
