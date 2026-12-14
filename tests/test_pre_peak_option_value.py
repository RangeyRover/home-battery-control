"""Tests for Feature 069: Pre-Peak Stored-Energy Option Value."""

from __future__ import annotations

import pytest
from custom_components.house_battery_control.const import DEFAULT_PRE_PEAK_OPTION_VALUE
from custom_components.house_battery_control.fsm.base import FSMContext, SolverInputs
from custom_components.house_battery_control.fsm.lin_fsm import (
    FakeBattery,
    LinearBatteryController,
    LinearBatteryStateMachine,
)


def _build_sa_1345_scenario():
    """Reproduce the 13:45 SA hot-afternoon screenshot (5-min steps, 16:00 = step 27)."""
    blocks = [
        # (steps, buy, sell, pv_kw, load_kw)
        (3, 0.33, 0.22, 3.87, 5.76),   # 13:45..14:00
        (6, 0.30, 0.19, 3.78, 6.02),   # 14:00..14:30
        (6, 0.29, 0.18, 3.62, 6.16),   # 14:30..15:00
        (6, 0.27, 0.16, 3.48, 6.23),   # 15:00..15:30
        (6, 0.26, 0.15, 3.24, 6.23),   # 15:30..16:00 -> step 27 = 16:00
        (6, 0.33, 0.16, 2.94, 6.27),   # 16:00..16:30
        (6, 0.32, 0.15, 2.59, 6.16),   # 16:30..17:00
        (6, 0.60, 0.28, 2.20, 4.50),   # 17:00..17:30
        (6, 0.60, 0.29, 1.74, 4.37),   # 17:30..18:00
        (6, 0.60, 0.29, 1.21, 3.32),   # 18:00..18:30
        (6, 0.60, 0.30, 0.75, 2.91),   # 18:30..19:00
        (6, 0.60, 0.30, 0.31, 1.54),   # 19:00..19:30
        (6, 0.60, 0.30, 0.04, 1.74),   # 19:30..20:00
        (6, 0.60, 0.29, 0.01, 1.60),   # 20:00..20:30
        (6, 0.60, 0.29, 0.00, 2.29),   # 20:30..21:00
        (6, 0.34, 0.16, 0.00, 2.81),   # 21:00..21:30
        (6, 0.34, 0.16, 0.00, 1.87),   # 21:30..22:00
        (6, 0.34, 0.16, 0.00, 1.72),   # 22:00..22:30
        (6, 0.32, 0.15, 0.00, 1.43),   # 22:30..23:00
        (6, 0.31, 0.14, 0.00, 1.26),   # 23:00..23:30
        (6, 0.31, 0.13, 0.00, 1.01),   # 23:30..00:00
        (12, 0.30, 0.12, 0.00, 1.00),  # 00:00..01:00
        (42, 0.29, 0.12, 0.00, 1.00),  # 01:00..04:30
        (18, 0.30, 0.12, 0.00, 1.00),  # 04:30..06:00
        (12, 0.25, 0.08, 0.05, 0.98),  # 06:00..07:00
        (12, 0.20, 0.03, 0.45, 1.10),  # 07:00..08:00
    ]
    price_buy, price_sell, pv_kwh, load_kwh = [], [], [], []
    for count, buy, sell, pv, load in blocks:
        price_buy.extend([buy] * count)
        price_sell.extend([sell] * count)
        pv_kwh.extend([pv / 12.0] * count)
        load_kwh.extend([load / 12.0] * count)
    return price_buy, price_sell, pv_kwh, load_kwh, 27


def test_sa_1345_hot_afternoon_charges_near_full_by_1600():
    """With $0.08/kWh pre-peak option value, LP tops up to near-full by 16:00."""
    price_buy, price_sell, pv_kwh, load_kwh, peak_step = _build_sa_1345_scenario()
    config = {
        "capacity_kwh": 27.0,
        "battery_rate_max": 6.3,
        "inverter_limit": 10.0,
        "reserve_soc": 5.0,
        "export_margin": 0.01,
        "round_trip_efficiency": 0.90,
    }
    fsm = LinearBatteryStateMachine()

    # Baseline (option_value = 0.0): stops around ~65-75% at 16:00
    ctx_base = FSMContext(
        soc=44.0,
        solar_production=3.87,
        load_power=5.76,
        grid_voltage=240.0,
        current_price=price_buy[0],
        forecast_solar=[],
        forecast_load=[],
        forecast_price=[],
        config=config,
        acquisition_cost=0.0,
        current_export_price=price_sell[0],
        solver_inputs=SolverInputs(
            price_buy=price_buy,
            price_sell=price_sell,
            load_kwh=load_kwh,
            pv_kwh=pv_kwh,
            pre_peak_step=peak_step,
            pre_peak_option_value=0.0,
        ),
    )
    res_base = fsm.calculate_next_state(ctx_base)
    assert res_base.future_plan is not None
    soc_1600_base = res_base.future_plan[peak_step - 1]["target_soc"]
    assert soc_1600_base < 75.0

    # With pre-peak option value ($0.08/kWh): charges earlier to enter 16:00 near-full
    ctx_opt = FSMContext(
        soc=44.0,
        solar_production=3.87,
        load_power=5.76,
        grid_voltage=240.0,
        current_price=price_buy[0],
        forecast_solar=[],
        forecast_load=[],
        forecast_price=[],
        config=config,
        acquisition_cost=0.0,
        current_export_price=price_sell[0],
        solver_inputs=SolverInputs(
            price_buy=price_buy,
            price_sell=price_sell,
            load_kwh=load_kwh,
            pv_kwh=pv_kwh,
            pre_peak_step=peak_step,
            pre_peak_option_value=DEFAULT_PRE_PEAK_OPTION_VALUE,
        ),
    )
    res_opt = fsm.calculate_next_state(ctx_opt)
    assert res_opt.future_plan is not None
    soc_1600_opt = res_opt.future_plan[peak_step - 1]["target_soc"]
    assert soc_1600_opt >= 88.0
    assert soc_1600_opt > soc_1600_base + 15.0


