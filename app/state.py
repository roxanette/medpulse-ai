"""Thread-safe application state: dataset, forecasts, cached snapshot, approvals, audit log."""
from __future__ import annotations

import math
import threading
from dataclasses import asdict
from datetime import UTC, datetime

from . import data
from .forecast import Forecast, fit
from .models import Dataset, Key, Lot
from .snapshot import Snapshot, build_snapshot


class ConflictError(Exception):
    """The plan changed since the client loaded it."""


class AppState:
    def __init__(self, dataset: str = "network") -> None:
        self.lock = threading.RLock()
        self.load(dataset)

    # ------------------------------------------------------------------ lifecycle
    def load(self, name: str) -> None:
        with self.lock:
            self.ds: Dataset = data.build(name)
            self.fcs: dict[Key, Forecast] = {k: fit(self.ds.history[k], self.ds.start_dow) for k in self.ds.series}
            self.blocked: set[tuple[str, str, str]] = set()
            self.executed: list[dict] = []
            self.log: list[dict] = []
            self.version = 1
            self._snap: Snapshot | None = None
            self._event("system", f"Loaded dataset '{name}'")

    def snapshot(self) -> Snapshot:
        with self.lock:
            if self._snap is None:
                self._snap = build_snapshot(self.ds, self.fcs, self.blocked, self.version)
            return self._snap

    def _bump(self) -> None:
        self.version += 1
        self._snap = None

    def _event(self, kind: str, text: str, actor: str = "system") -> None:
        self.log.insert(0, {"ts": datetime.now(UTC).isoformat(timespec="seconds"),
                            "kind": kind, "actor": actor, "text": text})
        del self.log[200:]

    # ------------------------------------------------------------------ scenarios
    def surge(self, medicine_id: str, facility_id: str | None, mult: float, days: int) -> int:
        with self.lock:
            changed = data.apply_surge(self.ds, medicine_id, facility_id, mult, days)
            for k in changed:
                self.fcs[k] = fit(self.ds.history[k], self.ds.start_dow)
            self._bump()
            where = self.ds.facilities[facility_id].name if facility_id else "all facilities"
            self._event("scenario", f"Simulated {mult:g}x demand surge for {self.ds.medicines[medicine_id].name} at {where} over {days} days")
            return len(changed)

    # ------------------------------------------------------------------ approvals
    def _find(self, pid: str, version: int | None):
        snap = self.snapshot()
        if version is not None and version != snap.version:
            raise ConflictError("The plan changed since you loaded it. Refresh and review again.")
        for p in snap.proposals:
            if p.id == pid:
                return p
        raise KeyError(pid)

    def approve(self, pid: str, approver: str, role: str, version: int | None) -> dict:
        with self.lock:
            p = self._find(pid, version)
            arrive = max(1, math.ceil(p.eta_days))
            donor, recv = self.ds.lots[(p.from_id, p.medicine_id)], self.ds.lots[(p.to_id, p.medicine_id)]
            for ln in p.lots:
                lot = next(x for x in donor if x.id == ln["lot_id"])
                lot.qty -= ln["qty"]
                recv.append(Lot(f"{lot.id}>{p.to_id}", ln["qty"], ln["expiry_day"], arrive, p.id))
            donor[:] = [x for x in donor if x.qty > 0]
            rec = asdict(p) | {"status": "approved", "approved_by": approver, "role": role,
                               "approved_at": datetime.now(UTC).isoformat(timespec="seconds")}
            self.executed.insert(0, rec)
            self._bump()
            self._event("approved", f"{p.id} approved: {p.qty:,} {self.ds.medicines[p.medicine_id].name} "
                                    f"{self.ds.facilities[p.from_id].name} -> {self.ds.facilities[p.to_id].name}", f"{approver} ({role})")
            return rec

    def reject(self, pid: str, approver: str, role: str, version: int | None) -> dict:
        with self.lock:
            p = self._find(pid, version)
            self.blocked.add((p.medicine_id, p.from_id, p.to_id))
            self._bump()
            self._event("rejected", f"{p.id} rejected; pair excluded from future plans", f"{approver} ({role})")
            return asdict(p) | {"status": "rejected"}
