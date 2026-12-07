"""One consistent, cached analysis of the whole network (before / after the plan)."""
from __future__ import annotations

from dataclasses import dataclass

from .analysis import SEV_RANK, SeriesState, analyze
from .expiry import build_expiry
from .forecast import Forecast
from .models import Dataset, Key, Lot
from .procurement import build_procurement
from .redistribution import Proposal, plan_redistribution


@dataclass
class Snapshot:
    version: int
    before: dict[Key, SeriesState]
    after: dict[Key, SeriesState]
    work_lots: dict[Key, list[Lot]]
    proposals: list[Proposal]
    procurement: dict
    expiry: dict
    kpis: dict


def build_snapshot(ds: Dataset, fcs: dict[Key, Forecast], blocked: set, version: int) -> Snapshot:
    before = {k: analyze(ds, *k, ds.lots[k], fcs[k]) for k in ds.series}
    proposals, work = plan_redistribution(ds, fcs, blocked)
    after = {k: analyze(ds, *k, work[k], fcs[k]) for k in ds.series}
    proc = build_procurement(ds, fcs, after)
    expiry = build_expiry(ds, before, after, proposals)
    return Snapshot(version, before, after, work, proposals, proc, expiry, _kpis(ds, fcs, before, after, proposals, proc, expiry))


def _count(states: dict[Key, SeriesState], sevs: tuple[str, ...]) -> int:
    return sum(1 for s in states.values() if s.severity in sevs)


def _kpis(ds, fcs, before, after, proposals, proc, expiry) -> dict:
    acc = [(s.accuracy, sum(fcs[k].mean[:28])) for k, s in before.items() if s.accuracy is not None]
    w = sum(a * wt for a, wt in acc) / max(sum(wt for _, wt in acc), 1e-9) if acc else None
    return {
        "series": len(before),
        "critical": _count(before, ("critical",)),
        "high": _count(before, ("high",)),
        "at_risk_14d": sum(1 for s in before.values() if s.dts is not None and s.dts < 14),
        "critical_after": _count(after, ("critical",)),
        "high_after": _count(after, ("high",)),
        "waste_value_before": expiry["summary"]["waste_value_before"],
        "waste_value_after": expiry["summary"]["waste_value_after"],
        "transfers": len(proposals),
        "transfer_value": sum(p.value for p in proposals),
        "procurement_cost": proc["summary"]["total_cost"],
        "forecast_accuracy": w,
    }


def sorted_alerts(states: dict[Key, SeriesState]) -> list[SeriesState]:
    return sorted(states.values(), key=lambda s: (SEV_RANK[s.severity], -s.priority))
