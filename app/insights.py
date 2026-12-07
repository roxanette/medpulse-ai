"""AI decision intelligence: explain *why* a shortage happens, who is affected, what to do."""
from __future__ import annotations

import re

from . import llm
from .models import Dataset
from .snapshot import Snapshot, sorted_alerts

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _d(x: float | None) -> str:
    return "beyond 90 days" if x is None else f"{x:.1f} days"


def explain(ds: Dataset, snap: Snapshot, fcs: dict, fid: str, mid: str) -> dict:
    key = (fid, mid)
    s, a, fc = snap.before[key], snap.after[key], fcs[key]
    med, fac = ds.medicines[mid], ds.facilities[fid]
    lead = med.lead_time
    drivers: list[dict] = []

    if s.cover_days is not None:
        lvl = "high" if s.cover_days < lead else "medium" if s.cover_days < lead + 14 else "low"
        drivers.append({"label": "Low stock cover" if lvl != "low" else "Healthy stock cover",
                        "detail": f"{s.on_hand:,.0f} {med.unit} on hand = {s.cover_days:.1f} days of forecast demand "
                                  f"({s.daily:,.1f}/day).", "impact": lvl})
    if abs(s.trend_pct) >= 8:
        up = s.trend_pct > 0
        drivers.append({"label": "Demand rising" if up else "Demand falling",
                        "detail": f"Next-7-day forecast is {s.trend_pct:+.0f}% vs the trailing 28-day average"
                                  + (" - possible outbreak or seasonal surge." if s.trend_pct >= 25 else "."),
                        "impact": "high" if abs(s.trend_pct) >= 25 else "medium"})
    peak = max(range(7), key=lambda i: fc.dow_idx[i])
    if fc.dow_idx[peak] > 1.08:
        drivers.append({"label": "Weekday peak", "detail": f"{WEEKDAYS[peak]} demand runs {fc.dow_idx[peak]:.2f}x the daily average.",
                        "impact": "low"})
    if s.dts is not None:
        gap = s.dts - lead
        drivers.append({"label": "Supplier lead time" if gap < 0 else "Lead time is covered",
                        "detail": (f"Stock-out in {_d(s.dts)} but a standard order takes {lead} days: "
                                   f"{-gap:.1f} days of unavoidable gap." if gap < 0 else
                                   f"Stock lasts {_d(s.dts)}, a standard order takes {lead} days."),
                        "impact": "high" if gap < 0 else "low"})
    if s.waste_units >= 1:
        drivers.append({"label": "Part of the stock will expire",
                        "detail": f"{s.waste_units:,.0f} {med.unit} (INR {s.waste_value:,.0f}) will pass expiry unused, so usable stock is lower than the count suggests.",
                        "impact": "medium"})
    drivers.append({"label": "Forecast confidence",
                    "detail": (f"{s.accuracy * 100:.0f}% weekly-demand accuracy on a 28-day hold-out; " if s.accuracy is not None else "")
                              + f"P(stock-out before a standard order arrives) = {s.risk * 100:.0f}%; pessimistic (P90) stock-out in {_d(s.dts_pess)}.",
                    "impact": "low"})

    exposed = [{"facility_id": k[0], "dts": o.dts, "severity": o.severity}
               for k, o in snap.before.items() if k[1] == mid and o.severity in ("critical", "high") and k[0] != fid]
    actions: list[dict] = []
    for p in snap.proposals:
        if p.medicine_id == mid and p.to_id == fid:
            actions.append({"type": "transfer", "ref": p.id, "text":
                            f"Approve {p.id}: move {p.qty:,} {med.unit} from {ds.facilities[p.from_id].name} "
                            f"({p.km:.0f} km, ~{p.eta_days:.1f} days). Stock-out moves from {_d(p.receiver_dts_before)} to {_d(p.receiver_dts_after)}."})
        if p.medicine_id == mid and p.from_id == fid:
            actions.append({"type": "transfer", "ref": p.id, "text":
                            f"Release {p.qty:,} {med.unit} to {ds.facilities[p.to_id].name} via {p.id}"
                            + (f" - avoids {p.donor_waste_avoided:,.0f} units of expiry waste." if p.donor_waste_avoided >= 1 else ".")})
    for o in snap.procurement["orders"]:
        if o["medicine_id"] == mid:
            for ln in o["lines"]:
                if ln["facility_id"] == fid:
                    actions.append({"type": "procure", "ref": mid, "text":
                                    f"Raise purchase order for {ln['alloc_qty']:,} {med.unit} by {ln['order_by_date']}"
                                    + (" and request expedited delivery." if ln["expedite"] else ".")})
    if s.waste_units >= 1 and not any(x["type"] == "transfer" for x in actions):
        actions.append({"type": "expiry", "ref": mid, "text": "Dispense nearest-expiry batches first and pause reorders until the surplus is used."})
    if not actions:
        actions.append({"type": "monitor", "ref": mid, "text": "No action needed; keep monitoring daily."})

    narrative = _narrative(ds, s, a, med, fac, actions, exposed)
    source = "rules"
    ctx = {"facility": fac.name, "medicine": med.name, "days_to_stockout": s.dts, "lead_time_days": lead,
           "severity": s.severity, "drivers": [d["detail"] for d in drivers], "actions": [x["text"] for x in actions],
           "other_exposed_facilities": [ds.facilities[e["facility_id"]].name for e in exposed]}
    llm_text = llm.generate("Explain in 3-4 sentences why this shortage risk exists, who is affected, and which action to take first.", ctx)
    if llm_text:
        narrative, source = llm_text, "gemini"
    return {"facility_id": fid, "medicine_id": mid, "severity": s.severity, "narrative": narrative,
            "source": source, "drivers": drivers, "actions": actions, "exposed": exposed,
            "after": {"dts": a.dts, "severity": a.severity}}


