"""Tests for Feature 071: Symmetric Import Realization Tracker & Pre-Peak Option Value UI."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from custom_components.house_battery_control.const import (
    DEFAULT_PRE_PEAK_OPTION_VALUE,
    PRICING_MODE_FIXED_TOU,
)
from custom_components.house_battery_control.export_credibility import (
    IMPORT_FACTOR_CAP,
    IMPORT_FACTOR_FLOOR,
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
    import_prices: list[float],
    export_prices: list[float] | None = None,
    synthetic_from: int | None = None,
) -> list[dict]:
    rows = []
    for i, imp in enumerate(import_prices):
        start = base + timedelta(minutes=5 * i)
        exp = export_prices[i] if export_prices else max(0.0, imp - 0.12)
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


def test_import_mirage_converges_upward_within_45_minutes():
    """Sustained upward settlement ($0.38 live vs $0.313 forecast) inflates import factors."""
    tracker = ExportCredibilityTracker()
    t0 = datetime(2026, 12, 15, 3, 30, 0, tzinfo=timezone.utc)

    for step in range(24):
        now = t0 + timedelta(minutes=5 * step)
        # Live slot 0..2 = $0.38, forecast +15..90m = $0.313
        imports = [0.38, 0.38, 0.38] + [0.313] * 18
        rates = _make_rates(now, imports)
        tracker.observe_and_update(
            now, rates, current_export_price=0.20, current_import_price=0.38
        )

    assert tracker.samples_import_short >= 12
    assert tracker.samples_import_medium >= 10
    assert 1.15 < tracker.import_short_factor <= IMPORT_FACTOR_CAP
    assert 1.15 < tracker.import_medium_factor <= IMPORT_FACTOR_CAP


def test_import_factor_never_discounts_below_one():
    """Lower-than-forecast import actuals must never discount future import below 1.0."""
    tracker = ExportCredibilityTracker()
    t0 = datetime(2026, 12, 15, 3, 30, 0, tzinfo=timezone.utc)

    for step in range(18):
        now = t0 + timedelta(minutes=5 * step)
        imports = [0.40] * 20
        rates = _make_rates(now, imports)
        tracker.observe_and_update(
            now, rates, current_export_price=0.10, current_import_price=0.20
        )

    assert tracker.import_short_factor == pytest.approx(IMPORT_FACTOR_FLOOR)
    assert tracker.import_medium_factor == pytest.approx(IMPORT_FACTOR_FLOOR)


def test_import_idle_half_life_recovery_toward_one():
    """Elevated import factor smoothly decays back toward 1.0 with 12h half-life."""
    tracker = ExportCredibilityTracker()
    t0 = datetime(2026, 12, 15, 5, 0, 0, tzinfo=timezone.utc)
    tracker.import_short_factor = 1.40
    tracker.import_medium_factor = 1.40
    tracker._last_import_short_sample_ts = t0
    tracker._last_import_medium_sample_ts = t0

    sf_12h, mf_12h = tracker.get_effective_import_factors(t0 + timedelta(hours=12))
    assert sf_12h == pytest.approx(1.20, abs=1e-4)
    assert mf_12h == pytest.approx(1.20, abs=1e-4)

    sf_24h, mf_24h = tracker.get_effective_import_factors(t0 + timedelta(hours=24))
    assert sf_24h == pytest.approx(1.10, abs=1e-4)
    assert mf_24h == pytest.approx(1.10, abs=1e-4)


def test_import_weights_bypass_slot0_fixed_tou_synthetic_and_negative():
    """Slot 0, Fixed TOU, synthetic rows, and non-positive import prices always get 1.0."""
    tracker = ExportCredibilityTracker()
    tracker.import_short_factor = 1.25
    tracker.import_medium_factor = 1.35
    t0 = datetime(2026, 12, 15, 4, 40, 0, tzinfo=timezone.utc)

    imports = [0.36, 0.31, -0.05, 0.0, 0.31, 0.31, 0.31, 0.58, 0.65, 0.69, 0.30, 0.30]
    rates = _make_rates(t0, imports, synthetic_from=10)

    assert tracker.build_import_weights(rates, t0, pricing_mode=PRICING_MODE_FIXED_TOU) == [1.0] * 12

    weights = tracker.build_import_weights(rates, t0, pricing_mode="amber")
    assert weights[0] == 1.0                 # live slot 0 untouched
    assert weights[1] == pytest.approx(1.25)  # +5m positive -> import_short_factor
    assert weights[2] == 1.0                 # negative import -> 1.0
    assert weights[3] == 1.0                 # zero import -> 1.0
    assert weights[6] == pytest.approx(1.25)  # +30m -> import_short_factor
    assert weights[7] == pytest.approx(1.35)  # +35m -> import_medium_factor
    assert weights[10] == 1.0                # synthetic -> 1.0
    assert weights[11] == 1.0                # synthetic -> 1.0


def test_import_persistence_round_trip():
    """Import realization factors and timestamps persist cleanly via to_dict / load_from_dict."""
    tracker = ExportCredibilityTracker()
    t0 = datetime(2026, 12, 15, 5, 0, 0, tzinfo=timezone.utc)
    tracker.import_short_factor = 1.22
    tracker.import_medium_factor = 1.15
    tracker.samples_import_short = 9
    tracker.samples_import_medium = 6
    tracker._last_import_short_sample_ts = t0
    tracker._last_import_medium_sample_ts = t0

    restored = ExportCredibilityTracker()
    restored.load_from_dict(tracker.to_dict())
    assert restored.import_short_factor == pytest.approx(1.22)
    assert restored.import_medium_factor == pytest.approx(1.15)
    assert restored.samples_import_short == 9
    assert restored.samples_import_medium == 6
    assert restored._last_import_short_sample_ts == t0
    assert restored._last_import_medium_sample_ts == t0


def test_lp_breaks_afternoon_1510_charge_procrastination():
    """Reproduces 15:10 ($0.362 live vs $0.313 forecast +5..25m): stops procrastinating."""
    # 15:10 (1 step) = $0.362, 15:15..15:55 (9 steps) = $0.313, 16:00..20:30 (54 steps) = $0.65,
    # 21:00..04:00 (84 steps) = $0.292
    price_buy = [0.362] + [0.313] * 9 + [0.65] * 30 + [0.292] * 30
    price_sell = [0.24] + [0.18] * 9 + [0.30] * 30 + [0.12] * 30
    n = len(price_buy)
    load_kwh = [5.5 / 12.0] * 10 + [3.0 / 12.0] * 30 + [1.0 / 12.0] * 30
    pv_kwh = [3.1 / 12.0] * 10 + [0.5 / 12.0] * 30 + [0.0] * 30
    peak_step = 10  # 16:00

    config = {
        "capacity_kwh": 27.0,
        "battery_rate_max": 6.3,
        "inverter_limit": 10.0,
        "reserve_soc": 30.0,
        "export_margin": 0.01,
        "round_trip_efficiency": 0.90,
        "max_grid_charge_price": 0.50,
    }
    fsm = LinearBatteryStateMachine()

    # 1. Naive (import_weights=1.0, old $0.08 option value): procrastinates at 15:10
    ctx_naive = FSMContext(
        soc=55.8,
        solar_production=3.1,
        load_power=5.5,
        grid_voltage=240.0,
        current_price=0.362,
        forecast_solar=[],
        forecast_load=[],
        forecast_price=[],
        config=config,
        current_export_price=0.24,
        solver_inputs=SolverInputs(
            price_buy=price_buy,
            price_sell=price_sell,
            load_kwh=load_kwh,
            pv_kwh=pv_kwh,
            pre_peak_step=peak_step,
            pre_peak_option_value=0.08,
            import_credibility_weights=[1.0] * n,
        ),
    )
    res_naive = fsm.calculate_next_state(ctx_naive)
    assert res_naive.state == "SELF_CONSUMPTION"

    # 2. Feature 071 (import_short_factor=1.18 + $0.12 option value): charges NOW at 15:10
    imp_weights = [1.0] + [1.18] * 6 + [1.15] * (n - 7)
    ctx_fixed = FSMContext(
        soc=55.8,
        solar_production=3.1,
        load_power=5.5,
        grid_voltage=240.0,
        current_price=0.362,
        forecast_solar=[],
        forecast_load=[],
        forecast_price=[],
        config=config,
        current_export_price=0.24,
        solver_inputs=SolverInputs(
            price_buy=price_buy,
            price_sell=price_sell,
            load_kwh=load_kwh,
            pv_kwh=pv_kwh,
            pre_peak_step=peak_step,
            pre_peak_option_value=DEFAULT_PRE_PEAK_OPTION_VALUE,
            import_credibility_weights=imp_weights,
        ),
    )
    res_fixed = fsm.calculate_next_state(ctx_fixed)
    assert res_fixed.state == "CHARGE_GRID"


def test_negative_import_tariff_not_scaled_by_import_weights():
    """Negative import prices must never be scaled by import_credibility_weights."""
    ctrl = LinearBatteryController()
    battery = FakeBattery(
        capacity=27.0, current_charge=0.50, charge_limit=6.3, discharge_limit=10.0
    )
    price_buy = [-0.05, -0.05, -0.05, -0.05]
    price_sell = [-0.06, -0.06, -0.06, -0.06]
    load_kwh = [0.10] * 4
    pv_kwh = [0.0] * 4

    soc_base, cost_base, _ = ctrl.propose_state_of_charge(
        battery, price_buy, price_sell, load_kwh, pv_kwh, import_credibility_weights=None
    )
    soc_w, cost_w, _ = ctrl.propose_state_of_charge(
        battery,
        price_buy,
        price_sell,
        load_kwh,
        pv_kwh,
        import_credibility_weights=[1.0, 1.35, 1.35, 1.35],
    )
    assert soc_w == pytest.approx(soc_base, abs=1e-6)
    assert cost_w == pytest.approx(cost_base, abs=1e-6)
