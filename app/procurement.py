"""Intelligent procurement: (s, S) policy on expiry-adjusted net inventory, pooled per medicine.

Reorder point  s = mean(L) + z * sd(L)           (L = supplier lead time)
Order-up-to    S = mean(L + R) + z * sd(L + R)    (R = review period, z by criticality)
Net inventory  = on hand + in transit + approved/planned transfers - units that will expire.
Facility needs are pooled into one district purchase order rounded up to the supplier MOQ.
"""
from __future__ import annotations

import math

from .analysis import SeriesState
from .config import PARAMS as P
from .forecast import Forecast
from .models import Dataset, Key

PLAN_WINDOW_DAYS = 7


def facility_line(ds: Dataset, fc: Forecast, s: SeriesState) -> dict | None:
    med = ds.medicines[s.mid]
    lead, rev = med.lead_time, P.review_days
    z = P.z_by_criticality[med.criticality]
    rop = fc.cum_mean(lead) + z * fc.cum_sd(lead)
    target = fc.cum_mean(lead + rev) + z * fc.cum_sd(lead + rev)
    net = s.usable_effective
    if net > rop:
        # when will projected stock cross the reorder point?
        order_day = next((d for d, v in enumerate(s.traj) if v <= rop), None)
        if order_day is None or order_day > PLAN_WINDOW_DAYS:
            return None
        net = max(0.0, net - fc.cum_mean(order_day))
    else:
        order_day = 0
    qty = math.ceil(target - net)
    if qty <= 0:
        return None
    gap = None if s.dts is None else s.dts - lead
    return {
        "facility_id": s.fid, "medicine_id": s.mid, "qty": qty,
        "order_by_day": order_day, "order_by_date": ds.on(order_day).isoformat(),
        "reorder_point": round(rop), "order_up_to": round(target), "net_position": round(net),
        "dts": s.dts, "severity": s.severity,
        "status": "order_now" if order_day == 0 else "plan",
        "expedite": s.dts is not None and s.dts < lead,
        "shortfall_days": None if gap is None or gap >= 0 else round(-gap, 1),
    }


def build_procurement(ds: Dataset, fcs: dict[Key, Forecast], after: dict[Key, SeriesState]) -> dict:
    by_med: dict[str, list[dict]] = {}
    for key, s in after.items():
        line = facility_line(ds, fcs[key], s)
        if line:
            by_med.setdefault(key[1], []).append(line)
    orders = []
    for mid, lines in by_med.items():
        med = ds.medicines[mid]
        need = sum(ln["qty"] for ln in lines)
        po = math.ceil(need / med.moq) * med.moq
        spare = po - need
        lines.sort(key=lambda ln: (ln["dts"] if ln["dts"] is not None else 999))
        for ln in lines:                       # surplus from MOQ rounding goes to most urgent site
            ln["alloc_qty"] = ln["qty"]
        if spare:
            lines[0]["alloc_qty"] += spare
        for ln in lines:
            ln["cost"] = ln["alloc_qty"] * med.unit_cost
        urgent = any(ln["status"] == "order_now" for ln in lines)
        orders.append({
            "medicine_id": mid, "need": need, "po_qty": po, "moq": med.moq,
            "unit_cost": med.unit_cost, "cost": po * med.unit_cost, "lead_time": med.lead_time,
            "eta_date": ds.on(med.lead_time + (0 if urgent else min(ln["order_by_day"] for ln in lines))).isoformat(),
            "priority": min((ln["severity"] for ln in lines), key=lambda s_: ("critical", "high", "medium", "low").index(s_)),
            "expedite": any(ln["expedite"] for ln in lines),
            "urgent": urgent,
            "lines": lines,
        })
    rank = ("critical", "high", "medium", "low")
    orders.sort(key=lambda o: (rank.index(o["priority"]), -o["cost"]))
    return {"orders": orders,
            "summary": {"orders": len(orders), "total_cost": sum(o["cost"] for o in orders),
                        "expedite": sum(1 for o in orders if o["expedite"]),
                        "lines": sum(len(o["lines"]) for o in orders)}}
