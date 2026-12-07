# ruff: noqa: S311  (simulation data only; not security-sensitive)
"""Seeded, simulated supply-chain data. Deterministic: same seed -> same story.

Two datasets:
  * "example"  - the exact A/B/C x X/Y/Z table from the problem statement.
  * "network"  - an 8-facility district network x 12 essential medicines with planted
                 stories (outbreak surge, near-expiry surplus, network-wide shortage).
"""
from __future__ import annotations

import math
import os
import random
from datetime import date

from .config import PARAMS as P
from .models import Dataset, Facility, Lot, Medicine

DOW = (1.15, 1.10, 1.05, 1.00, 0.98, 0.85, 0.87)  # Mon..Sun OPD pattern, mean 1.0

DATASETS = {
    "example": "Problem-statement example (3 facilities)",
    "network": "District network (8 facilities, 12 medicines)",
}


def _today() -> date:
    env = os.getenv("MEDPULSE_TODAY")
    return date.fromisoformat(env) if env else date.today()


def _history(rng: random.Random, rate: float, n: int, start_dow: int, trend: float,
             surge: tuple[float, int] | None = None) -> list[float]:
    out = []
    for i in range(n):
        mu = rate * DOW[(start_dow + i) % 7] * (1 + trend * i / n)
        if surge and i >= n - surge[1]:
            mu *= 1 + (surge[0] - 1) * min(1.0, (i - (n - surge[1]) + 1) / 3)
        out.append(float(max(0, round(rng.gauss(mu, math.sqrt(mu) * 0.6 + 0.05 * mu)))))
    return out


def apply_surge(ds: Dataset, medicine_id: str, facility_id: str | None, mult: float, days: int) -> list:
    """Inject an outbreak-style demand surge into the last `days` of history. Returns changed keys."""
    changed = []
    for key in ds.series:
        if key[1] != medicine_id or (facility_id and key[0] != facility_id):
            continue
        y = ds.history[key]
        n = len(y)
        for i in range(n - days, n):
            ramp = min(1.0, (i - (n - days) + 1) / 3)
            y[i] = float(round(y[i] * (1 + (mult - 1) * ramp)))
        changed.append(key)
    return changed


# --------------------------------------------------------------------------- example
def build_example(today: date) -> Dataset:
    rng = random.Random(11)
    fac = {
        "A": Facility("A", "Facility A", "District Hospital", 17.680, 74.018, 1.0, True),
        "B": Facility("B", "Facility B", "Community Health Centre", 17.289, 74.182, 1.0, True),
        "C": Facility("C", "Facility C", "Community Health Centre", 17.951, 73.890, 1.0, True),
    }
    med = {
        "X": Medicine("X", "Medicine X", "Essential", "units", 3, 120.0, 5, 365, 50, False, 1.0),
        "Y": Medicine("Y", "Medicine Y", "Essential", "units", 2, 45.0, 7, 365, 100, False, 1.0),
        "Z": Medicine("Z", "Medicine Z", "Essential", "units", 2, 80.0, 6, 365, 50, False, 1.0),
    }
    ds = Dataset("example", DATASETS["example"],
                 "Exactly the inventory table from the challenge brief, with simulated consumption.",
                 today, fac, med, history_days=P.history_days)
    # (facility, medicine): (daily rate, trend, [(qty, expiry_days)])
    spec = {
        ("A", "X"): (1.30, 0.10, [(5, 200)]),
        ("B", "X"): (1.20, 0.00, [(55, 28), (45, 150)]),   # 55 units expire in 28d; B uses ~34
        ("C", "X"): (1.00, 0.00, [(20, 180)]),
        ("A", "Y"): (1.10, 0.00, [(80, 240)]),
        ("B", "Y"): (1.20, 0.00, [(10, 200)]),
        ("C", "Y"): (1.50, 0.00, [(15, 190)]),
        ("A", "Z"): (1.00, 0.00, [(20, 210)]),
        ("B", "Z"): (1.10, 0.00, [(15, 160)]),
        ("C", "Z"): (1.20, 0.00, [(70, 40), (50, 200)]),    # 70 units, 40d shelf: ~22 will expire
    }
    for (f, m), (rate, trend, lots) in spec.items():
        key = (f, m)
        ds.history[key] = _history(rng, rate, P.history_days, ds.start_dow, trend)
        ds.lots[key] = [Lot(f"{m}-{f}-{k + 1}", q, e) for k, (q, e) in enumerate(lots)]
    return ds


# --------------------------------------------------------------------------- network
_FACILITIES = [
    Facility("SAT", "Satara District Hospital", "District Hospital", 17.680, 74.018, 3.2, True),
    Facility("KRD", "Karad CHC", "Community Health Centre", 17.289, 74.182, 1.6, True),
    Facility("WAI", "Wai CHC", "Community Health Centre", 17.951, 73.890, 1.5, True),
    Facility("PHL", "Phaltan CHC", "Community Health Centre", 17.985, 74.433, 1.4, True),
    Facility("KOR", "Koregaon PHC", "Primary Health Centre", 17.705, 74.167, 0.7, False),
    Facility("PTN", "Patan PHC", "Primary Health Centre", 17.370, 73.900, 0.6, False),
    Facility("MBL", "Mahabaleshwar PHC", "Primary Health Centre", 17.923, 73.656, 0.7, False),
    Facility("DHW", "Dahiwadi PHC", "Primary Health Centre", 17.680, 74.550, 0.6, False),
]

