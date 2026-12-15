"""DataUpdateCoordinator for House Battery Control."""

from __future__ import annotations

import logging
from collections import deque
from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .acquisition_cost import update_acquisition_cost
from .const import (
    CONF_BATTERY_CAPACITY,
    CONF_BATTERY_CHARGE_RATE_MAX,
    CONF_BATTERY_POWER_ENTITY,
    CONF_BATTERY_POWER_INVERT,
    CONF_BATTERY_SOC_ENTITY,
    CONF_CURRENT_EXPORT_PRICE_ENTITY,
    CONF_CURRENT_IMPORT_PRICE_ENTITY,
    CONF_EXPORT_MARGIN,
    CONF_EXPORT_PRICE_ENTITY,
    CONF_EXPORT_TODAY_ENTITY,
    CONF_GRID_ENTITY,
    CONF_GRID_POWER_INVERT,
    CONF_GUARD_DAYTIME_DEADLINE,
    CONF_GUARD_LOW_SOLAR_THRESHOLD,
    CONF_GUARD_OVERNIGHT_DEADLINE,
    CONF_GUARD_PEAK_SOLAR,
    CONF_GUARD_RENEWABLES_THRESHOLD,
    CONF_GUARD_TRIGGER_MODE,
    CONF_IMPORT_PRICE_ENTITY,
    CONF_IMPORT_TODAY_ENTITY,
    CONF_INVERTER_LIMIT_MAX,
    CONF_LOAD_CACHE_TTL,
    CONF_LOAD_HIGH_TEMP_THRESHOLD,
    CONF_LOAD_LOW_TEMP_THRESHOLD,
    CONF_LOAD_POWER_ENTITY,
    CONF_LOAD_SENSITIVITY_HIGH_TEMP,
    CONF_LOAD_SENSITIVITY_LOW_TEMP,
    CONF_LOAD_TODAY_ENTITY,
    CONF_MAX_GRID_CHARGE_PRICE,
    CONF_NO_IMPORT_PERIODS,
    CONF_OBSERVATION_MODE,
    CONF_PRE_PEAK_OPTION_VALUE,
    CONF_PRE_PEAK_TIME,
    CONF_PRICING_MODE,
    CONF_RESERVE_SOC,
    CONF_RESERVE_SOC_ENTITY,
    CONF_ROUND_TRIP_EFFICIENCY,
    CONF_SOLAR_ENTITY,
    CONF_SOLCAST_TODAY_ENTITY,
    CONF_SOLCAST_TOMORROW_ENTITY,
    CONF_SOLVER_TIME_BUDGET,
    CONF_SPIKE_RENEWABLES_THRESHOLD,
    CONF_USE_AMBER_EXPRESS,
    CONF_WEATHER_ENTITY,
    DEFAULT_EXPORT_MARGIN,
    DEFAULT_GUARD_DAYTIME_DEADLINE,
    DEFAULT_GUARD_LOW_SOLAR_THRESHOLD,
    DEFAULT_GUARD_OVERNIGHT_DEADLINE,
    DEFAULT_GUARD_PEAK_SOLAR,
    DEFAULT_GUARD_RENEWABLES_THRESHOLD,
    DEFAULT_GUARD_TRIGGER_MODE,
    DEFAULT_LOAD_CACHE_TTL,
    DEFAULT_MAX_GRID_CHARGE_PRICE,
    DEFAULT_PRE_PEAK_OPTION_VALUE,
    DEFAULT_PRE_PEAK_TIME,
    DEFAULT_ROUND_TRIP_EFFICIENCY,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SETTLEMENT_SECOND,
    DEFAULT_SOLCAST_TODAY,
    DEFAULT_SOLCAST_TOMORROW,
    DEFAULT_SOLVER_TIME_BUDGET,
    DEFAULT_SPIKE_RENEWABLES_THRESHOLD,
    DOMAIN,
    PRICING_MODE_AMBER,
)
from .execute import PowerwallExecutor
from .export_credibility import ExportCredibilityTracker
from .fsm.base import FSMContext, SolverInputs
from .fsm.lin_fsm import (
    LinearBatteryStateMachine,
    _is_in_no_import_period,
    _parse_no_import_periods,
)
from .load import LoadPredictor
from .rates import RatesManager
from .rates_predictor import SyntheticRatesPredictor
from .renewables_guard import RenewablesGuard
from .solar.solcast import SolcastSolar
from .spike_credibility import pretreat_rates_timeline
from .telemetry_tracker import TelemetryCostTracker
from .weather import WeatherManager

_LOGGER = logging.getLogger(__name__)


