"""Medicine expiry intelligence: which batches will really expire, and what to do."""
from __future__ import annotations

from .analysis import SeriesState
from .models import Dataset, Key
from .redistribution import Proposal

WATCH_DAYS = 60


def _action(days_left: int, waste_after: float, moved: float, waste_before: float) -> tuple[str, str]:
    if waste_before < 1:
        return "fefo", "Dispense first (FEFO). Forecast shows it will be consumed before expiry."
    if waste_after < 1:
        return "redistribute", "Approved/planned transfer moves the at-risk units to a facility that will use them."
    if days_left <= 14:
        return "escalate", "Too late to redistribute: offer to nearest facilities, then supplier return or supervised disposal."
    return "return", "Residual surplus: pause reorders, dispense FEFO, and request supplier return/exchange."


def build_expiry(ds: Dataset, before: dict[Key, SeriesState], after: dict[Key, SeriesState],
                 proposals: list[Proposal]) -> dict:
    moved: dict[str, float] = {}
    for p in proposals:
        for ln in p.lots:
            moved[ln["lot_id"]] = moved.get(ln["lot_id"], 0.0) + ln["qty"]
    rows = []
    for key, s in before.items():
        med = ds.medicines[key[1]]
        for lot in ds.lots[key]:
            if lot.arrive_day > 0:
                continue
            w0 = s.waste_by_lot.get(lot.id, 0.0)
            if w0 < 1 and lot.expiry_day > WATCH_DAYS:
                continue
            w1 = after[key].waste_by_lot.get(lot.id, 0.0)
            kind, text = _action(lot.expiry_day, w1, moved.get(lot.id, 0.0), w0)
            rows.append({
                "facility_id": key[0], "medicine_id": key[1], "lot_id": lot.id, "qty": lot.qty,
                "expiry_date": ds.on(lot.expiry_day).isoformat(), "days_left": lot.expiry_day,
                "waste_units": round(w0), "waste_value": w0 * med.unit_cost,
                "waste_after_units": round(w1), "waste_after_value": w1 * med.unit_cost,
                "avoidable_value": (w0 - w1) * med.unit_cost,
                "action": kind, "recommendation": text,
            })
    rows.sort(key=lambda r: (-r["waste_value"], r["days_left"]))
    tw = sum(r["waste_value"] for r in rows)
    ta = sum(r["waste_after_value"] for r in rows)
    return {"rows": rows,
            "summary": {"batches": len(rows), "at_risk_batches": sum(1 for r in rows if r["waste_units"] >= 1),
                        "waste_value_before": tw, "waste_value_after": ta, "avoided_value": tw - ta,
                        "units_at_risk": sum(r["waste_units"] for r in rows)}}
