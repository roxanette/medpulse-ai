"""Central, typed configuration. Every tunable lives here so behaviour is auditable."""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Params:
    # --- forecasting (damped Holt + weekday seasonality) ---
    history_days: int = 120
    horizon: int = 90
    alpha: float = 0.12
    beta: float = 0.02
    phi: float = 0.90
    dow_weeks: int = 8
    shift_z: float = 3.0   # change-point trigger (z-score of last-7-day mean)
    holdout_days: int = 28
    pessimistic_z: float = 1.28  # ~P90 cumulative demand
    # --- policy ---
    review_days: int = 7
    z_by_criticality: tuple[float, ...] = (0.0, 1.28, 1.65, 2.05)  # index = criticality 1..3
    receiver_extra_days: int = 14   # target cover = lead time + this
    donor_keep_extra_days: int = 10  # donor keeps lead time + this
    donor_floor_extra_days: int = 3
    min_shelf_after_arrival: int = 14
    # --- logistics ---
    max_transfer_km: float = 150.0
    road_factor: float = 1.35
    avg_speed_kmh: float = 40.0
    work_hours_per_day: float = 8.0
    dispatch_delay_days: float = 0.5
    # --- LLM (optional) ---
    gemini_timeout_s: float = 8.0


PARAMS = Params()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