def test_expensive_afternoon_does_not_force_daytime_charging():
    """When afternoon import ($0.50) is much higher than overnight ($0.20), do not charge."""
    ctrl = LinearBatteryController()
    battery = FakeBattery(
        capacity=27.0,
        current_charge=0.50,
        charge_limit=6.3,
        discharge_limit=10.0,
    )
    # 6 afternoon steps at $0.50, then 18 overnight steps at $0.20
    price_buy = [0.50] * 6 + [0.20] * 18
    price_sell = [0.05] * 24
    load_kwh = [1.0 / 12.0] * 24
    pv_kwh = [0.0] * 24

    _, _, rows = ctrl.propose_state_of_charge(
        battery=battery,
        price_buy=price_buy,
        price_sell=price_sell,
        load_forecast=load_kwh,
        pv_forecast=pv_kwh,
        reserve_soc=5.0,
        pre_peak_step=6,
        pre_peak_option_value=DEFAULT_PRE_PEAK_OPTION_VALUE,
    )
    # Must NOT grid-charge during the $0.50 afternoon window
    assert all(row["grid_charge_kwh"] < 1e-4 for row in rows[:6])


def test_meter_cost_reporting_unaffected_by_option_credit():
    """Cumulative meter cash flow must reflect real meter dollars, not option credits."""
    ctrl = LinearBatteryController()
    battery = FakeBattery(
        capacity=27.0,
        current_charge=0.40,
        charge_limit=6.3,
        discharge_limit=10.0,
    )
    price_buy = [0.26] * 6 + [0.60] * 6 + [0.29] * 12
    price_sell = [0.10] * 24
    load_kwh = [1.5 / 12.0] * 24
    pv_kwh = [0.0] * 24

    _, projected_cost, rows = ctrl.propose_state_of_charge(
        battery=battery,
        price_buy=price_buy,
        price_sell=price_sell,
        load_forecast=load_kwh,
        pv_forecast=pv_kwh,
        cumulative_cost=100.0,
        reserve_soc=5.0,
        pre_peak_step=6,
        pre_peak_option_value=DEFAULT_PRE_PEAK_OPTION_VALUE,
    )
    expected_cash = sum(
        r["grid_import_kwh"] * r["import_price"] - r["grid_export_kwh"] * r["export_price"]
        for r in rows
    )
    assert projected_cost == pytest.approx(expected_cash, abs=1e-5)
    assert rows[-1]["cumulative_cost"] == pytest.approx(100.0 + expected_cash, abs=1e-5)


def test_boundary_safety_for_invalid_pre_peak_step():
    """Out-of-range or disabled pre_peak_step leaves baseline behavior unchanged."""
    ctrl = LinearBatteryController()
    battery = FakeBattery(
        capacity=27.0,
        current_charge=0.50,
        charge_limit=6.3,
        discharge_limit=10.0,
    )
    price_buy = [0.28] * 12
    price_sell = [0.10] * 12
    load_kwh = [1.2 / 12.0] * 12
    pv_kwh = [0.0] * 12

    base_soc, base_cost, _ = ctrl.propose_state_of_charge(
        battery, price_buy, price_sell, load_kwh, pv_kwh, reserve_soc=5.0
    )
    for bad_step in (None, 0, 12, 50):
        soc, cost, _ = ctrl.propose_state_of_charge(
            battery,
            price_buy,
            price_sell,
            load_kwh,
            pv_kwh,
            reserve_soc=5.0,
            pre_peak_step=bad_step,
            pre_peak_option_value=DEFAULT_PRE_PEAK_OPTION_VALUE,
        )
        assert soc == pytest.approx(base_soc, abs=1e-6)
        assert cost == pytest.approx(base_cost, abs=1e-6)
