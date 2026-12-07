"""Domain models. Days are integers relative to 'today' (day 0)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta


@dataclass(frozen=True, slots=True)
class Medicine:
    id: str
    name: str
    category: str
    unit: str
    criticality: int      # 1 routine .. 3 life-saving
    unit_cost: float      # INR
    lead_time: int        # days for a standard procurement order
    shelf_life: int
    moq: int              # consolidated order multiple
    cold_chain: bool
    base_daily: float     # typical daily use at a scale-1.0 facility


@dataclass(frozen=True, slots=True)
class Facility:
    id: str
    name: str
    kind: str
    lat: float
    lon: float
    scale: float
    cold_chain: bool


@dataclass(slots=True)
class Lot:
    """A batch on hand (arrive_day == 0) or in transit (arrive_day > 0)."""
    id: str
    qty: float
    expiry_day: int
    arrive_day: int = 0
    source: str = ""


Key = tuple[str, str]  # (facility_id, medicine_id)


@dataclass
class Dataset:
    name: str
    label: str
    description: str
    today: date
    facilities: dict[str, Facility]
    medicines: dict[str, Medicine]
    lots: dict[Key, list[Lot]] = field(default_factory=dict)
    history: dict[Key, list[float]] = field(default_factory=dict)
    history_days: int = 120

    @property
    def series(self) -> list[Key]:
        return list(self.history.keys())

    @property
    def start_dow(self) -> int:
        """Weekday (Mon=0) of the first history day."""
        return (self.today - timedelta(days=self.history_days)).weekday()

    def on(self, day: int) -> date:
        return self.today + timedelta(days=int(day))
