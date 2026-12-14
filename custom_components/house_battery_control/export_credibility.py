"""Empirical Export Forecast Realization ("Cry Wolf") Tracker (Feature 068).

Tracks how accurately upstream wholesale export (FiT) forecasts actually settle
when each 5-minute dispatch interval arrives. Maintains two independent rolling
EMA credibility factors:

- ``short_factor`` (P5MIN horizon, 5-30 min ahead, captured at 15-30 min lead)
- ``medium_factor`` (P30 horizon, >30 min ahead, captured at 35-90 min lead)

Applied strictly to positive future discretionary battery export (``dg+i`` for
``i >= 1``) in the LP solver so receding-horizon forecast mirages cannot trap
the battery in ``SELF_CONSUMPTION`` while live FiT is profitable.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

PRICING_MODE_FIXED_TOU_VALUE = "fixed_tou"

MIN_TRACKED_EXPORT_PRICE = 0.15  # Ignore low-value daytime noise ($/kWh)
EMA_ALPHA = 0.25                 # Fast response (~30-45 min to catch rolling mirage)
MIN_SAMPLE_RATIO = 0.25          # Per-sample ratio floor
FACTOR_FLOOR = 0.35              # Minimum credibility multiplier
FACTOR_CAP = 1.0                 # Never inflate future forecasts above 100%
IDLE_HALF_LIFE_HOURS = 12.0      # Gentle recovery toward 1.0 during quiet periods

SHORT_MIN_LEAD_MINS = 15.0
SHORT_MAX_LEAD_MINS = 30.0
MEDIUM_MIN_LEAD_MINS = 35.0
MEDIUM_MAX_LEAD_MINS = 90.0


def _to_utc(dt: datetime) -> datetime:
    """Convert a datetime to timezone-aware UTC (naive assumed UTC)."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _floor_to_5min_utc(dt: datetime) -> datetime:
    """Floor a datetime to its 5-minute UTC settlement boundary."""
    utc_dt = _to_utc(dt)
    return utc_dt.replace(minute=(utc_dt.minute // 5) * 5, second=0, microsecond=0)


def _parse_iso_utc(raw: Any) -> datetime | None:
    """Safely parse an ISO-8601 timestamp string into UTC datetime."""
    if not isinstance(raw, str) or not raw:
        return None
    try:
        return _to_utc(datetime.fromisoformat(raw))
    except ValueError:
        return None


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


class ExportCredibilityTracker:
    """Rolling empirical realization tracker for future export forecasts."""

    def __init__(self) -> None:
        self.short_factor: float = 1.0
        self.medium_factor: float = 1.0
        self.samples_short: int = 0
        self.samples_medium: int = 0
        self._last_short_sample_ts: datetime | None = None
        self._last_medium_sample_ts: datetime | None = None
        self._last_settled_slot: datetime | None = None
        self._pending_short: dict[datetime, float] = {}
        self._pending_medium: dict[datetime, float] = {}

    def _effective_factor(
        self,
        base_factor: float,
        last_sample_ts: datetime | None,
        now_utc: datetime,
    ) -> float:
        """Compute current factor including smooth idle recovery toward 1.0."""
        clamped = _clamp(base_factor, FACTOR_FLOOR, FACTOR_CAP)
        if last_sample_ts is None or clamped >= FACTOR_CAP:
            return clamped
        elapsed_hours = max(0.0, (now_utc - last_sample_ts).total_seconds() / 3600.0)
        if elapsed_hours <= 0.0:
            return clamped
        decayed = 1.0 - (1.0 - clamped) * (0.5 ** (elapsed_hours / IDLE_HALF_LIFE_HOURS))
        return _clamp(decayed, FACTOR_FLOOR, FACTOR_CAP)

    def get_effective_factors(self, now: datetime) -> tuple[float, float]:
        """Return ``(short_factor, medium_factor)`` after idle recovery at ``now``."""
        now_utc = _to_utc(now)
        return (
            self._effective_factor(self.short_factor, self._last_short_sample_ts, now_utc),
            self._effective_factor(self.medium_factor, self._last_medium_sample_ts, now_utc),
        )

    def observe_and_update(
        self,
        now: datetime,
        rates_timeline: list[dict[str, Any]],
        current_export_price: float | None,
        pricing_mode: str = "amber",
    ) -> bool:
        """Settle due forecasts against live export price and record new predictions.

        Returns ``True`` if either EMA factor was updated by a new settlement sample.
        """
        if pricing_mode == PRICING_MODE_FIXED_TOU_VALUE:
            return False

        now_utc = _to_utc(now)
        current_slot = _floor_to_5min_utc(now_utc)
        updated = False

        # 1. Settle any stored forecast for the current 5-minute slot (once per slot)
        if self._last_settled_slot is None or current_slot > self._last_settled_slot:
            live_valid = (
                current_export_price is not None
                and math.isfinite(float(current_export_price))
            )
            if live_valid:
                live_exp = max(0.0, float(current_export_price))

                short_fc = self._pending_short.pop(current_slot, None)
                if short_fc is not None and short_fc >= MIN_TRACKED_EXPORT_PRICE:
                    base = self._effective_factor(
                        self.short_factor, self._last_short_sample_ts, now_utc
                    )
                    sample = _clamp(live_exp / short_fc, MIN_SAMPLE_RATIO, FACTOR_CAP)
                    self.short_factor = _clamp(
                        EMA_ALPHA * sample + (1.0 - EMA_ALPHA) * base,
                        FACTOR_FLOOR,
                        FACTOR_CAP,
                    )
                    self._last_short_sample_ts = now_utc
                    self.samples_short += 1
                    updated = True

                med_fc = self._pending_medium.pop(current_slot, None)
                if med_fc is not None and med_fc >= MIN_TRACKED_EXPORT_PRICE:
                    base = self._effective_factor(
                        self.medium_factor, self._last_medium_sample_ts, now_utc
                    )
                    sample = _clamp(live_exp / med_fc, MIN_SAMPLE_RATIO, FACTOR_CAP)
                    self.medium_factor = _clamp(
                        EMA_ALPHA * sample + (1.0 - EMA_ALPHA) * base,
                        FACTOR_FLOOR,
                        FACTOR_CAP,
                    )
                    self._last_medium_sample_ts = now_utc
                    self.samples_medium += 1
                    updated = True

            self._last_settled_slot = current_slot

            # Prune expired slots strictly older than current_slot
            self._pending_short = {
                k: v for k, v in self._pending_short.items() if k >= current_slot
            }
            self._pending_medium = {
                k: v for k, v in self._pending_medium.items() if k >= current_slot
            }

        # 2. Record new write-once predictions for upcoming non-synthetic slots
        for row in rates_timeline or []:
            if not isinstance(row, dict) or row.get("synthetic", False):
                continue
            start_ts = row.get("start")
            if not isinstance(start_ts, datetime):
                continue
            raw_exp = row.get("export_price")
            if raw_exp is None:
                continue
            try:
                exp = float(raw_exp)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(exp) or exp < MIN_TRACKED_EXPORT_PRICE:
                continue

            slot_ts = _floor_to_5min_utc(start_ts)
            lead_mins = (slot_ts - current_slot).total_seconds() / 60.0

            if (
                SHORT_MIN_LEAD_MINS <= lead_mins <= SHORT_MAX_LEAD_MINS
                and slot_ts not in self._pending_short
            ):
                self._pending_short[slot_ts] = exp

            if (
                MEDIUM_MIN_LEAD_MINS <= lead_mins <= MEDIUM_MAX_LEAD_MINS
                and slot_ts not in self._pending_medium
            ):
                self._pending_medium[slot_ts] = exp

        return updated

    def build_weights(
        self,
        rates_timeline: list[dict[str, Any]],
        now: datetime,
        pricing_mode: str = "amber",
    ) -> list[float]:
        """Build per-step export credibility weights aligned with ``rates_timeline``.

        - Index ``0`` (live settlement) is ALWAYS ``1.0``.
        - Fixed TOU, synthetic rows, and non-positive export prices ALWAYS get ``1.0``.
        - Future positive export steps get ``short_factor`` (<=30 min) or ``medium_factor`` (>30 min).
        """
        n = len(rates_timeline) if rates_timeline else 0
        if n == 0:
            return []
        if pricing_mode == PRICING_MODE_FIXED_TOU_VALUE:
            return [1.0] * n

        now_utc = _to_utc(now)
        current_slot = _floor_to_5min_utc(now_utc)
        short_eff, medium_eff = self.get_effective_factors(now_utc)

        weights: list[float] = []
        for i, row in enumerate(rates_timeline):
            if i == 0 or not isinstance(row, dict) or row.get("synthetic", False):
                weights.append(1.0)
                continue

            try:
                exp = float(row.get("export_price", 0.0))
            except (TypeError, ValueError):
                exp = 0.0
            if not math.isfinite(exp) or exp <= 0.0:
                weights.append(1.0)
                continue

            start_ts = row.get("start")
            if isinstance(start_ts, datetime):
                lead_mins = (_floor_to_5min_utc(start_ts) - current_slot).total_seconds() / 60.0
            else:
                lead_mins = 5.0 * i

            if lead_mins <= 0.0:
                weights.append(1.0)
            elif lead_mins <= SHORT_MAX_LEAD_MINS:
                weights.append(short_eff)
            else:
                weights.append(medium_eff)

        return weights

    def to_dict(self) -> dict[str, Any]:
        """Serialize persistent state for Home Assistant ``Store``."""
        return {
            "short_factor": round(self.short_factor, 6),
            "medium_factor": round(self.medium_factor, 6),
            "last_short_sample_ts": (
                self._last_short_sample_ts.isoformat()
                if self._last_short_sample_ts is not None
                else None
            ),
            "last_medium_sample_ts": (
                self._last_medium_sample_ts.isoformat()
                if self._last_medium_sample_ts is not None
                else None
            ),
            "samples_short": int(self.samples_short),
            "samples_medium": int(self.samples_medium),
        }

    def load_from_dict(self, data: Any) -> None:
        """Restore persistent state from ``Store`` payload (gracefully ignoring bad data)."""
        if not isinstance(data, dict):
            return
        try:
            sf = float(data.get("short_factor", 1.0))
            if math.isfinite(sf):
                self.short_factor = _clamp(sf, FACTOR_FLOOR, FACTOR_CAP)
        except (TypeError, ValueError):
            pass
        try:
            mf = float(data.get("medium_factor", 1.0))
            if math.isfinite(mf):
                self.medium_factor = _clamp(mf, FACTOR_FLOOR, FACTOR_CAP)
        except (TypeError, ValueError):
            pass

        self._last_short_sample_ts = _parse_iso_utc(data.get("last_short_sample_ts"))
        self._last_medium_sample_ts = _parse_iso_utc(data.get("last_medium_sample_ts"))

        try:
            self.samples_short = max(0, int(data.get("samples_short", 0)))
        except (TypeError, ValueError):
            pass
        try:
            self.samples_medium = max(0, int(data.get("samples_medium", 0)))
        except (TypeError, ValueError):
            pass

    def diagnostics(self, now: datetime | None = None) -> dict[str, Any]:
        """Return diagnostic snapshot for coordinator telemetry and API."""
        if now is not None:
            short_eff, medium_eff = self.get_effective_factors(now)
        else:
            short_eff, medium_eff = self.short_factor, self.medium_factor
        return {
            "short_factor": round(short_eff, 4),
            "medium_factor": round(medium_eff, 4),
            "samples_short": self.samples_short,
            "samples_medium": self.samples_medium,
            "pending_short": len(self._pending_short),
            "pending_medium": len(self._pending_medium),
        }
