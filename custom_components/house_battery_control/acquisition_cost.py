"""Dynamic rolling energy-weighted average acquisition cost tracker.

Implements Feature 067: tracks the true $/kWh cost basis of energy currently
stored in the battery strictly from observed live telemetry and actual elapsed
wall-clock time (dt), mirroring the LP solver's energy-weighted formula without
creating a solver-plan feedback loop.
"""

from __future__ import annotations

import math

MIN_CHARGE_KW = 0.05  # Ignore < 50 W inverter measurement noise
FULL_SOC_TRICKLE_SOC = 99.5  # Ignore standby/cooling float draw at ~100% SoC
FULL_SOC_TRICKLE_KW = 0.25
MAX_DT_SECONDS = 1800.0  # Cap elapsed dt at 30 min to guard against outages/clock jumps


def update_acquisition_cost(
    current_acq_cost: float,
    soc_pct: float,
    capacity_kwh: float,
    battery_power_kw: float,
    solar_power_kw: float,
    load_power_kw: float,
    import_price: float,
    dt_seconds: float,
    round_trip_efficiency: float = 0.88,
    grid_power_kw: float | None = None,
) -> float:
    """Compute the updated rolling energy-weighted acquisition cost ($/kWh).

    Conventions (matching HBCDataUpdateCoordinator after inversion):
    - ``battery_power_kw``: positive = discharging, negative = charging.
    - ``grid_power_kw`` (optional): positive = importing from grid, negative = exporting.
    - Solar surplus charging is valued at $0.00/kWh; grid-sourced charging is valued
      at ``import_price`` (including negative wholesale tariffs).
    - Discharging or idling does not change the per-kWh cost of remaining energy.
    """
    inputs = (
        current_acq_cost,
        soc_pct,
        capacity_kwh,
        battery_power_kw,
        solar_power_kw,
        load_power_kw,
        import_price,
        dt_seconds,
        round_trip_efficiency,
    )
    if not all(math.isfinite(v) for v in inputs):
        return current_acq_cost
    if grid_power_kw is not None and not math.isfinite(grid_power_kw):
        return current_acq_cost

    if capacity_kwh <= 0.0 or round_trip_efficiency <= 0.0:
        return current_acq_cost
    if dt_seconds <= 0.0 or dt_seconds > MAX_DT_SECONDS:
        return current_acq_cost

    charge_kw = -battery_power_kw
    if charge_kw < MIN_CHARGE_KW:
        return current_acq_cost

    # Ignore Powerwall float/cooling maintenance draw when already full
    if soc_pct >= FULL_SOC_TRICKLE_SOC and charge_kw < FULL_SOC_TRICKLE_KW:
        return current_acq_cost

    dt_hours = dt_seconds / 3600.0
    eta_in = math.sqrt(min(1.0, round_trip_efficiency))
    charge_kwh = charge_kw * dt_hours
    stored_added_kwh = charge_kwh * eta_in

    solar_surplus_kw = max(0.0, solar_power_kw - load_power_kw)
    grid_charge_kw = max(0.0, charge_kw - solar_surplus_kw)
    if grid_power_kw is not None:
        grid_charge_kw = min(grid_charge_kw, max(0.0, grid_power_kw))
    grid_charge_kwh = grid_charge_kw * dt_hours

    clamped_soc = max(0.0, min(100.0, soc_pct))
    current_kwh = capacity_kwh * (clamped_soc / 100.0)
    prev_kwh = max(0.0, current_kwh - stored_added_kwh)
    denom = prev_kwh + stored_added_kwh
    if denom <= 1e-9:
        return current_acq_cost

    return (prev_kwh * current_acq_cost + grid_charge_kwh * import_price) / denom
