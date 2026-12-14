"""Tests for Feature 068: Empirical Export Forecast Realization ("Cry Wolf") Tracker."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from custom_components.house_battery_control.const import PRICING_MODE_FIXED_TOU
from custom_components.house_battery_control.export_credibility import (
    FACTOR_CAP,
    FACTOR_FLOOR,
    ExportCredibilityTracker,
)
from custom_components.house_battery_control.fsm.base import FSMContext, SolverInputs
from custom_components.house_battery_control.fsm.lin_fsm import (
    FakeBattery,
    LinearBatteryController,
    LinearBatteryStateMachine,
)


def _make_rates(
    base: datetime,
    export_prices: list[float],
    import_prices: list[float] | None = None,
    synthetic_from: int | None = None,
) -> list[dict]:
    rows = []
    for i, exp in enumerate(export_prices):
        start = base + timedelta(minutes=5 * i)
        imp = import_prices[i] if import_prices else max(exp + 0.15, 0.25)
        rows.append(
            {
                "start": start,
                "end": start + timedelta(minutes=5),
                "import_price": imp,
                "export_price": exp,
                "synthetic": synthetic_from is not None and i >= synthetic_from,
            }
        )
    return rows


def test_write_once_capture_preserves_early_mirage():
    """Late-stage forecast collapse at +5m must not overwrite the +25m mirage."""
    tracker = ExportCredibilityTracker()
    t0 = datetime(2026, 12, 12, 9, 0, 0, tzinfo=timezone.utc)
    target_slot = t0 + timedelta(minutes=25)  # +25m -> short bucket

    # At t0, target_slot (+25m) promises $1.00; other slots below $0.15 noise floor
    rates_t0 = _make_rates(t0, [0.05] * 5 + [1.00] + [0.05] * 10)
    tracker.observe_and_update(t0, rates_t0, current_export_price=0.50)
    assert tracker._pending_short[target_slot] == pytest.approx(1.00)

    # 20 minutes later (+5m out), forecast collapses to $0.55 — must NOT overwrite $1.00
    t_late = t0 + timedelta(minutes=20)
    rates_late = _make_rates(t_late, [0.50, 0.55] + [0.50] * 10)
    tracker.observe_and_update(t_late, rates_late, current_export_price=0.50)
    assert tracker._pending_short[target_slot] == pytest.approx(1.00)

    # At target_slot, live price settles at $0.50 -> sample ratio = 0.50 / 1.00 = 0.50
    rates_settle = _make_rates(target_slot, [0.50] * 12)
    updated = tracker.observe_and_update(target_slot, rates_settle, current_export_price=0.50)
    assert updated is True
    assert tracker.samples_short == 1
    assert tracker.short_factor == pytest.approx(0.875)  # 0.25*0.5 + 0.75*1.0


def test_rolling_mirage_converges_within_45_minutes():
    """Sustained 50% realization drops both factors sharply within ~45 minutes."""
    tracker = ExportCredibilityTracker()
    t0 = datetime(2026, 12, 12, 8, 0, 0, tzinfo=timezone.utc)

    # Simulate 24 five-minute ticks (2 hours): live is $0.55, +15..90m promises $1.10
    for step in range(24):
        now = t0 + timedelta(minutes=5 * step)
        # Slot 0..2 = 0.55, Slot 3..20 (+15m..+100m) = 1.10
        exports = [0.55, 0.55, 0.55] + [1.10] * 18
        rates = _make_rates(now, exports)
        tracker.observe_and_update(now, rates, current_export_price=0.55)

    # Both short and medium factors should converge near 0.50 (well below 0.60)
    assert tracker.samples_short >= 12
    assert tracker.samples_medium >= 10
    assert FACTOR_FLOOR <= tracker.short_factor < 0.56
    assert FACTOR_FLOOR <= tracker.medium_factor < 0.56


def test_honest_market_stays_near_one_and_never_exceeds_cap():
    """Accurate or conservative forecasts keep factors at 1.0 (never > 1.0)."""
    tracker = ExportCredibilityTracker()
    t0 = datetime(2026, 12, 12, 8, 0, 0, tzinfo=timezone.utc)

    for step in range(20):
        now = t0 + timedelta(minutes=5 * step)
        exports = [0.80] * 20
        rates = _make_rates(now, exports)
        # Actual settles slightly higher ($0.90) than forecast ($0.80)
        tracker.observe_and_update(now, rates, current_export_price=0.90)

    assert tracker.short_factor == pytest.approx(FACTOR_CAP)
    assert tracker.medium_factor == pytest.approx(FACTOR_CAP)


def test_low_price_daytime_noise_is_ignored():
    """Forecasts below $0.15/kWh do not pollute credibility factors."""
    tracker = ExportCredibilityTracker()
    t0 = datetime(2026, 12, 12, 2, 0, 0, tzinfo=timezone.utc)

    for step in range(15):
        now = t0 + timedelta(minutes=5 * step)
        exports = [0.08] * 20
        rates = _make_rates(now, exports)
        tracker.observe_and_update(now, rates, current_export_price=0.01)

    assert tracker.samples_short == 0
    assert tracker.samples_medium == 0
    assert tracker.short_factor == pytest.approx(1.0)
    assert tracker.medium_factor == pytest.approx(1.0)


def test_idle_half_life_recovery_toward_one():
    """Quiet periods smoothly decay credibility penalty back toward 1.0 (12h half-life)."""
    tracker = ExportCredibilityTracker()
    t0 = datetime(2026, 12, 12, 10, 0, 0, tzinfo=timezone.utc)
    tracker.short_factor = 0.50
    tracker.medium_factor = 0.50
    tracker._last_short_sample_ts = t0
    tracker._last_medium_sample_ts = t0

    sf_12h, mf_12h = tracker.get_effective_factors(t0 + timedelta(hours=12))
    assert sf_12h == pytest.approx(0.75, abs=1e-4)
    assert mf_12h == pytest.approx(0.75, abs=1e-4)

    sf_24h, mf_24h = tracker.get_effective_factors(t0 + timedelta(hours=24))
    assert sf_24h == pytest.approx(0.875, abs=1e-4)
    assert mf_24h == pytest.approx(0.875, abs=1e-4)


def test_fixed_tou_synthetic_slot0_and_negative_export_bypass():
    """Fixed TOU, slot 0, synthetic rows, and non-positive FiT always get weight 1.0."""
    tracker = ExportCredibilityTracker()
    tracker.short_factor = 0.50
    tracker.medium_factor = 0.40
    t0 = datetime(2026, 12, 12, 9, 40, 0, tzinfo=timezone.utc)

    # 12 slots: slot 0 positive, slots 1..6 (5..30m) mix of positive & negative,
    # slots 7..9 (>30m) positive, slots 10..11 synthetic
    exports = [0.56, 0.50, -0.05, 0.0, 0.60, 0.75, 0.87, 0.82, 0.93, 1.14, 0.70, 0.70]
    rates = _make_rates(t0, exports, synthetic_from=10)

    # Fixed TOU -> all 1.0
    assert tracker.build_weights(rates, t0, pricing_mode=PRICING_MODE_FIXED_TOU) == [1.0] * 12

    # Amber mode
    weights = tracker.build_weights(rates, t0, pricing_mode="amber")
    assert weights[0] == 1.0               # live slot 0 never discounted
    assert weights[1] == pytest.approx(0.50)  # +5m positive -> short_factor
    assert weights[2] == 1.0               # negative export -> 1.0
    assert weights[3] == 1.0               # zero export -> 1.0
    assert weights[6] == pytest.approx(0.50)  # +30m -> short_factor
    assert weights[7] == pytest.approx(0.40)  # +35m -> medium_factor
    assert weights[9] == pytest.approx(0.40)  # +45m -> medium_factor
    assert weights[10] == 1.0              # synthetic -> 1.0
    assert weights[11] == 1.0              # synthetic -> 1.0


def test_persistence_round_trip_and_corrupt_data_safety():
    """Tracker serializes and restores cleanly, ignoring malformed payloads."""
    tracker = ExportCredibilityTracker()
    t0 = datetime(2026, 12, 12, 10, 0, 0, tzinfo=timezone.utc)
    tracker.short_factor = 0.62
    tracker.medium_factor = 0.47
    tracker.samples_short = 8
    tracker.samples_medium = 5
    tracker._last_short_sample_ts = t0
    tracker._last_medium_sample_ts = t0

    restored = ExportCredibilityTracker()
    restored.load_from_dict(tracker.to_dict())
    assert restored.short_factor == pytest.approx(0.62)
    assert restored.medium_factor == pytest.approx(0.47)
    assert restored.samples_short == 8
    assert restored.samples_medium == 5
    assert restored._last_short_sample_ts == t0
    assert restored._last_medium_sample_ts == t0

    # Corrupt payload should not crash or corrupt valid defaults
    safe = ExportCredibilityTracker()
    safe.load_from_dict({"short_factor": "bad", "medium_factor": 99.0, "samples_short": -5})
    assert safe.short_factor == 1.0
    assert safe.medium_factor == FACTOR_CAP
    assert safe.samples_short == 0


def test_lp_solver_breaks_sa_evening_mirage_while_preserving_house_load_reserve():
    """Reproduces the 20:10 SA screenshot ($0.56 live vs $0.75-$1.14 mirage).

    - With weights=1.0 (honest market): LP holds at 20:10 (SELF_CONSUMPTION).
    - With learned Cry Wolf weights (short=0.55, medium=0.45): LP flips to
      DISCHARGE_GRID at 20:10 while STILL reserving enough SoC to avoid importing
      during the $0.91-$1.50 high-import window.
    """
    # 17 slots from 20:10 to 21:30 + 12 quiet overnight slots
    price_buy = [
        0.91, 0.84, 0.84, 0.93, 0.95,  # 20:10..20:30
        1.12, 1.25, 1.18, 1.29, 1.50,  # 20:35..20:55
        0.99, 0.99, 0.99, 0.99, 0.99,  # 21:00..21:20
        0.99, 0.60,                    # 21:25..21:30
    ] + [0.22] * 12
    price_sell = [
        0.56, 0.50, 0.50, 0.58, 0.60,  # 20:10..20:30
        0.75, 0.87, 0.82, 0.93, 1.14,  # 20:35..20:55
        0.74, 0.74, 0.74, 0.74, 0.74,  # 21:00..21:20
        0.74, 0.35,                    # 21:25..21:30
    ] + [0.05] * 12
    n = len(price_buy)
    load_kwh = [1.45 / 12.0] * n
    pv_kwh = [0.0] * n

    config = {
        "capacity_kwh": 27.0,
        "battery_rate_max": 6.3,
        "inverter_limit": 10.0,
        "reserve_soc": 20.0,
        "export_margin": 0.01,
        "round_trip_efficiency": 0.90,
    }

    fsm = LinearBatteryStateMachine()

    # 1. Untrained (weights = 1.0): LP holds at 20:10 waiting for $1.14 mirage
    ctx_naive = FSMContext(
        soc=53.1,
        solar_production=0.0,
        load_power=1.45,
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
            export_credibility_weights=[1.0] * n,
        ),
    )
    res_naive = fsm.calculate_next_state(ctx_naive)
    assert res_naive.state == "SELF_CONSUMPTION"

    # 2. Trained Cry Wolf weights (short=0.55 for 5..30m, medium=0.45 for >30m)
    weights = [1.0] + [0.55] * 6 + [0.45] * (n - 7)
    ctx_guarded = FSMContext(
        soc=53.1,
        solar_production=0.0,
        load_power=1.45,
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
            export_credibility_weights=weights,
        ),
    )
    res_guarded = fsm.calculate_next_state(ctx_guarded)
    assert res_guarded.state == "DISCHARGE_GRID"
    # Verify high-import slots (20:10..21:25) still have zero grid import (house load reserved)
    assert res_guarded.future_plan is not None
    high_import_rows = res_guarded.future_plan[:16]
    assert all(row["grid_import_kwh"] < 1e-4 for row in high_import_rows)


def test_negative_export_tariff_not_discounted_by_credibility_weights():
    """Negative export prices must never be scaled by export_credibility_weights."""
    ctrl = LinearBatteryController()
    battery = FakeBattery(
        capacity=27.0,
        current_charge=0.50,
        charge_limit=6.3,
        discharge_limit=10.0,
    )
    price_buy = [0.20, 0.20, 0.20, 0.20]
    price_sell = [-0.10, -0.10, -0.10, -0.10]
    load_kwh = [0.10] * 4
    pv_kwh = [0.50] * 4  # Surplus solar

    soc_base, cost_base, _ = ctrl.propose_state_of_charge(
        battery, price_buy, price_sell, load_kwh, pv_kwh,
        export_credibility_weights=None,
    )
    soc_weighted, cost_weighted, _ = ctrl.propose_state_of_charge(
        battery, price_buy, price_sell, load_kwh, pv_kwh,
        export_credibility_weights=[1.0, 0.40, 0.40, 0.40],
    )
    assert soc_weighted == pytest.approx(soc_base, abs=1e-6)
    assert cost_weighted == pytest.approx(cost_base, abs=1e-6)