def _narrative(ds, s, a, med, fac, actions, exposed) -> str:
    if s.severity == "low" and s.waste_units < 1:
        return f"{fac.name} is well stocked on {med.name} ({s.cover_days:.0f} days of cover). No shortage is predicted."
    parts = []
    if s.dts is not None:
        parts.append(f"{fac.name} is projected to run out of {med.name} in {_d(s.dts)} (around {ds.on(int(s.dts)).strftime('%d %b')}); "
                     f"a standard order needs {med.lead_time} days, so waiting would leave a gap.")
    elif s.waste_units >= 1:
        parts.append(f"{fac.name} holds more {med.name} than it can use: {s.waste_units:,.0f} {med.unit} will expire unused.")
    if exposed:
        names = ", ".join(ds.facilities[e["facility_id"]].name for e in exposed[:3])
        parts.append(f"The same medicine is also at risk at {names}.")
    if actions:
        parts.append("Recommended first step: " + actions[0]["text"])
    if a.severity != s.severity:
        parts.append(f"With the plan applied the risk drops from {s.severity} to {a.severity}.")
    return " ".join(parts)


def briefing(ds: Dataset, snap: Snapshot) -> dict:
    k = snap.kpis
    top = sorted_alerts(snap.before)[:3]
    bullets = [
        f"{k['critical']} critical and {k['high']} high shortage risks across {k['series']} facility-medicine pairs; "
        f"{k['at_risk_14d']} are projected to run out within 14 days.",
        f"Redistribution plan ({k['transfers']} transfers) cuts critical risks from {k['critical']} to {k['critical_after']}"
        f" and avoids INR {k['waste_value_before'] - k['waste_value_after']:,.0f} of expiry waste.",
    ]
    if snap.procurement["orders"]:
        o = snap.procurement["orders"][0]
        bullets.append(f"Remaining gaps need {snap.procurement['summary']['orders']} purchase order(s); "
                       f"most urgent: {ds.medicines[o['medicine_id']].name}"
                       + (" (network-wide, expedite)." if o["expedite"] else "."))
    return {"headline": f"{k['critical']} critical risks to act on today" if k["critical"] else "No critical risks today",
            "bullets": bullets,
            "top": [{"facility_id": s.fid, "medicine_id": s.mid, "severity": s.severity, "dts": s.dts} for s in top]}


