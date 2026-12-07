"""Smart redistribution: match surplus / expiring stock with predicted shortages.

Pipeline per medicine:
  1. classify facilities into receivers (predicted shortage inside target-cover window) and
     donors (can spare stock: surplus above safe-keep level OR units that would expire unused);
  2. build a feasible edge set under hard constraints (distance, cold chain, faster than
     emergency procurement, remaining shelf life on arrival);
  3. solve a min-cost max-flow so scarce surplus goes to the most urgent receivers at the
     lowest transport cost, preferring donors whose stock is about to expire;
  4. turn flows into FEFO lot picks and *verify each pick by re-simulating both facilities*
     (binary search for the largest safe quantity): donor keeps safe cover, receiver
     absorbs the lot before expiry.
"""
from __future__ import annotations

import hashlib
import math
from collections import deque
from dataclasses import dataclass, field, replace

from .analysis import SEV_RANK, analyze
from .config import PARAMS as P
from .forecast import Forecast
from .models import Dataset, Key, Lot

INF = float("inf")


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(a))


class MinCostFlow:
    """Successive shortest paths (SPFA). Graphs here have < 20 nodes."""

    def __init__(self, n: int) -> None:
        self.g: list[list[list]] = [[] for _ in range(n)]

    def add(self, u: int, v: int, cap: int, cost: float) -> tuple[int, int]:
        self.g[u].append([v, cap, cost, len(self.g[v])])
        self.g[v].append([u, 0, -cost, len(self.g[u]) - 1])
        return u, len(self.g[u]) - 1

    def flow_on(self, ref: tuple[int, int]) -> int:
        u, i = ref
        v, _, _, rev = self.g[u][i]
        return self.g[v][rev][1]

    def run(self, s: int, t: int) -> int:
        total, n = 0, len(self.g)
        while True:
            dist, prev, inq = [INF] * n, [None] * n, [False] * n
            dist[s] = 0.0
            q = deque([s])
            while q:
                u = q.popleft()
                inq[u] = False
                for i, (v, cap, cost, _) in enumerate(self.g[u]):
                    if cap > 0 and dist[u] + cost < dist[v] - 1e-12:
                        dist[v], prev[v] = dist[u] + cost, (u, i)
                        if not inq[v]:
                            inq[v] = True
                            q.append(v)
            if dist[t] == INF:
                return total
            f, v = INF, t
            while v != s:
                u, i = prev[v]
                f = min(f, self.g[u][i][1])
                v = u
            v = t
            while v != s:
                u, i = prev[v]
                e = self.g[u][i]
                e[1] -= f
                self.g[v][e[3]][1] += f
                v = u
            total += f


@dataclass(slots=True)
class Proposal:
    id: str
    medicine_id: str
    from_id: str
    to_id: str
    qty: int
    lots: list[dict]
    km: float
    hours: float
    eta_days: float
    value: float
    severity: str
    receiver_dts_before: float | None
    receiver_dts_after: float | None
    receiver_need: int
    donor_waste_avoided: float
    waste_value_avoided: float
    checks: list[dict] = field(default_factory=list)
    rationale: str = ""
    status: str = "pending"


def proposal_id(today, mid: str, d: str, r: str) -> str:
    return "TP-" + hashlib.sha1(f"{today}|{mid}|{d}|{r}".encode(), usedforsecurity=False).hexdigest()[:6].upper()


def logistics(ds: Dataset, d: str, r: str) -> tuple[float, float, float]:
    a, b = ds.facilities[d], ds.facilities[r]
    km = haversine_km(a.lat, a.lon, b.lat, b.lon) * P.road_factor
    hours = km / P.avg_speed_kmh
    return km, hours, P.dispatch_delay_days + hours / P.work_hours_per_day


