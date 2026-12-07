"""FastAPI application: REST API + static dashboard."""
from __future__ import annotations

import logging
import time
from collections import defaultdict, deque
from dataclasses import asdict
from datetime import timedelta
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, insights, llm
from .analysis import SeriesState
from .config import PARAMS
from .data import DATASETS
from .snapshot import sorted_alerts
from .state import AppState, ConflictError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
STATIC = Path(__file__).resolve().parent.parent / "static"
app = FastAPI(title="MedPulse AI", version=__version__,
              description="AI medicine supply intelligence: predict shortages, cut expiry waste, redistribute stock, plan procurement.")
state = AppState()

Fid = Annotated[str, Query(min_length=1, max_length=16)]


# --------------------------------------------------------------------------- middleware
_hits: dict[str, deque] = defaultdict(deque)


@app.middleware("http")
async def guard(request: Request, call_next):
    if request.method == "POST":                      # tiny per-IP rate limit on mutations
        ip = request.client.host if request.client else "?"
        q, now = _hits[ip], time.monotonic()
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= 60:
            return JSONResponse({"detail": "Too many requests"}, status_code=429)
        q.append(now)
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    if not request.url.path.startswith(("/docs", "/redoc", "/openapi")):
        resp.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:"
    return resp


# --------------------------------------------------------------------------- serialisation
def _state(s: SeriesState, after: SeriesState | None = None) -> dict:
    ds = state.ds
    out = {"facility_id": s.fid, "medicine_id": s.mid, "severity": s.severity, "dts": s.dts, "dts_pess": s.dts_pess,
           "stockout_date": None if s.dts is None else ds.on(int(s.dts)).isoformat(), "risk": s.risk,
           "on_hand": s.on_hand, "inbound": s.inbound, "daily": s.daily, "cover_days": s.cover_days,
           "trend_pct": s.trend_pct, "waste_units": s.waste_units, "waste_value": s.waste_value,
           "priority": s.priority, "accuracy": s.accuracy}
    if after:
        out |= {"sev_after": after.severity, "dts_after": after.dts}
    return out


def _check_key(fid: str, mid: str) -> None:
    if (fid, mid) not in state.ds.history:
        raise HTTPException(404, "Unknown facility/medicine pair")


# --------------------------------------------------------------------------- read API
@app.get("/healthz", include_in_schema=False)
def healthz() -> dict:
    return {"ok": True, "version": __version__}


@app.get("/api/meta")
def meta() -> dict:
    ds = state.ds
    return {"version": __version__, "llm": llm.enabled(),
            "dataset": {"id": ds.name, "label": ds.label, "description": ds.description, "today": ds.today.isoformat()},
            "datasets": [{"id": k, "label": v} for k, v in DATASETS.items()],
            "facilities": [{"id": f.id, "name": f.name, "kind": f.kind, "lat": f.lat, "lon": f.lon, "cold_chain": f.cold_chain}
                           for f in ds.facilities.values()],
            "medicines": [{"id": m.id, "name": m.name, "category": m.category, "unit": m.unit, "criticality": m.criticality,
                           "lead_time": m.lead_time, "cold_chain": m.cold_chain, "unit_cost": m.unit_cost, "moq": m.moq}
                          for m in ds.medicines.values()],
            "policy": {"max_transfer_km": PARAMS.max_transfer_km, "min_shelf_days": PARAMS.min_shelf_after_arrival,
                       "receiver_target_extra_days": PARAMS.receiver_extra_days}}


@app.get("/api/overview")
def overview() -> dict:
    with state.lock:
        snap, ds = state.snapshot(), state.ds
        cells: dict[str, dict] = {}
        for (f, m), s in snap.before.items():
            cells.setdefault(f, {})[m] = {"sev": s.severity, "dts": s.dts, "sev_after": snap.after[(f, m)].severity,
                                          "cover": s.cover_days}
        alerts = [_state(s, snap.after[(s.fid, s.mid)]) for s in sorted_alerts(snap.before) if s.severity != "low"][:12]
        return {"version": snap.version, "kpis": snap.kpis, "briefing": insights.briefing(ds, snap),
                "heatmap": {"facilities": list(ds.facilities), "medicines": list(ds.medicines), "cells": cells},
                "alerts": alerts}


@app.get("/api/risks")
def risks(severity: str | None = None, facility: str | None = None, medicine: str | None = None) -> list[dict]:
    snap = state.snapshot()
    return [_state(s, snap.after[(s.fid, s.mid)]) for s in sorted_alerts(snap.before)
            if (not severity or s.severity == severity) and (not facility or s.fid == facility)
            and (not medicine or s.mid == medicine)]


