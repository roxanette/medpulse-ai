"""FEFO inventory simulation: expiry, stock-outs and in-transit arrivals."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

# lot tuple: (qty, expiry_day, arrive_day)
LotT = tuple[float, int, int]


@dataclass(slots=True)
class Sim:
    stockout_day: float | None      # fractional day the first shortfall occurs
    stock_end: list[float]          # usable stock at end of each day
    waste: dict[int, float]         # input-lot index -> units expiring unused
    unmet: float


def simulate(lots: Sequence[LotT], demand: Sequence[float]) -> Sim:
    """Consume demand First-Expiry-First-Out. A lot is usable on days d < expiry_day."""
    n = len(lots)
    order = sorted(range(n), key=lambda i: (lots[i][1], lots[i][2]))
    rem = [float(lots[i][0]) for i in range(n)]
    waste: dict[int, float] = {}
    stock_end: list[float] = []
    stockout: float | None = None
    unmet = 0.0
    for d, need in enumerate(demand):
        avail = 0.0
        for i in order:
            if rem[i] <= 0 or lots[i][2] > d:
                continue
            if lots[i][1] <= d:
                waste[i] = waste.get(i, 0.0) + rem[i]
                rem[i] = 0.0
                continue
            avail += rem[i]
        left = need
        for i in order:
            if left <= 0:
                break
            if rem[i] <= 0 or lots[i][2] > d or lots[i][1] <= d:
                continue
            t = min(rem[i], left)
            rem[i] -= t
            left -= t
        if left > 1e-9:
            if stockout is None:
                stockout = d + (avail / need if need > 0 else 0.0)
            unmet += left
        stock_end.append(sum(rem[i] for i in range(n) if rem[i] > 0 and lots[i][2] <= d and lots[i][1] > d))
    return Sim(stockout, stock_end, waste, unmet)