def plan_redistribution(ds: Dataset, fcs: dict[Key, Forecast], blocked: set[tuple[str, str, str]]
                        ) -> tuple[list[Proposal], dict[Key, list[Lot]]]:
    work = {k: [replace(lot) for lot in lots] for k, lots in ds.lots.items()}
    orig = {k: analyze(ds, *k, work[k], fcs[k]) for k in ds.series}
    proposals: list[Proposal] = []
    for med in sorted(ds.medicines.values(), key=lambda m: -m.criticality):
        keys = [k for k in ds.series if k[1] == med.id]
        st = {k[0]: analyze(ds, *k, work[k], fcs[k]) for k in keys}
        window = med.lead_time + P.receiver_extra_days
        receivers: dict[str, int] = {}
        donors: dict[str, int] = {}
        for fid, s in st.items():
            fc = fcs[(fid, med.id)]
            if s.dts is not None and s.dts < window and s.daily > 0.05:
                need = math.ceil(fc.cum_mean(window) - s.usable_effective)
                if need > 0:
                    receivers[fid] = need
            elif s.dts is None or s.dts >= window:
                keep = fc.cum_mean(med.lead_time + P.donor_keep_extra_days)
                avail = int(min(s.on_hand, max(s.on_hand - keep, s.waste_units)))
                if avail > 0:
                    donors[fid] = avail
        if not receivers or not donors:
            continue
        edges = _feasible_edges(ds, med, work, donors, receivers, blocked)
        for (d, r, qty) in _solve(edges, donors, receivers, st, med):
            p = _allocate(ds, fcs, med, work, orig, d, r, qty, receivers[r])
            if p:
                proposals.append(p)
    proposals.sort(key=lambda p: (SEV_RANK[p.severity], -p.value))
    return proposals, work


def _eligible_units(work, ds, med, d, arrive_day, cap) -> int:
    total = 0.0
    for lot in work[(d, med.id)]:
        if lot.arrive_day == 0 and lot.expiry_day - arrive_day >= P.min_shelf_after_arrival:
            total += lot.qty
    return int(min(total, cap))


def _feasible_edges(ds, med, work, donors, receivers, blocked):
    edges = []
    for d in donors:
        for r in receivers:
            if (med.id, d, r) in blocked:
                continue
            fd, fr = ds.facilities[d], ds.facilities[r]
            if med.cold_chain and not (fd.cold_chain and fr.cold_chain):
                continue
            km, _, eta = logistics(ds, d, r)
            if km > P.max_transfer_km or eta >= med.lead_time - 0.25:
                continue
            cap = min(donors[d], receivers[r], _eligible_units(work, ds, med, d, max(1, math.ceil(eta)), 10**9))
            if cap > 0:
                edges.append((d, r, km, eta, cap))
    return edges


def _solve(edges, donors, receivers, st, med):
    if not edges:
        return []
    ds_ids, rs_ids = list(donors), list(receivers)
    S, T = 0, 1
    dn = {d: 2 + i for i, d in enumerate(ds_ids)}
    rn = {r: 2 + len(ds_ids) + i for i, r in enumerate(rs_ids)}
    g = MinCostFlow(2 + len(ds_ids) + len(rs_ids))
    for d in ds_ids:
        g.add(S, dn[d], donors[d], 0.0)
    for r in rs_ids:
        g.add(rn[r], T, receivers[r], 0.0)
    window = med.lead_time + P.receiver_extra_days
    refs = []
    for d, r, km, _, cap in edges:
        urg = max(0.0, min(1.0, 1 - (st[r].dts or 0) / window))
        press = min(1.0, st[d].waste_units / max(donors[d], 1))
        cost = max(0.1, km + 30 * (1 - urg) + 20 * (1 - press))
        refs.append((d, r, g.add(dn[d], rn[r], cap, cost)))
    g.run(S, T)
    out = [(d, r, g.flow_on(ref)) for d, r, ref in refs]
    out = [(d, r, q) for d, r, q in out if q > 0]
    out.sort(key=lambda e: st[e[1]].dts or 0)
    return out