_GENERIC = {"facility", "hospital", "district", "health", "centre", "medicine", "injection", "primary", "community"}


def _find(text: str, items: dict) -> list[str]:
    """Match items mentioned in free text by full name, distinctive name word, or id (len >= 3)."""
    t = text.lower()
    hits = []
    for k, v in items.items():
        name = v.name.lower()
        words = [w for w in re.split(r"[^a-z0-9]+", name) if len(w) > 3 and w not in _GENERIC]
        ident = v.id.lower()
        if name in t or any(re.search(rf"\b{re.escape(w)}\b", t) for w in words) \
                or (len(ident) >= 3 and re.search(rf"\b{re.escape(ident)}\b", t)):
            hits.append(k)
    return hits


def ask(ds: Dataset, snap: Snapshot, question: str) -> dict:
    q = question.lower()
    meds = _find(q, ds.medicines)
    facs = _find(q, ds.facilities)
    alerts = [s for s in sorted_alerts(snap.before)
              if (not meds or s.mid in meds) and (not facs or s.fid in facs)]
    lines: list[str] = []
    refs: list[dict] = []
    if any(w in q for w in ("expire", "expiry", "waste")):
        rows = [r for r in snap.expiry["rows"] if r["waste_units"] >= 1
                and (not meds or r["medicine_id"] in meds) and (not facs or r["facility_id"] in facs)][:5]
        lines.append(f"{len(rows)} batch(es) are projected to expire unused" + (":" if rows else "."))
        for r in rows:
            lines.append(f"- {ds.facilities[r['facility_id']].name}: {r['waste_units']:,} {ds.medicines[r['medicine_id']].name} "
                         f"(INR {r['waste_value']:,.0f}) expire {r['expiry_date']} -> {r['recommendation']}")
            refs.append({"facility_id": r["facility_id"], "medicine_id": r["medicine_id"]})
    elif any(w in q for w in ("transfer", "redistribut", "move", "surplus", "send")):
        ps = [p for p in snap.proposals if (not meds or p.medicine_id in meds)
              and (not facs or p.from_id in facs or p.to_id in facs)][:6]
        lines.append(f"{len(ps)} transfer proposal(s) awaiting approval" + (":" if ps else "."))
        for p in ps:
            lines.append(f"- {p.id}: {p.qty:,} {ds.medicines[p.medicine_id].name} {ds.facilities[p.from_id].name} -> "
                         f"{ds.facilities[p.to_id].name} ({p.km:.0f} km)")
            refs.append({"facility_id": p.to_id, "medicine_id": p.medicine_id})
    elif any(w in q for w in ("order", "procure", "buy", "purchase", "reorder")):
        os_ = [o for o in snap.procurement["orders"] if not meds or o["medicine_id"] in meds][:6]
        lines.append(f"{len(os_)} purchase order(s) recommended" + (":" if os_ else "."))
        for o in os_:
            lines.append(f"- {ds.medicines[o['medicine_id']].name}: {o['po_qty']:,} units (INR {o['cost']:,.0f}), "
                         f"lead time {o['lead_time']} d" + (", EXPEDITE" if o["expedite"] else ""))
    else:
        top = [s for s in alerts if s.severity in ("critical", "high")][:6]
        lines.append(f"{len(top)} high-priority risk(s)" + (":" if top else " - nothing urgent."))
        for s in top:
            dts = "now" if (s.dts or 0) < 0.5 else f"in {s.dts:.1f} d"
            lines.append(f"- {ds.facilities[s.fid].name}: {ds.medicines[s.mid].name} runs out {dts} ({s.severity})")
            refs.append({"facility_id": s.fid, "medicine_id": s.mid})
    answer = "\n".join(lines)
    ctx = {"question": question, "rule_based_answer": answer,
           "kpis": {k: v for k, v in snap.kpis.items() if isinstance(v, (int, float)) or v is None}}
    text = llm.generate(f"Answer the user's question using the context: {question}", ctx)
    return {"answer": text or answer, "source": "gemini" if text else "rules", "refs": refs}
