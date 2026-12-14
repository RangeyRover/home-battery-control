"""Constants for the House Battery Control integration."""

DOMAIN = "house_battery_control"

# Config Keys
CONF_BATTERY_SOC_ENTITY = "battery_soc_entity"
CONF_BATTERY_POWER_ENTITY = "battery_power_entity"
CONF_BATTERY_POWER_INVERT = "battery_power_invert"
CONF_SOLAR_ENTITY = "solar_entity"
CONF_GRID_ENTITY = "grid_entity"
CONF_GRID_POWER_INVERT = "grid_power_invert"
CONF_IMPORT_PRICE_ENTITY = "import_price_entity"
CONF_EXPORT_PRICE_ENTITY = "export_price_entity"
CONF_USE_AMBER_EXPRESS = "use_amber_express"
CONF_CURRENT_IMPORT_PRICE_ENTITY = "current_import_price_entity"
CONF_CURRENT_EXPORT_PRICE_ENTITY = "current_export_price_entity"
CONF_WEATHER_ENTITY = "weather_entity"
CONF_SOLCAST_TODAY_ENTITY = "solcast_today_entity"
CONF_SOLCAST_TOMORROW_ENTITY = "solcast_tomorrow_entity"
CONF_LOAD_POWER_ENTITY = "load_power_entity"
CONF_LOAD_TODAY_ENTITY = "load_today_entity"
CONF_IMPORT_TODAY_ENTITY = "import_today_entity"
CONF_EXPORT_TODAY_ENTITY = "export_today_entity"

# Pricing Mode & Fixed TOU
CONF_PRICING_MODE = "pricing_mode"
PRICING_MODE_AMBER = "amber"
PRICING_MODE_FIXED_TOU = "fixed_tou"

CONF_FIXED_TOU_IMPORT_START = "fixed_tou_import_{}_start"
CONF_FIXED_TOU_IMPORT_END = "fixed_tou_import_{}_end"
CONF_FIXED_TOU_IMPORT_PRICE = "fixed_tou_import_{}_price"

CONF_FIXED_TOU_EXPORT_START = "fixed_tou_export_{}_start"
CONF_FIXED_TOU_EXPORT_END = "fixed_tou_export_{}_end"
CONF_FIXED_TOU_EXPORT_PRICE = "fixed_tou_export_{}_price"

# Telemetry Cost Tracker Keys
CONF_TRACKER_IMPORT_PRICE = "tracker_import_price"
CONF_TRACKER_EXPORT_PRICE = "tracker_export_price"

# Load Prediction Calibrations
CONF_LOAD_SENSITIVITY_HIGH_TEMP = "load_high_temp_sensitivity"  # kW per deg above threshold
CONF_LOAD_SENSITIVITY_LOW_TEMP = "load_low_temp_sensitivity"  # kW per deg below threshold
CONF_LOAD_HIGH_TEMP_THRESHOLD = "load_high_temp_threshold"  # e.g. 25C
CONF_LOAD_LOW_TEMP_THRESHOLD = "load_low_temp_threshold"  # e.g. 15C
CONF_LOAD_CACHE_TTL = "load_cache_ttl_minutes"  # Cache refresh interval in minutes

# Calibration
CONF_BATTERY_CAPACITY = "battery_capacity"
CONF_BATTERY_CHARGE_RATE_MAX = "battery_rate_max"
CONF_INVERTER_LIMIT_MAX = "inverter_limit"
CONF_RESERVE_SOC = "reserve_soc"

# Control (Teslemetry/PW)
CONF_ALLOW_CHARGE_FROM_GRID_ENTITY = "allow_charge_entity"
CONF_ALLOW_EXPORT_ENTITY = "allow_export_entity"

# Scripts (Spec 3.6)
CONF_SCRIPT_CHARGE = "script_charge"
CONF_SCRIPT_CHARGE_STOP = "script_charge_stop"
CONF_SCRIPT_DISCHARGE = "script_discharge"
CONF_SCRIPT_DISCHARGE_STOP = "script_discharge_stop"

# Executor Settlement Keepalive (Feature 064)
CONF_EXECUTOR_KEEPALIVE_ENABLED = "executor_keepalive_enabled"
DEFAULT_EXECUTOR_KEEPALIVE_ENABLED = True
DEFAULT_SETTLEMENT_SECOND = 15
DEFAULT_STOP_SCRIPT_TIMEOUT = 15.0

# Observation Mode
CONF_OBSERVATION_MODE = "observation_mode"

# Acquisition Cost Override (one-shot)
CONF_ACQ_COST_OVERRIDE = "acq_cost_override"
CONF_ACQ_COST_OVERRIDE_VALUE = "acq_cost_override_value"

# No-Import Periods (demand charge windows)
CONF_NO_IMPORT_PERIODS = "no_import_periods"