class HBCDataUpdateCoordinator(DataUpdateCoordinator):
    """Class to manage fetching House Battery Control data."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        config: dict[str, Any],
        telemetry_tracker: TelemetryCostTracker,
    ) -> None:
        """Initialize."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=DEFAULT_SCAN_INTERVAL),
        )
        self.entry_id = entry_id
        self.config = config
        self.telemetry_tracker = telemetry_tracker
        self._update_count = 0
        self.dp_target_soc = None

        self.acquisition_cost: float = 0.10
        self.store = Store(hass, 1, "house_battery_control.cost_data")
        self._costs_loaded = False
        self._last_saved_acquisition: float = 0.10
        self._last_update_time = None
        self._last_acq_update_time = None
        self._last_grid_power = 0.0
        self._last_buy_price = 0.0
        self._last_sell_price = 0.0

        # Feature 027: Debug replay snapshot
        self._solver_snapshot: dict | None = None
        self._state_transitions: deque = deque(maxlen=10)
        self._previous_state: str | None = None
        self._solve_durations_24h: deque[float] = deque(maxlen=288)

        # Initialize Managers
        use_amber_express = config.get(CONF_USE_AMBER_EXPRESS, False)

        # Feature 058: When using Amber Express, prefer the CURRENT detailed entities (which contain advanced_price_predicted)
        import_entity = config.get(CONF_CURRENT_IMPORT_PRICE_ENTITY) or config.get(CONF_IMPORT_PRICE_ENTITY, "") if use_amber_express else config.get(CONF_IMPORT_PRICE_ENTITY, "")
        export_entity = config.get(CONF_CURRENT_EXPORT_PRICE_ENTITY) or config.get(CONF_EXPORT_PRICE_ENTITY, "") if use_amber_express else config.get(CONF_EXPORT_PRICE_ENTITY, "")

        pricing_mode = config.get(CONF_PRICING_MODE, PRICING_MODE_AMBER)

        self.rates = RatesManager(
            hass,
            import_entity,
            export_entity,
            use_amber_express=use_amber_express,
            pricing_mode=pricing_mode,
            config=config,
        )
        self.weather = WeatherManager(hass, config.get(CONF_WEATHER_ENTITY, ""))
        self.load_predictor = LoadPredictor(hass)
        self.load_predictor.CACHE_TTL_MINUTES = int(
            config.get(CONF_LOAD_CACHE_TTL, DEFAULT_LOAD_CACHE_TTL)
        )

        # Solar Provider (reads from Solcast HA integration entities)
        self.solar = SolcastSolar(
            hass,
            forecast_today_entity=config.get(CONF_SOLCAST_TODAY_ENTITY, DEFAULT_SOLCAST_TODAY),
            forecast_tomorrow_entity=config.get(
                CONF_SOLCAST_TOMORROW_ENTITY, DEFAULT_SOLCAST_TOMORROW
            ),
        )

        self.synthetic_predictor = SyntheticRatesPredictor(
            hass,
            config.get(CONF_SOLCAST_TOMORROW_ENTITY, DEFAULT_SOLCAST_TOMORROW),
            config.get(CONF_IMPORT_PRICE_ENTITY, ""),
            config.get(CONF_EXPORT_PRICE_ENTITY, ""),
            config.get(CONF_LOAD_POWER_ENTITY, "")
        )

        # FSM + Executor
        self.fsm = LinearBatteryStateMachine()
        self.executor = PowerwallExecutor(hass, config)

        # Feature 055: Low Renewables Guard (persisted across cycles for hysteresis)
        self.renewables_guard = RenewablesGuard()
        # Feature 068: Empirical Export Forecast Realization ("Cry Wolf") Tracker
        self.export_credibility = ExportCredibilityTracker()

        # Set up state tracking for immediate FSM recalculation
        telemetry_entities = [
            self.config.get(CONF_BATTERY_SOC_ENTITY),
            self.config.get(CONF_BATTERY_POWER_ENTITY),
            self.config.get(CONF_SOLAR_ENTITY),
            self.config.get(CONF_GRID_ENTITY),
            self.config.get(CONF_LOAD_TODAY_ENTITY),
            self.config.get(CONF_CURRENT_IMPORT_PRICE_ENTITY),
            self.config.get(CONF_CURRENT_EXPORT_PRICE_ENTITY),
            self.config.get(CONF_IMPORT_PRICE_ENTITY),
            self.config.get(CONF_EXPORT_PRICE_ENTITY),
            self.config.get(CONF_RESERVE_SOC_ENTITY),
        ]

        self._unsub_listeners: list[Any] = []
        self._tracked_entities = list(dict.fromkeys(entity for entity in telemetry_entities if entity))

        if self._tracked_entities:
            try:
                self._unsub_listeners.append(
                    async_track_state_change_event(
                        hass, self._tracked_entities, self._async_on_state_change
                    )
                )
            except AttributeError:
                _LOGGER.debug("Skipping state listener registration on incomplete HomeAssistant mock")

    @property
    def cumulative_cost(self) -> float:
        """Get the isolated cumulative cost from the telemetry tracker."""
        return self.telemetry_tracker.cumulative_cost

    async def async_load_stored_costs(self) -> None:
        """Load persistent cost data from the .storage directory."""
        try:
            data = await self.store.async_load()
            if data:
                # The Store legacy payload might still have 'cumulative_cost', but we only care about acquisition now
                self.acquisition_cost = data.get("acquisition_cost", 0.10)
                self.export_credibility.load_from_dict(data.get("export_credibility"))
            else:
                self.acquisition_cost = 0.10
            self._last_saved_acquisition = self.acquisition_cost
        finally:
            self._costs_loaded = True

        # One-shot acquisition cost override from config options
        from .const import CONF_ACQ_COST_OVERRIDE, CONF_ACQ_COST_OVERRIDE_VALUE
        if self.config.get(CONF_ACQ_COST_OVERRIDE, False):
            override_val = self.config.get(CONF_ACQ_COST_OVERRIDE_VALUE, 0.135)
            _LOGGER.info(
                "Applying one-shot acquisition cost override: %s -> %s",
                self.acquisition_cost, override_val,
            )
            self.acquisition_cost = override_val
            # Persist immediately
            self.store.async_delay_save(
                lambda: {
                    "acquisition_cost": self.acquisition_cost,
                    "export_credibility": self.export_credibility.to_dict(),
                },
                60,
            )
            # Clear the flag so it doesn't fire again
            new_data = dict(self.config_entry.data)
            new_data[CONF_ACQ_COST_OVERRIDE] = False
            self.hass.config_entries.async_update_entry(
                self.config_entry, data=new_data
            )

        _LOGGER.debug("Loaded HBC costs: Cumulative=$%s, Acquisition=%s c/kWh", self.cumulative_cost, self.acquisition_cost)

    async def _async_on_state_change(self, event) -> None:
        """Trigger an immediate plan update when a vital telemetry entity changes state."""
        await self.async_request_refresh()

    @callback
    def async_start_settlement_clock(self) -> None:
        """Subscribe to 5-minute NEM settlement boundaries (:00:15, :05:15, ..., :55:15)."""
        unsub = async_track_time_change(
            self.hass,
            self._async_on_settlement_tick,
            minute=range(0, 60, 5),
            second=DEFAULT_SETTLEMENT_SECOND,
        )
        self._unsub_listeners.append(unsub)

    async def _async_on_settlement_tick(self, _now: Any) -> None:
        """Trigger evaluation and active dispatch keepalive on each 5-minute settlement window."""
        await self.async_request_refresh()

    @callback
    def async_unload(self) -> None:
        """Unsubscribe all state-change and settlement-clock listeners."""
        while self._unsub_listeners:
            unsub = self._unsub_listeners.pop()
            if callable(unsub):
                unsub()

    def _get_sensor_value(self, entity_id: str) -> float:
        """Get float value from a sensor entity."""
        state = self.hass.states.get(entity_id)
        if state is None or state.state in ("unavailable", "unknown"):
            _LOGGER.debug(f"Sensor {entity_id} is unavailable")
            return 0.0
        try:
            val = float(state.state)
            unit = state.attributes.get("unit_of_measurement")
            if unit in ("W", "Wh"):
                val = val / 1000.0
            return val
        except (ValueError, TypeError):
            _LOGGER.error(f"Could not convert {entity_id} state '{state.state}' to float")
            return 0.0

    def _is_sensor_available(self, entity_id: str) -> bool:
        """Return True if entity_id is configured and has a valid numeric state."""
        if not entity_id:
            return False
        state = self.hass.states.get(entity_id)
        if state is None or state.state in ("unavailable", "unknown", ""):
            return False
        try:
            float(state.state)
            return True
        except (ValueError, TypeError):
            return False

    def _update_dynamic_acquisition_cost(
        self,
        now: Any,
        soc: float,
        battery_p: float,
        solar_p: float,
        load_p: float,
        grid_p: float,
        current_price: float,
    ) -> None:
        """Update rolling energy-weighted acquisition cost from real charging telemetry (Feature 067)."""
        prev_time = getattr(self, "_last_acq_update_time", None)
        self._last_acq_update_time = now
        if prev_time is None:
            return

        soc_entity = self.config.get(CONF_BATTERY_SOC_ENTITY, "")
        batt_entity = self.config.get(CONF_BATTERY_POWER_ENTITY, "")
        if not self._is_sensor_available(soc_entity) or not self._is_sensor_available(batt_entity):
            return

        grid_entity = self.config.get(CONF_GRID_ENTITY, "")
        grid_kw: float | None = grid_p if self._is_sensor_available(grid_entity) else None

        dt_seconds = (now - prev_time).total_seconds()
        capacity = float(self.config.get(CONF_BATTERY_CAPACITY, 27.0))
        rte = float(self.config.get(CONF_ROUND_TRIP_EFFICIENCY, DEFAULT_ROUND_TRIP_EFFICIENCY))

        self.acquisition_cost = update_acquisition_cost(
            current_acq_cost=self.acquisition_cost,
            soc_pct=soc,
            capacity_kwh=capacity,
            battery_power_kw=battery_p,
            solar_power_kw=solar_p,
            load_power_kw=load_p,
            import_price=current_price,
            dt_seconds=dt_seconds,
            round_trip_efficiency=rte,
            grid_power_kw=grid_kw,
        )

    def _build_sensor_diagnostics(self) -> list[dict[str, Any]]:
        """Build sensor availability report for API diagnostics (spec 2.4)."""
        from .diagnostics import build_sensor_diagnostics
        return build_sensor_diagnostics(self)

    def _build_diagnostic_plan_table(
        self,
        rates: list[Any],
        solar_forecast: list[Any],
        load_forecast: list[Any],
        weather: list[Any],
        current_soc: float,
        future_plan: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Iterate over the rates timeline to unpack the FSM LP solver's execution path.

        Outputs an interpolation table with explicitly rounded strings that matches the precise
        state logic Home Assistant will execute, mapped by UTC timestamp rather than array index.
        """
        from .diagnostics import build_diagnostic_plan_table
        return build_diagnostic_plan_table(
            self, rates, solar_forecast, load_forecast, weather, current_soc, future_plan
        )

    def _build_plan_matrix(self, resolution: str = "30min") -> dict[str, Any]:
        """Build the plan matrix output using columnar arrays for payload reduction."""
        table = self.data.get("plan", []) if self.data else []
        if not table:
            return {"columns": [], "rows": []}

        if resolution == "30min":
            import re
            def parse_num(s):
                if isinstance(s, (int, float)):
                    return float(s)
                m = re.search(r"[-+]?\d*\.\d+|\d+", str(s).replace("$", ""))
                return float(m.group()) if m else 0.0

            def avg_key(chunk, k):
                return sum(parse_num(r.get(k, 0)) for r in chunk) / len(chunk)

            def sum_key(chunk, k):
                return sum(parse_num(r.get(k, 0)) for r in chunk)

            def format_cost(val):
                sign = "-$" if val < 0 else "$"
                return f"{sign}{abs(val):.4f}"

            chunks = []
            current_chunk = []
            for i, row in enumerate(table):
                current_chunk.append(row)
                time_str = row.get("Time", "")
                is_boundary = time_str.endswith(":25") or time_str.endswith(":55")
                is_last = i == len(table) - 1

                if is_boundary or is_last:
                    if not current_chunk:
                        continue

                    first = current_chunk[0]
                    last = current_chunk[-1]

                    state = "SELF_CONSUMPTION"
                    limit = "0%"
                    for r in current_chunk:
                        if r.get("FSM State") == "CHARGE_GRID":
                            state = "CHARGE_GRID"
                            limit = r.get("Inverter Limit", "100%")
                            break
                        elif r.get("FSM State") == "DISCHARGE_GRID":
                            state = "DISCHARGE_GRID"
                            limit = r.get("Inverter Limit", "100%")
                            break

                    temp_val = "—" if first.get("Air Temp Forecast") == "—" else f"{avg_key(current_chunk, 'Air Temp Forecast'):.1f}°C"
                    temp_delta_val = "—" if first.get("Temp Delta") == "—" else f"{avg_key(current_chunk, 'Temp Delta'):.1f}°C"

                    agg_row = {
                        "Time": first.get("Time", "—"),
                        "Local Time": first.get("Local Time", "—"),
                        "Import Rate": f"{avg_key(current_chunk, 'Import Rate'):.2f}",
                        "Export Rate": f"{avg_key(current_chunk, 'Export Rate'):.2f}",
                        "FSM State": state,
                        "Inverter Limit": limit,
                        "Net Grid": f"{avg_key(current_chunk, 'Net Grid'):.2f}",
                        "PV Forecast": f"{avg_key(current_chunk, 'PV Forecast'):.2f}",
                        "Load Forecast": f"{avg_key(current_chunk, 'Load Forecast'):.2f}",
                        "Air Temp Forecast": temp_val,
                        "Temp Delta": temp_delta_val,
                        "Load Adj.": f"{avg_key(current_chunk, 'Load Adj.'):.2f}",
                        "SoC Forecast": last.get("SoC Forecast", "—"),
                        "Interval Cost": format_cost(sum_key(current_chunk, "Interval Cost")),
                        "Cumul. Cost": last.get("Cumul. Cost", "—"),
                        "Acq. Cost": format_cost(avg_key(current_chunk, "Acq. Cost")),
                        "Synthetic": first.get("Synthetic", False),
                    }
                    chunks.append(agg_row)
                    current_chunk = []
            table = chunks

        columns = list(table[0].keys())
        rows = []
        for row in table:
            rows.append([row.get(col, "—") for col in columns])

        return {"columns": columns, "rows": rows}

    def _get_effective_reserve_soc(self) -> float:
        """Resolve live reserve SoC from configured entity, falling back to static config."""
        fallback = float(self.config.get(CONF_RESERVE_SOC, 0.0))
        entity_id = self.config.get(CONF_RESERVE_SOC_ENTITY)
        if entity_id:
            state = self.hass.states.get(entity_id)
            if state is not None and state.state not in ("unknown", "unavailable", ""):
                try:
                    val = float(state.state)
                    if 0.0 <= val <= 100.0:
                        return val
                except (TypeError, ValueError):
                    pass
        return fallback

    def _build_telemetry_payload(self) -> dict[str, Any]:
        """Build the lightweight telemetry payload for continuous background polling."""
        if not self.data:
            return {}

        return {
            "soc": self.data.get("soc", 0.0),
            "solar_power": self.data.get("solar_power", 0.0),
            "grid_power": self.data.get("grid_power", 0.0),
            "battery_power": self.data.get("battery_power", 0.0),
            "load_power": self.data.get("load_power", 0.0),
            "state": self.data.get("state", "UNKNOWN"),
            "reason": self.data.get("reason", ""),
            "limit_kw": self.data.get("limit_kw", 0.0),
            "target_soc": self.data.get("target_soc"),
            "acquisition_cost": self.data.get("acquisition_cost", 0.0),
            "cumulative_cost": self.data.get("cumulative_cost", 0.0),
            "current_price": self.data.get("current_price", 0.0),
            "last_update": self.data.get("last_update"),
            "solver_stats": self.data.get("solver_stats"),
            "solve_seconds_max_24h": self.data.get("solve_seconds_max_24h"),
            "observation_mode": self.data.get("observation_mode", False),
            "no_import_periods": self.data.get("no_import_periods", ""),
            "renewables_guard_active": self.data.get("renewables_guard_active", False),
            "renewables_avg": self.data.get("renewables_avg"),
            "guard_triggers": self.data.get("guard_triggers", []),
            "export_credibility": self.data.get("export_credibility"),
        }

    def _resolve_deadlines_to_steps(
        self, deadlines: list[str], rates_timeline: list[dict[str, Any]]
    ) -> list[int]:
        """Resolve HH:MM deadlines into solver step indices."""
        return self.renewables_guard.resolve_deadline_steps(
            rates=rates_timeline,
            deadlines=deadlines,
            base_time=rates_timeline[0]["start"],
        )

    def _build_solver_inputs(
        self,
        rates_list: list[Any],
        forecast_load: list[Any],
        forecast_solar: list[Any],
        current_price: float,
        current_export_price: float,
        guard_deadline_steps: list[int] | None = None,
        export_credibility_weights: list[float] | None = None,
        import_credibility_weights: list[float] | None = None,
        pre_peak_step: int | None = None,
        pre_peak_option_value: float = 0.0,
    ) -> SolverInputs:
        n = len(rates_list) if rates_list else 288

        # --- Price arrays ---
        price_buy: list[float] = []
        price_sell: list[float] = []
        for i in range(n):
            if i < len(rates_list):
                entry = rates_list[i]
                price_buy.append(float(entry.get("import_price", 0.0)))
                price_sell.append(float(entry.get("export_price", 0.0)))
            elif price_buy:
                price_buy.append(price_buy[-1])
                price_sell.append(price_sell[-1])
            else:
                price_buy.append(0.0)
                price_sell.append(0.0)

        # Override row-0 with live price (FR-002)
        if current_price is not None:
            price_buy[0] = float(current_price)
        elif rates_list:
            price_buy[0] = float(rates_list[0].get("import_price", 0.0))

        if current_export_price is not None:
            price_sell[0] = float(current_export_price)
        elif rates_list:
            price_sell[0] = float(rates_list[0].get("export_price", 0.0))

        # --- Load / PV arrays (kW → kWh per 5-min step) ---
        step_hours = 5.0 / 60.0

        load_kwh: list[float] = []
        for i in range(n):
            if i < len(forecast_load):
                entry = forecast_load[i]
                kw = float(entry.get("kw", 0.0)) if isinstance(entry, dict) else 0.0
                load_kwh.append(kw * step_hours)
            elif load_kwh:
                if i < len(rates_list) and "synthetic_load_kw" in rates_list[i]:
                    load_kwh.append(float(rates_list[i]["synthetic_load_kw"]) * step_hours)
                else:
                    load_kwh.append(load_kwh[-1])
            else:
                load_kwh.append(0.0)

        pv_kwh: list[float] = []
        for i in range(n):
            if i < len(forecast_solar):
                entry = forecast_solar[i]
                kw = float(entry.get("kw", 0.0)) if isinstance(entry, dict) else 0.0
                pv_kwh.append(kw * step_hours)
            elif pv_kwh:
                pv_kwh.append(pv_kwh[-1])
            else:
                pv_kwh.append(0.0)

        # --- No-import period resolution (FR-004) ---
        no_import_steps: set[int] | None = None
        no_import_cfg = self.config.get(CONF_NO_IMPORT_PERIODS, "")
        if no_import_cfg:
            periods = _parse_no_import_periods(no_import_cfg)
            if periods:
                blocked: set[int] = set()
                for t in range(n):
                    if t < len(rates_list):
                        rate_start = rates_list[t].get("start")
                        if rate_start is not None:
                            from homeassistant.util import dt as dt_util
                            local_time = dt_util.as_local(rate_start).time()
                            if _is_in_no_import_period(local_time, periods):
                                blocked.add(t)
                    else:
                        # Beyond rates data — extrapolate time
                        if rates_list:
                            from datetime import timedelta
                            last_start = rates_list[-1].get("start")
                            if last_start is not None:
                                from homeassistant.util import dt as dt_util
                                extrapolated = last_start + timedelta(minutes=5 * (t - len(rates_list) + 1))
                                local_time = dt_util.as_local(extrapolated).time()
                                if _is_in_no_import_period(local_time, periods):
                                    blocked.add(t)
                no_import_steps = blocked if blocked else None

        return SolverInputs(
            price_buy=price_buy,
            price_sell=price_sell,
            load_kwh=load_kwh,
            pv_kwh=pv_kwh,
            no_import_steps=no_import_steps,
            guard_deadline_steps=guard_deadline_steps,
            export_credibility_weights=export_credibility_weights,
            import_credibility_weights=import_credibility_weights,
            pre_peak_step=pre_peak_step,
            pre_peak_option_value=pre_peak_option_value,
        )

    async def _async_update_data(self) -> dict[str, Any]:
        """Update data via library."""
        try:
            # Update Managed Inputs gracefully to prevent peripheral crashes from halting the core FSM tick
            try:
                self.rates.update()
            except Exception as e:
                _LOGGER.warning("Rates plugin not ready on boot: %s", e)

            try:
                await self.weather.async_update()
            except Exception as e:
                _LOGGER.warning("Weather plugin not ready on boot: %s", e)

            # Feature 066: Pre-treat raw forecast timeline for spike credibility
            rates_timeline = pretreat_rates_timeline(
                self.rates.get_rates(),
                now=dt_util.utcnow(),
                config=self.config,
            )

            # Feature 055: Evaluate Low Renewables Guard
            guard_deadline_steps: list[int] | None = None
            try:
                # Uses pre-treated rates_timeline computed above
                # Read Solcast tomorrow value for solar condition
                solcast_tomorrow = self._get_sensor_value(
                    self.config.get(CONF_SOLCAST_TOMORROW_ENTITY, DEFAULT_SOLCAST_TOMORROW)
                )
                # Feature 056: Read Solcast today value for today solar condition
                solcast_today = self._get_sensor_value(
                    self.config.get(CONF_SOLCAST_TODAY_ENTITY, DEFAULT_SOLCAST_TODAY)
                )
                guard_active = self.renewables_guard.evaluate(
                    rates=rates_timeline,
                    solcast_tomorrow=solcast_tomorrow,
                    trigger_mode=self.config.get(CONF_GUARD_TRIGGER_MODE, DEFAULT_GUARD_TRIGGER_MODE),
                    renewables_threshold=float(self.config.get(CONF_GUARD_RENEWABLES_THRESHOLD, DEFAULT_GUARD_RENEWABLES_THRESHOLD)),
                    solcast_threshold=float(self.config.get(CONF_GUARD_LOW_SOLAR_THRESHOLD, DEFAULT_GUARD_LOW_SOLAR_THRESHOLD)),
                    peak_solar=float(self.config.get(CONF_GUARD_PEAK_SOLAR, DEFAULT_GUARD_PEAK_SOLAR)),
                    solcast_today=solcast_today,
                    spike_renewables_threshold=float(
                        self.config.get(
                            CONF_SPIKE_RENEWABLES_THRESHOLD,
                            DEFAULT_SPIKE_RENEWABLES_THRESHOLD,
                        )
                    ),
                )
                if guard_active and rates_timeline:
                    spike_only = bool(
                        getattr(self.renewables_guard, "spike_triggered", False)
                        and not getattr(self.renewables_guard, "low_energy_triggered", True)
                    )
                    if spike_only:
                        deadlines = [
                            self.config.get(CONF_GUARD_DAYTIME_DEADLINE, DEFAULT_GUARD_DAYTIME_DEADLINE),
                        ]
                    else:
                        deadlines = [
                            self.config.get(CONF_GUARD_OVERNIGHT_DEADLINE, DEFAULT_GUARD_OVERNIGHT_DEADLINE),
                            self.config.get(CONF_GUARD_DAYTIME_DEADLINE, DEFAULT_GUARD_DAYTIME_DEADLINE),
                        ]
                    guard_deadline_steps = self._resolve_deadlines_to_steps(
                        deadlines, rates_timeline
                    )
                    if not guard_deadline_steps:
                        guard_deadline_steps = None
            except Exception as e:
                _LOGGER.warning("Renewables guard evaluation failed: %s", e)

            # Fetch Current Telemetry with Inversion Logic
            soc = self._get_sensor_value(self.config.get(CONF_BATTERY_SOC_ENTITY, ""))

            raw_battery_p = self._get_sensor_value(self.config.get(CONF_BATTERY_POWER_ENTITY, ""))
            battery_p = raw_battery_p * (
                -1.0 if self.config.get(CONF_BATTERY_POWER_INVERT) else 1.0
            )

            solar_p = self._get_sensor_value(self.config.get(CONF_SOLAR_ENTITY, ""))

            raw_grid_p = self._get_sensor_value(self.config.get(CONF_GRID_ENTITY, ""))
            grid_p = raw_grid_p * (-1.0 if self.config.get(CONF_GRID_POWER_INVERT) else 1.0)

            # Cumulative Today
            load_today = self._get_sensor_value(self.config.get(CONF_LOAD_TODAY_ENTITY, ""))
            import_today = self._get_sensor_value(self.config.get(CONF_IMPORT_TODAY_ENTITY, ""))
            export_today = self._get_sensor_value(self.config.get(CONF_EXPORT_TODAY_ENTITY, ""))

            # Fetch Load Power gracefully
            # Preferred: Dedicated sensor if configured by user
            load_entity = self.config.get(CONF_LOAD_POWER_ENTITY, "")
            if load_entity:
                load_p = self._get_sensor_value(load_entity)
            else:
                # Fallback Derivation: Load = Solar + Grid + Battery
                # (Assumes standard HA polarity: Grid + Import, Battery + Discharge)
                load_p = solar_p + grid_p + battery_p

            if load_p < 0:
                load_p = 0.0

            # Fetch Solar Forecast gracefully
            solar_forecast = []
            try:
                solar_forecast = await self.solar.async_get_forecast()
            except Exception as e:
                _LOGGER.warning("Solcast plugin not ready on boot: %s", e)

            # Fetch synthetic outlook
            synthetic_analog_days = []
            synthetic_pricing_curve = []
            synthetic_export_curve = []
            synthetic_load_curve = []
            try:
                (
                    synthetic_analog_days,
                    synthetic_pricing_curve,
                    synthetic_export_curve,
                    synthetic_load_curve
                ) = await self.synthetic_predictor.async_get_synthetic_outlook()
            except Exception as e:
                _LOGGER.error("Failed to generate synthetic outlook: %s", e)

            # Predict Load
            start_time = rates_timeline[0]["start"] if rates_timeline else None
            if not start_time:
                start_time = dt_util.now()

            load_forecast = await self.load_predictor.async_predict(
                start_time=start_time,
                temp_forecast=self.weather.get_forecast(),
                high_sensitivity=self.config.get(CONF_LOAD_SENSITIVITY_HIGH_TEMP, 0.2),
                low_sensitivity=self.config.get(CONF_LOAD_SENSITIVITY_LOW_TEMP, 0.3),
                high_threshold=self.config.get(CONF_LOAD_HIGH_TEMP_THRESHOLD, 25.0),
                low_threshold=self.config.get(CONF_LOAD_LOW_TEMP_THRESHOLD, 15.0),
                load_entity_id=self.config.get(
                    CONF_LOAD_TODAY_ENTITY, ""
                ),  # Ideally an instant load sensor, using what's available
                weather_entity_id=self.config.get(CONF_WEATHER_ENTITY, ""),
            )

            # Align Solar Forecast to Rates Timeline
            from .context_builder import align_forecasts
            # Reuse pre-treated rates_timeline (Feature 066)
            extended_rates_timeline = list(rates_timeline)

            if synthetic_pricing_curve and extended_rates_timeline:
                from datetime import timedelta
                last_rate = extended_rates_timeline[-1]["start"]
                target_end = (dt_util.now() + timedelta(days=1)).replace(hour=23, minute=55, second=0, microsecond=0)

                current = last_rate + timedelta(minutes=5)
                while current <= target_end:
                    local_current = dt_util.as_local(current)
                    tod_idx = (local_current.hour * 60 + local_current.minute) // 5
                    extended_rates_timeline.append({
                        "start": current,
                        "end": current + timedelta(minutes=5),
                        "import_price": synthetic_pricing_curve[tod_idx],
                        "export_price": synthetic_export_curve[tod_idx],
                        "synthetic": True,
                        "synthetic_load_kw": synthetic_load_curve[tod_idx] if synthetic_load_curve else 0.0
                    })
                    current += timedelta(minutes=5)

            aligned_solar, load_forecast = align_forecasts(extended_rates_timeline, solar_forecast, load_forecast)

                # Build FSM context and run decision logic
            from .const import PRICING_MODE_AMBER, PRICING_MODE_FIXED_TOU
            pricing_mode = self.config.get(CONF_PRICING_MODE, PRICING_MODE_AMBER)

            if pricing_mode == PRICING_MODE_FIXED_TOU:
                current_price = self.rates.get_import_price_at(dt_util.now())
                current_export_price = self.rates.get_export_price_at(dt_util.now())
            else:
                current_import_entity = self.config.get(CONF_CURRENT_IMPORT_PRICE_ENTITY)
                if current_import_entity:
                    current_price = self._get_sensor_value(current_import_entity)
                else:
                    current_price = self.rates.get_import_price_at(dt_util.now())

                current_export_entity = self.config.get(CONF_CURRENT_EXPORT_PRICE_ENTITY)
                if current_export_entity:
                    current_export_price = self._get_sensor_value(current_export_entity)
                else:
                    current_export_price = self.rates.get_export_price_at(dt_util.now())

            # Feature 067: Update rolling acquisition cost from observed charging telemetry
            # strictly BEFORE building FSMContext so the solver sees the live cost basis.
            self._update_dynamic_acquisition_cost(
                now=dt_util.utcnow(),
                soc=soc,
                battery_p=battery_p,
                solar_p=solar_p,
                load_p=load_p,
                grid_p=grid_p,
                current_price=current_price,
            )

            # Feature 068: Observe live export realization & build credibility weights
            if not hasattr(self, "export_credibility"):
                self.export_credibility = ExportCredibilityTracker()
            now_utc = dt_util.utcnow()
            credibility_updated = self.export_credibility.observe_and_update(
                now=now_utc,
                rates_timeline=rates_timeline,
                current_export_price=current_export_price,
                pricing_mode=pricing_mode,
                current_import_price=current_price,
            )
            export_credibility_weights = self.export_credibility.build_weights(
                rates_timeline=extended_rates_timeline,
                now=now_utc,
                pricing_mode=pricing_mode,
            )
            import_credibility_weights = self.export_credibility.build_import_weights(
                rates_timeline=extended_rates_timeline,
                now=now_utc,
                pricing_mode=pricing_mode,
            )

            # Feature 069: Resolve upcoming pre-peak stored-energy option value step
            pre_peak_step: int | None = None
            pre_peak_option_value = 0.0
            if pricing_mode != PRICING_MODE_FIXED_TOU and rates_timeline:
                raw_opt_val = float(
                    self.config.get(CONF_PRE_PEAK_OPTION_VALUE, DEFAULT_PRE_PEAK_OPTION_VALUE)
                )
                if raw_opt_val > 0.0:
                    pre_peak_time = self.config.get(
                        CONF_PRE_PEAK_TIME, DEFAULT_PRE_PEAK_TIME
                    )
                    try:
                        candidate_steps = self.renewables_guard.resolve_deadline_steps(
                            rates=rates_timeline,
                            deadlines=[pre_peak_time],
                            base_time=rates_timeline[0]["start"],
                        )
                        n_horizon = len(extended_rates_timeline) if extended_rates_timeline else 288
                        for step_idx in candidate_steps:
                            if 0 < step_idx < n_horizon:
                                pre_peak_step = step_idx
                                pre_peak_option_value = raw_opt_val
                                break
                    except Exception as e:
                        _LOGGER.debug("Pre-peak step resolution skipped: %s", e)

            effective_reserve_soc = self._get_effective_reserve_soc()

            fsm_context = FSMContext(
                soc=soc,
                solar_production=solar_p,
                load_power=load_p,
                grid_voltage=240.0,
                current_price=current_price,
                forecast_solar=aligned_solar,
                forecast_load=load_forecast,
                forecast_price=extended_rates_timeline,
                config={
                    "capacity_kwh": self.config.get(CONF_BATTERY_CAPACITY, 27.0),
                    "battery_rate_max": self.config.get(CONF_BATTERY_CHARGE_RATE_MAX, 6.3),
                    "inverter_limit": self.config.get(CONF_INVERTER_LIMIT_MAX, 10.0),
                    "reserve_soc": effective_reserve_soc,
                    "max_grid_charge_price": float(self.config.get(CONF_MAX_GRID_CHARGE_PRICE, DEFAULT_MAX_GRID_CHARGE_PRICE)),
                    "no_import_periods": self.config.get(CONF_NO_IMPORT_PERIODS, ""),
                    "export_margin": float(self.config.get(CONF_EXPORT_MARGIN, DEFAULT_EXPORT_MARGIN)),
                    "round_trip_efficiency": float(self.config.get(CONF_ROUND_TRIP_EFFICIENCY, DEFAULT_ROUND_TRIP_EFFICIENCY)),
                    "solver_time_budget": float(self.config.get(CONF_SOLVER_TIME_BUDGET, DEFAULT_SOLVER_TIME_BUDGET)),
                    "guard_target_soc": float(getattr(self.renewables_guard, "target_soc", 100.0)),
                },
                acquisition_cost=self.acquisition_cost,
                cumulative_cost=self.cumulative_cost,
                current_export_price=current_export_price,
                solver_inputs=self._build_solver_inputs(
                    rates_list=extended_rates_timeline,
                    forecast_load=load_forecast,
                    forecast_solar=aligned_solar,
                    current_price=current_price,
                    current_export_price=current_export_price,
                    guard_deadline_steps=guard_deadline_steps,
            export_credibility_weights=export_credibility_weights,
            import_credibility_weights=import_credibility_weights,
            pre_peak_step=pre_peak_step,
            pre_peak_option_value=pre_peak_option_value,
                ),
            )
            # Run decision logic in background thread
            fsm_result = await self.hass.async_add_executor_job(
                self.fsm.calculate_next_state, fsm_context
            )

            if not hasattr(self, "_solve_durations_24h"):
                self._solve_durations_24h = deque(maxlen=288)
            solver_stats = getattr(fsm_result, "solver_stats", None)
            solve_seconds_max_24h = None
            if isinstance(solver_stats, dict):
                solve_sec = float(solver_stats.get("solve_seconds", 0.0))
                budget_sec = float(solver_stats.get("budget_seconds", DEFAULT_SOLVER_TIME_BUDGET))
                outcome = solver_stats.get("outcome", "optimal")
                self._solve_durations_24h.append(solve_sec)
                solve_seconds_max_24h = round(max(self._solve_durations_24h), 4)
                if solve_sec >= 0.8 * budget_sec or outcome != "optimal":
                    _LOGGER.warning(
                        "HBC LP solver diagnostic: outcome=%s solve_seconds=%.3fs budget=%.1fs passes=%s detail=%s",
                        outcome,
                        solve_sec,
                        budget_sec,
                        solver_stats.get("passes"),
                        solver_stats.get("detail", ""),
                    )
            elif self._solve_durations_24h:
                solve_seconds_max_24h = round(max(self._solve_durations_24h), 4)

            # --- Feature 027: Capture solver snapshot for debug replay ---
            si = fsm_context.solver_inputs
            snapshot = {
                "timestamp": dt_util.utcnow().isoformat(),
                "solver_inputs": {
                    "price_buy": list(si.price_buy) if si else [],
                    "price_sell": list(si.price_sell) if si else [],
                    "load_kwh": list(si.load_kwh) if si else [],
                    "pv_kwh": list(si.pv_kwh) if si else [],
                    "no_import_steps": sorted(si.no_import_steps) if si and si.no_import_steps else [],
                },
                "battery": {
                    "soc": round(soc, 2),
                    "capacity": self.config.get(CONF_BATTERY_CAPACITY, 27.0),
                    "charge_rate_max": self.config.get(CONF_BATTERY_CHARGE_RATE_MAX, 6.3),
                    "inverter_limit": self.config.get(CONF_INVERTER_LIMIT_MAX, 10.0),
                    "round_trip_efficiency": fsm_context.config.get("round_trip_efficiency", 0.90),
                    "reserve_soc": effective_reserve_soc,
                    "max_grid_charge_price": float(self.config.get(CONF_MAX_GRID_CHARGE_PRICE, DEFAULT_MAX_GRID_CHARGE_PRICE)),
                },
                "acquisition_cost": round(self.acquisition_cost, 6),
                "export_credibility": self.export_credibility.diagnostics(now=now_utc),
                # Feature 070: Effective Live Reserve SoC
                "reserve_soc": round(effective_reserve_soc, 1),
                "result": {
                    "state": fsm_result.state,
                    "limit_kw": fsm_result.limit_kw,
                    "target_soc": getattr(fsm_result, "target_soc", None),
                    "solver_stats": solver_stats,
                },
            }
            self._solver_snapshot = snapshot

            # Auto-capture on state transition (FR-003)
            if self._previous_state is not None and fsm_result.state != self._previous_state:
                self._state_transitions.appendleft(snapshot)
            self._previous_state = fsm_result.state

            # Apply state to Powerwall
            await self.executor.apply_state(fsm_result.state, fsm_result.limit_kw)

            # Store native DP target SOC state
            self.dp_target_soc = getattr(fsm_result, "target_soc", None)

            future_plan = fsm_result.future_plan or []

            # --- Update historical cost trackers based on real elapsed time ---
            now = dt_util.utcnow()

            # Capture current states for the next interval calculation
            self._last_update_time = now
            self._last_grid_power = grid_p

            rates_list = rates_timeline
            if rates_list:
                price = rates_list[0].get("import_price", rates_list[0].get("price", 0.0))
                export_price = rates_list[0].get("export_price", price * 0.8)
                self._last_buy_price = price
                self._last_sell_price = export_price
            else:
                self._last_buy_price = 0.0
                self._last_sell_price = 0.0

            # NOTE: acquisition_cost is NOT synced from solver plan.
            # The solver's running_cost starts from terminal_valuation
            # (which floors via max()), creating a feedback loop (BUG-025A).
            # acquisition_cost is a coordinator-level tracked value.

            # Save to persistent storage if values drifted significantly since last save
            acq_drift = abs(self.acquisition_cost - self._last_saved_acquisition)

            if self._costs_loaded and (acq_drift >= 0.0001 or credibility_updated):
                self._last_saved_acquisition = self.acquisition_cost

                self.store.async_delay_save(
                    lambda: {
                        "acquisition_cost": self.acquisition_cost,
                        "export_credibility": self.export_credibility.to_dict(),
                    },
                    delay=1.0
                )

            # Return data for sensors and dashboard
            self._update_count += 1
            return {
                "soc": round(soc, 1),
                "solar_power": round(solar_p, 2),
                "grid_power": round(grid_p, 2),
                "battery_power": round(battery_p, 2),
                "load_power": round(load_p, 2),
                "load_today": round(load_today, 2),
                "import_today": round(import_today, 2),
                "export_today": round(export_today, 2),
                "current_price": current_price,
                "rates": rates_timeline,
                "weather": self.weather.get_forecast(),
                "solar_forecast": solar_forecast,
                "load_forecast": load_forecast,
                # Constants
                "capacity": self.config.get(CONF_BATTERY_CAPACITY, 27.0),
                "charge_rate_max": self.config.get(CONF_BATTERY_CHARGE_RATE_MAX, 6.3),
                "inverter_limit": self.config.get(CONF_INVERTER_LIMIT_MAX, 10.0),
                # Config flags for dashboard visibility
                "no_import_periods": self.config.get(CONF_NO_IMPORT_PERIODS, ""),
                "observation_mode": self.config.get(CONF_OBSERVATION_MODE, False),
                # FSM results
                "state": fsm_result.state,
                "reason": fsm_result.reason,
                "limit_kw": fsm_result.limit_kw,
                "target_soc": self.dp_target_soc,
                "plan_html": self.executor.get_command_summary(),
                "plan": await self.hass.async_add_executor_job(
                    self._build_diagnostic_plan_table,
                    extended_rates_timeline,
                    solar_forecast,
                    load_forecast,
                    self.weather.get_forecast(),
                    soc,
                    future_plan,
                ),
                "cumulative_cost": round(self.cumulative_cost, 2),
                "acquisition_cost": round(self.acquisition_cost, 4),
                "sensors": self._build_sensor_diagnostics(),
                "last_update": dt_util.utcnow().isoformat(),
                "update_count": self._update_count,
                "load_history": getattr(self.load_predictor, "last_history", []),
                # Feature 022: cache observability
                "load_cache_date": str(self.load_predictor.cache_date) if self.load_predictor.cache_date else None,
                "load_cache_refreshed_at": self.load_predictor.cache_refreshed_at.isoformat() if self.load_predictor.cache_refreshed_at else None,
                "load_history_start": self.load_predictor.history_start.isoformat() if self.load_predictor.history_start else None,
                "load_history_end": self.load_predictor.history_end.isoformat() if self.load_predictor.history_end else None,
                "load_cache_ttl_minutes": self.load_predictor.CACHE_TTL_MINUTES,
                # Feature 027: Debug replay
                "solver_snapshot": self._solver_snapshot,
                "state_transitions": list(self._state_transitions),
                # Feature 037: Synthetic Outlook
                "synthetic_analog_days": [{"date": d.date.isoformat(), "pv_yield": round(d.pv_yield, 2)} if hasattr(d, 'date') else str(d) for d in synthetic_analog_days],
                "synthetic_pricing_curve": synthetic_pricing_curve,
                "synthetic_export_curve": synthetic_export_curve,
                "synthetic_load_curve": synthetic_load_curve,
                # Feature 055: Low Renewables Guard
                "renewables_guard_active": self.renewables_guard.is_active,
                "renewables_avg": self.renewables_guard.renewables_avg,
                "guard_triggers": list(self.renewables_guard.trigger_reasons),
                # Feature 063 US4: Solver Telemetry
                "solver_stats": solver_stats,
                "solve_seconds_max_24h": solve_seconds_max_24h,
                # Feature 068: Export Forecast Realization Credibility
                "export_credibility": self.export_credibility.diagnostics(now=now_utc),
                # Feature 070: Effective Live Reserve SoC
                "reserve_soc": round(effective_reserve_soc, 1),
            }
        except Exception as err:
            raise UpdateFailed(f"Error in HBC update cycle: {err}")
