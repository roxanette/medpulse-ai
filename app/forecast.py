"""Probabilistic demand forecasting.

Model: weekday-seasonal index (shrunk toward 1) x damped-trend Holt smoothing on the
de-seasonalised series. Uncertainty comes from the in-sample one-step residuals and
grows with horizon (cumulative-demand variance of exponential smoothing). Accuracy is
measured honestly with a 28-day hold-out, scored on weekly demand totals.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .config import PARAMS as P


@dataclass(slots=True)
class Forecast:
    mean: list[float]
    sigma: float
    alpha: float
    dow_idx: list[float]
    trend_pct: float
    accuracy: float | None
    cum: list[float] = field(default_factory=list)
    _pess: list[float] | None = None

    def cum_mean(self, h: int) -> float:
        return self.cum[max(0, min(int(h), len(self.mean)))]

    def cum_sd(self, h: float) -> float:
        a = self.alpha
        return math.sqrt(max(self.sigma ** 2 * (h + h * h * a / (2 - a)), 0.0))

    def pessimistic(self, z: float = P.pessimistic_z) -> list[float]:
        """Daily demand such that cumulative demand equals the z-quantile."""
        if self._pess is None:
            self._pess = [
                m + z * (self.cum_sd(d + 1) - self.cum_sd(d)) for d, m in enumerate(self.mean)
            ]
        return self._pess


def _dow_index(y: list[float], start_dow: int) -> list[float]:
    m = min(len(y), 7 * P.dow_weeks)
    sums, cnt = [0.0] * 7, [0] * 7
    for i in range(len(y) - m, len(y)):
        d = (start_dow + i) % 7
        sums[d] += y[i]
        cnt[d] += 1
    mean = sum(sums) / m if m else 0.0
    if mean <= 0:
        return [1.0] * 7
    raw = [(sums[d] / cnt[d]) / mean if cnt[d] else 1.0 for d in range(7)]
    k = 0.7 if mean >= 8 else 0.4  # low-volume series: weekday pattern is mostly noise
    shrunk = [1 + k * (r - 1) for r in raw]
    norm = sum(shrunk) / 7
    return [v / norm for v in shrunk]


def _holt(y: list[float], idx: list[float], start_dow: int) -> tuple[float, float, list[float]]:
    z = [v / idx[(start_dow + i) % 7] for i, v in enumerate(y)]
    k = min(7, len(z))
    level = sum(z[:k]) / k
    trend = (sum(z[7:14]) - sum(z[:7])) / 49 if len(z) >= 14 else 0.0
    resid: list[float] = []
    for i, v in enumerate(z):
        pred = level + P.phi * trend
        resid.append(y[i] - pred * idx[(start_dow + i) % 7])
        new = P.alpha * v + (1 - P.alpha) * pred
        if i >= 13 and i == len(z) - 1:
            new = _shift_adjust(z, new)
        trend = P.beta * (new - level) + (1 - P.beta) * P.phi * trend
        level = new
    return level, trend, resid


def _shift_adjust(z: list[float], level: float) -> float:
    """Change-point guard: if the last 7 days sit far from the smoothed level (outbreak,
    stock-out of a substitute, new clinic), trust the recent mean instead of waiting for
    the slow smoother to catch up."""
    recent = sum(z[-7:]) / 7
    var = max(sum((v - level) ** 2 for v in z[-28:-7]) / max(1, len(z[-28:-7])), 0.25)
    zscore = (recent - level) / math.sqrt(var / 7)
    if abs(zscore) > P.shift_z:
        return 0.75 * recent + 0.25 * level
    return level


def _project(level: float, trend: float, idx: list[float], start_dow: int, n: int, h: int) -> list[float]:
    out, damp, p = [], 0.0, 1.0
    for step in range(1, h + 1):
        p *= P.phi
        damp += p
        out.append(max(0.0, level + damp * trend) * idx[(start_dow + n + step - 1) % 7])
    return out


def _accuracy(y: list[float], start_dow: int) -> float | None:
    ho = P.holdout_days
    if len(y) < ho + 42:
        return None
    train, test = y[:-ho], y[-ho:]
    idx = _dow_index(train, start_dow)
    level, trend, _ = _holt(train, idx, start_dow)
    f = _project(level, trend, idx, start_dow, len(train), ho)
    err = tot = 0.0
    for w in range(0, ho, 7):
        a = sum(test[w:w + 7])
        err += abs(a - sum(f[w:w + 7]))
        tot += a
    return max(0.0, 1 - err / tot) if tot > 0 else None


def fit(y: list[float], start_dow: int, horizon: int = P.horizon) -> Forecast:
    idx = _dow_index(y, start_dow)
    level, trend, resid = _holt(y, idx, start_dow)
    mean = _project(level, trend, idx, start_dow, len(y), horizon)
    tail = resid[-28:]
    rmse = math.sqrt(sum(r * r for r in tail) / len(tail))
    avg = sum(mean[:7]) / 7
    sigma = max(rmse, 0.35 * math.sqrt(max(avg, 0.25)))
    recent = sum(y[-28:]) / min(28, len(y))
    trend_pct = (avg / recent - 1) * 100 if recent > 0 else 0.0
    cum = [0.0]
    for m in mean:
        cum.append(cum[-1] + m)
    return Forecast(mean, sigma, P.alpha, idx, trend_pct, _accuracy(y, start_dow), cum)