# Config Keys for Feature 054 & Feature 063 US4
CONF_ROUND_TRIP_EFFICIENCY = "round_trip_efficiency"
CONF_EXPORT_MARGIN = "export_margin"
CONF_SOLVER_TIME_BUDGET = "solver_time_budget"

# Config Keys for Feature 055 (Low Renewables Guard)
CONF_GUARD_RENEWABLES_THRESHOLD = "guard_renewables_threshold"
CONF_GUARD_OVERNIGHT_DEADLINE = "guard_overnight_deadline"
CONF_GUARD_DAYTIME_DEADLINE = "guard_daytime_deadline"
CONF_GUARD_PEAK_SOLAR = "guard_peak_solar"
CONF_GUARD_TRIGGER_MODE = "guard_trigger_mode"
CONF_GUARD_LOW_SOLAR_THRESHOLD = "guard_low_solar_threshold"

# Config Keys for Feature 066 (Upstream Spike Credibility Pre-Treatment)
CONF_SPIKE_RENEWABLES_THRESHOLD = "spike_renewables_threshold"
CONF_MIRAGE_IMPORT_CAP = "mirage_import_cap"
CONF_MIRAGE_EXPORT_CAP = "mirage_export_cap"

# Panel
CONF_PANEL_ADMIN_ONLY = "panel_admin_only"

# Default Values
DEFAULT_BATTERY_CAPACITY = 27.0
DEFAULT_BATTERY_RATE_MAX = 6.3
DEFAULT_INVERTER_LIMIT = 10.0
DEFAULT_RESERVE_SOC = 0.0
DEFAULT_PANEL_ADMIN_ONLY = True
DEFAULT_CURRENCY = "c/kWh"
DEFAULT_ROUND_TRIP_EFFICIENCY = 0.90
DEFAULT_EXPORT_MARGIN = 0.0
DEFAULT_SOLVER_TIME_BUDGET = 30.0
DEFAULT_SCAN_INTERVAL = 300
# 5 minutes
DEFAULT_LOAD_CACHE_TTL = 360  # 6 hours in minutes
DEFAULT_USE_AMBER_EXPRESS = False
DEFAULT_SOLCAST_TODAY = "sensor.solcast_pv_forecast_today"
DEFAULT_SOLCAST_TOMORROW = "sensor.solcast_pv_forecast_tomorrow"

# Feature 055 & Feature 063 US5 Defaults
DEFAULT_GUARD_RENEWABLES_THRESHOLD = 30.0
DEFAULT_GUARD_OVERNIGHT_DEADLINE = "05:00"
DEFAULT_GUARD_DAYTIME_DEADLINE = "16:00"
DEFAULT_GUARD_PEAK_SOLAR = 40.0
DEFAULT_GUARD_TRIGGER_MODE = "OR"
DEFAULT_GUARD_LOW_SOLAR_THRESHOLD = 50.0

# Feature 066 Defaults & Regime Constants (Upstream Spike Credibility Pre-Treatment)
DEFAULT_SPIKE_RENEWABLES_THRESHOLD = 25.0
DEFAULT_MIRAGE_IMPORT_CAP = 0.60
DEFAULT_MIRAGE_EXPORT_CAP = 0.35
DEFAULT_SPIKE_NEAR_HORIZON_MINS = 30.0
DEFAULT_SCARCITY_HORIZON_SHORT_MINS = 360.0
DEFAULT_SCARCITY_SHORT_WEIGHT = 0.70
DEFAULT_SCARCITY_LONG_WEIGHT = 0.40
DEFAULT_SCARCITY_IMPORT_CAP = 1.50
DEFAULT_SCARCITY_EXPORT_CAP = 1.20
SPIKE_REGIME_NEAR_REALTIME = "NEAR_REALTIME"
SPIKE_REGIME_MIRAGE_CLAMPED = "MIRAGE_CLAMPED"
SPIKE_REGIME_CREDIBLE_SCARCITY = "CREDIBLE_SCARCITY"

# States (match System Requirements §16)
STATE_CHARGE_GRID = "CHARGE_GRID"
STATE_DISCHARGE_GRID = "DISCHARGE_GRID"
STATE_SELF_CONSUMPTION = "SELF_CONSUMPTION"
STATE_ERROR = "ERROR"

# LP Solver Constants
SOLVER_TOLERANCE_KWH = 0.1
CONF_PRE_PEAK_OPTION_VALUE = "pre_peak_option_value"
DEFAULT_PRE_PEAK_OPTION_VALUE = 0.08
CONF_PRE_PEAK_TIME = "pre_peak_time"
DEFAULT_PRE_PEAK_TIME = "16:00"
CONF_RESERVE_SOC_ENTITY = "reserve_soc_entity"
CONF_MAX_GRID_CHARGE_PRICE = "max_grid_charge_price"
DEFAULT_MAX_GRID_CHARGE_PRICE = 0.50
RESERVE_SOC_DEADBAND_PCT = 0.5

# Attributes
ATTR_STATE_REASON = "reason"
ATTR_PLAN_HTML = "plan_html"