# id, name, category, unit, crit, cost, lead, shelf, moq, cold, base_daily
_MEDICINES = [
    Medicine("PCM", "Paracetamol 500mg", "Analgesic", "tablets", 1, 0.6, 4, 730, 5000, False, 220),
    Medicine("AMX", "Amoxicillin 500mg", "Antibiotic", "capsules", 3, 6.0, 5, 540, 1000, False, 90),
    Medicine("ORS", "ORS sachets", "Rehydration", "sachets", 3, 12.0, 3, 720, 500, False, 60),
    Medicine("MET", "Metformin 500mg", "Antidiabetic", "tablets", 2, 0.9, 6, 730, 5000, False, 160),
    Medicine("INS", "Insulin human 40IU", "Antidiabetic", "vials", 3, 165.0, 7, 365, 50, True, 9),
    Medicine("AML", "Amlodipine 5mg", "Antihypertensive", "tablets", 2, 0.8, 6, 730, 5000, False, 140),
    Medicine("OXY", "Oxytocin 10IU", "Obstetric", "ampoules", 3, 28.0, 6, 540, 100, True, 6),
    Medicine("SAL", "Salbutamol inhaler", "Respiratory", "inhalers", 2, 95.0, 5, 720, 100, False, 7),
    Medicine("ART", "Artesunate injection", "Antimalarial", "vials", 3, 210.0, 8, 540, 50, False, 3),
    Medicine("CEF", "Ceftriaxone 1g inj", "Antibiotic", "vials", 3, 38.0, 5, 720, 200, False, 22),
    Medicine("IFA", "Iron-folic acid", "Supplement", "tablets", 1, 0.5, 5, 720, 10000, False, 240),
    Medicine("ATR", "Atropine injection", "Emergency", "ampoules", 3, 9.0, 6, 720, 200, False, 4),
]

# Planted stories: (facility, medicine) -> overrides
_PLANTS: dict[tuple[str, str], dict] = {
    ("PTN", "AMX"): {"cover": 3.5, "trend": 0.25},
    ("KOR", "AMX"): {"cover": 6.0},
    ("SAT", "AMX"): {"cover": 110, "expiring_frac": 0.45, "expiring_days": 20},
    ("PHL", "AMX"): {"cover": 70},
    ("MBL", "ORS"): {"cover": 9.0, "surge": (2.4, 9)},
    ("SAT", "ORS"): {"cover": 75},
    ("KRD", "ORS"): {"cover": 60},
    ("WAI", "INS"): {"cover": 4.0, "trend": 0.15},
    ("KRD", "INS"): {"cover": 95, "expiring_frac": 0.35, "expiring_days": 25},
    ("PHL", "INS"): {"cover": 8.0},
    ("PHL", "OXY"): {"cover": 5.0},
    ("SAT", "OXY"): {"cover": 85},
    ("DHW", "MET"): {"cover": 5.0},
    ("KRD", "MET"): {"cover": 90, "expiring_frac": 0.30, "expiring_days": 30},
    ("WAI", "ART"): {"cover": 7.0},
    ("SAT", "ART"): {"cover": 65},
    ("PTN", "PCM"): {"cover": 50, "expiring_frac": 0.5, "expiring_days": 18},
}
_COVER_OVERRIDE = {"ATR": (4.0, 11.0)}  # network-wide shortage: redistribution alone cannot fix it
_INBOUND = [("KOR", "ORS", 300, 4), ("KRD", "CEF", 250, 3), ("SAT", "SAL", 150, 5), ("PHL", "IFA", 10000, 2)]


def _make_lots(rng: random.Random, fid: str, m: Medicine, qty: int, plant: dict) -> list[Lot]:
    lots: list[Lot] = []
    remaining = qty
    frac = plant.get("expiring_frac", 0)
    if frac > 0:
        q = max(1, round(qty * frac))
        lots.append(Lot(f"{m.id}-{fid}-1", q, plant.get("expiring_days", 25) + rng.randint(-2, 2)))
        remaining -= q
    parts = rng.choice([1, 2, 2, 3]) if remaining >= 30 else 1
    for k in range(parts):
        q = remaining if k == parts - 1 else round(remaining * rng.uniform(0.3, 0.6))
        remaining -= q
        if q > 0:
            lots.append(Lot(f"{m.id}-{fid}-{len(lots) + 1}", q, rng.randint(80, min(m.shelf_life, 520))))
    return lots


def build_network(today: date) -> Dataset:
    rng = random.Random(7)
    ds = Dataset("network", DATASETS["network"],
                 "Eight health facilities in one district, twelve essential medicines, with simulated demand, batches and expiry dates.",
                 today, {f.id: f for f in _FACILITIES}, {m.id: m for m in _MEDICINES},
                 history_days=P.history_days)
    for f in _FACILITIES:
        for m in _MEDICINES:
            if m.cold_chain and not f.cold_chain:
                continue
            plant = _PLANTS.get((f.id, m.id), {})
            rate = m.base_daily * f.scale * rng.uniform(0.85, 1.15)
            trend = plant.get("trend", rng.uniform(-0.05, 0.08))
            surge = plant.get("surge")
            key = (f.id, m.id)
            ds.history[key] = _history(rng, rate, P.history_days, ds.start_dow, trend, surge)
            eff = rate * (1 + trend) * (surge[0] if surge else 1)
            lo, hi = _COVER_OVERRIDE.get(m.id, (16.0, 55.0))
            cover = plant.get("cover", rng.uniform(lo, hi))
            ds.lots[key] = _make_lots(rng, f.id, m, max(2, round(cover * eff)), plant)
    for fid, mid, qty, eta in _INBOUND:
        ds.lots[(fid, mid)].append(Lot(f"{mid}-{fid}-PO", qty, eta + 300, eta, "PO-IN-TRANSIT"))
    return ds


def build(name: str, today: date | None = None) -> Dataset:
    today = today or _today()
    if name == "example":
        return build_example(today)
    if name == "network":
        return build_network(today)
    raise ValueError(f"unknown dataset {name!r}")