@app.get("/api/series")
def series(facility: Fid, medicine: Fid) -> dict:
    _check_key(facility, medicine)
    with state.lock:
        snap, ds = state.snapshot(), state.ds
        key = (facility, medicine)
        s, a, fc, y = snap.before[key], snap.after[key], state.fcs[key], ds.history[key]
        nh, nf = 56, 35
        band = fc.sigma * 1.28
        return {
            "state": _state(s, a), "version": snap.version,
            "history": {"dates": [(ds.today - timedelta(days=nh - i)).isoformat() for i in range(nh)], "values": y[-nh:]},
            "forecast": {"dates": [ds.on(i).isoformat() for i in range(nf)],
                         "mean": [round(v, 2) for v in fc.mean[:nf]],
                         "lo": [round(max(0, v - band), 2) for v in fc.mean[:nf]],
                         "hi": [round(v + band, 2) for v in fc.mean[:nf]]},
            "stock": {"dates": [ds.on(i).isoformat() for i in range(nf)], "expected": [round(v, 1) for v in s.traj[:nf]],
                      "pessimistic": [round(v, 1) for v in s.traj_pess[:nf]], "after_plan": [round(v, 1) for v in a.traj[:nf]]},
            "lead_time": ds.medicines[medicine].lead_time,
            "lots": [{"id": lt.id, "qty": lt.qty, "expires_in": lt.expiry_day, "expiry_date": ds.on(lt.expiry_day).isoformat(),
                      "arrives_in": lt.arrive_day, "waste": round(s.waste_by_lot.get(lt.id, 0)), "source": lt.source}
                     for lt in sorted(ds.lots[key], key=lambda lot: (lot.arrive_day > 0, lot.expiry_day))],
            "model": {"sigma": fc.sigma, "weekday_index": [round(v, 2) for v in fc.dow_idx], "accuracy": fc.accuracy},
        }


@app.get("/api/explain")
def explain(facility: Fid, medicine: Fid) -> dict:
    _check_key(facility, medicine)
    with state.lock:
        return insights.explain(state.ds, state.snapshot(), state.fcs, facility, medicine)


@app.get("/api/expiry")
def expiry() -> dict:
    return state.snapshot().expiry


@app.get("/api/redistribution")
def redistribution() -> dict:
    with state.lock:
        snap = state.snapshot()
        return {"version": snap.version, "pending": [asdict(p) for p in snap.proposals],
                "executed": state.executed, "log": state.log[:40],
                "summary": {"pending": len(snap.proposals), "value": snap.kpis["transfer_value"],
                            "approved": len(state.executed)}}


@app.get("/api/procurement")
def procurement() -> dict:
    return state.snapshot().procurement


# --------------------------------------------------------------------------- write API
class Decision(BaseModel):
    approver: str = Field(min_length=2, max_length=60)
    role: str = Field(default="Pharmacist-in-charge", max_length=60)
    plan_version: int | None = None


class Ask(BaseModel):
    question: str = Field(min_length=3, max_length=400)


class Surge(BaseModel):
    medicine_id: str
    facility_id: str | None = None
    multiplier: float = Field(default=2.2, ge=1.1, le=5)
    days: int = Field(default=7, ge=3, le=21)


class DatasetChoice(BaseModel):
    name: str


def _decide(fn, pid: str, d: Decision) -> dict:
    try:
        return fn(pid, d.approver.strip(), d.role.strip(), d.plan_version)
    except KeyError:
        raise HTTPException(404, "Proposal not found (it may already be decided)") from None
    except ConflictError as exc:
        raise HTTPException(409, str(exc)) from None


@app.post("/api/proposals/{pid}/approve")
def approve(pid: str, d: Decision) -> dict:
    return _decide(state.approve, pid, d)


@app.post("/api/proposals/{pid}/reject")
def reject(pid: str, d: Decision) -> dict:
    return _decide(state.reject, pid, d)


@app.post("/api/ask")
def ask(body: Ask) -> dict:
    with state.lock:
        return insights.ask(state.ds, state.snapshot(), body.question)


@app.post("/api/scenario/surge")
def scenario_surge(b: Surge) -> dict:
    if b.medicine_id not in state.ds.medicines or (b.facility_id and b.facility_id not in state.ds.facilities):
        raise HTTPException(404, "Unknown medicine or facility")
    return {"series_changed": state.surge(b.medicine_id, b.facility_id, b.multiplier, b.days)}


@app.post("/api/dataset")
def choose_dataset(b: DatasetChoice) -> dict:
    if b.name not in DATASETS:
        raise HTTPException(404, "Unknown dataset")
    state.load(b.name)
    return {"ok": True}


@app.post("/api/reset")
def reset() -> dict:
    state.load(state.ds.name)
    return {"ok": True}


# --------------------------------------------------------------------------- static
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")
