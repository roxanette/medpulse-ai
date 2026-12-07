"""Per-series (facility x medicine) risk analysis: stock-out, expiry and cover."""
from __future__ import annotations

import math
from dataclasses import dataclass

from .forecast import Forecast
from .inventory import simulate
from .models import Dataset, Lot

CRIT_W = {1: 1.0, 2: 1.5, 3: 2.0}
SEV_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def _phi(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def classify(dts: float | None, risk: float, lead: int) -> str:
    """critical: stock-out arrives before a standard order placed today could."""
    if dts is not None and dts < lead:
        return "critical"
    if (dts is not None and dts < lead + 7) or risk >= 0.5:
        return "high"
    if (dts is not None and dts < 30) or risk >= 0.2:
        return "medium"
    return "low"


@dataclass(slots=True)
class SeriesState:
    fid: str
    mid: str
    on_hand: float
    inbound: float
    daily: float
    cover_days: float | None
    dts: float | None            # expected days to stock-out (None = beyond horizon)
    dts_pess: float | None       # P90-demand days to stock-out
    risk: float                  # P(stock-out before a standard order could arrive)
    severity: str
    priority: float
    waste_units: float
    waste_value: float
    waste_by_lot: dict[str, float]
    traj: list[float]
    traj_pess: list[float]
    trend_pct: float
    accuracy: float | None

    @property
    def usable_effective(self) -> float:
        """Units that will really be consumed: on hand + inbound - projected expiry."""
        return max(0.0, self.on_hand + self.inbound - self.waste_units)


def analyze(ds: Dataset, fid: str, mid: str, lots: list[Lot], fc: Forecast) -> SeriesState:
    med = ds.medicines[mid]
    lead = med.lead_time
    lt = [(lot.qty, lot.expiry_day, lot.arrive_day) for lot in lots]
    sim = simulate(lt, fc.mean)
    simp = simulate(lt, fc.pessimistic())
    on_hand = sum(lot.qty for lot in lots if lot.arrive_day == 0 and lot.expiry_day > 0)
    inbound = sum(lot.qty for lot in lots if lot.arrive_day > 0)
    daily = fc.cum_mean(14) / 14
    cover = on_hand / daily if daily > 0.05 else None
    stock_by_lead = sum(lot.qty for lot in lots if lot.expiry_day > 0 and lot.arrive_day <= lead)
    mu, sd = fc.cum_mean(lead), fc.cum_sd(lead)
    risk = 1 - _phi((stock_by_lead - mu) / sd) if sd > 1e-9 else float(stock_by_lead < mu)
    sev = classify(sim.stockout_day, risk, lead)
    horizon = len(fc.mean)
    dts = sim.stockout_day
    priority = CRIT_W[med.criticality] * (1 - min(dts if dts is not None else horizon, 60) / 60) + risk
    waste_by_lot = {lots[i].id: q for i, q in sim.waste.items() if q > 0.5}
    waste_units = sum(waste_by_lot.values())
    return SeriesState(fid, mid, on_hand, inbound, daily, cover, dts, simp.stockout_day, risk, sev,
                       priority, waste_units, waste_units * med.unit_cost, waste_by_lot,
                       sim.stock_end, simp.stock_end, fc.trend_pct, fc.accuracy)