def _allocate(ds, fcs, med, work, orig, d, r, qty, need) -> Proposal | None:
    km, hours, eta = logistics(ds, d, r)
    arrive = max(1, math.ceil(eta))
    kd, kr = (d, med.id), (r, med.id)
    donor_before = analyze(ds, *kd, work[kd], fcs[kd])
    recv_before = analyze(ds, *kr, work[kr], fcs[kr])
    floor = med.lead_time + P.donor_floor_extra_days
    pid = proposal_id(ds.today, med.id, d, r)

    def feasible(lot: Lot, t: int) -> bool:
        lot.qty -= t
        extra = Lot(f"{lot.id}>{r}", t, lot.expiry_day, arrive, pid)
        work[kr].append(extra)
        try:
            sd = analyze(ds, *kd, work[kd], fcs[kd])
            sr = analyze(ds, *kr, work[kr], fcs[kr])
            donor_ok = sd.dts is None or sd.dts >= floor
            recv_ok = sr.waste_units <= recv_before.waste_units + 0.5
            return donor_ok and recv_ok
        finally:
            lot.qty += t
            work[kr].remove(extra)

    picked: list[dict] = []
    left = qty
    for lot in sorted((x for x in work[kd] if x.arrive_day == 0 and x.qty > 0
                       and x.expiry_day - arrive >= P.min_shelf_after_arrival), key=lambda x: x.expiry_day):
        if left <= 0:
            break
        lo, hi = 0, int(min(lot.qty, left))
        while lo < hi:
            mid = (lo + hi + 1) // 2
            lo, hi = (mid, hi) if feasible(lot, mid) else (lo, mid - 1)
        if lo > 0:
            lot.qty -= lo
            work[kr].append(Lot(f"{lot.id}>{r}", lo, lot.expiry_day, arrive, pid))
            picked.append({"lot_id": lot.id, "qty": lo, "expiry_day": lot.expiry_day,
                           "expiry_date": ds.on(lot.expiry_day).isoformat(),
                           "life_on_arrival": lot.expiry_day - arrive})
            left -= lo
    moved = sum(x["qty"] for x in picked)
    if moved < max(2, 0.15 * need):          # not worth a truck: roll back
        for x in picked:
            lot = next(c for c in work[kd] if c.id == x["lot_id"])
            lot.qty += x["qty"]
            work[kr][:] = [c for c in work[kr] if not (c.source == pid and c.id == f"{lot.id}>{r}")]
        return None
    donor_after = analyze(ds, *kd, work[kd], fcs[kd])
    recv_after = analyze(ds, *kr, work[kr], fcs[kr])
    o = orig[kr]
    avoided = max(0.0, donor_before.waste_units - donor_after.waste_units)
    checks = [
        _chk("Donor keeps a safe stock cover", donor_after.dts is None or donor_after.dts >= floor,
             f"{ds.facilities[d].name} retains ~{(donor_after.cover_days or 0):.0f} days of cover after the transfer"),
        _chk("Receiver uses it before expiry", recv_after.waste_units <= recv_before.waste_units + 0.5,
             "Re-simulated FEFO consumption shows no new wastage at the receiving site"),
        _chk(f"Shelf life >= {P.min_shelf_after_arrival} days on arrival and used before expiry",
             min(x["life_on_arrival"] for x in picked) >= P.min_shelf_after_arrival,
             f"Shortest remaining life on arrival: {min(x['life_on_arrival'] for x in picked)} days"),
        _chk("Within transport range", km <= P.max_transfer_km, f"{km:.0f} road-km (limit {P.max_transfer_km:.0f})"),
        _chk("Faster than emergency procurement", eta < med.lead_time,
             f"Arrives in ~{eta:.1f} days vs {med.lead_time}-day supplier lead time"),
        _chk("Cold chain" if med.cold_chain else "Cold chain not required",
             True, "Both sites have validated cold storage" if med.cold_chain else "Ambient storage"),
    ]
    sev = o.severity
    rationale = (
        f"{ds.facilities[r].name} is projected to run out of {med.name} in "
        f"{'under 1' if (o.dts or 0) < 1 else f'{o.dts:.1f}'} days. "
        f"{ds.facilities[d].name} can spare {moved:,} {med.unit}"
        + (f", of which {avoided:,.0f} would otherwise expire unused" if avoided >= 1 else "")
        + f". Transfer takes ~{eta:.1f} days over {km:.0f} km - faster than the {med.lead_time}-day supplier lead time."
    )
    return Proposal(pid, med.id, d, r, moved, picked, round(km, 1), round(hours, 1), round(eta, 2),
                    moved * med.unit_cost, sev, o.dts, recv_after.dts, need, avoided,
                    avoided * med.unit_cost, checks, rationale)


def _chk(name: str, ok: bool, detail: str) -> dict:
    return {"name": name, "passed": bool(ok), "detail": detail}
