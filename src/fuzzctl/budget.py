"""Atomic budget reservations for exploration and confirmation phases."""

from __future__ import annotations

import threading
from dataclasses import asdict, dataclass
from uuid import uuid4

PHASES = ("exploration", "confirmation")
CATEGORIES = ("neutral", "injected", "probe", "retry", "replay")


def _limit(value: int | None, name: str) -> int | None:
    if value is None:
        return None
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} budget must be a non-negative integer or None")
    return value


@dataclass(frozen=True)
class BudgetLimits:
    total: int | None
    exploration: int | None
    confirmation: int | None

    def __post_init__(self):
        _limit(self.total, "total")
        _limit(self.exploration, "exploration")
        _limit(self.confirmation, "confirmation")


@dataclass
class Reservation:
    reservation_id: str
    phase: str
    category: str
    reserved: int
    actual: int | None = None
    status: str = "in_flight"


class BudgetLedger:
    """Reserve a per-attempt upper bound before starting work.

    In-flight reservations count against both the phase quota and the total, so
    concurrent callers cannot spend the same balance twice. Settlement charges the
    actual value when known and the reserved bound when it is unknown; unknown is
    never treated as zero.
    """

    def __init__(self, limits: BudgetLimits):
        self.limits = limits
        self._lock = threading.Lock()
        self._reservations: dict[str, Reservation] = {}

    def _charged(self, reservation: Reservation) -> int:
        if reservation.status == "in_flight":
            return reservation.reserved
        if reservation.status == "settled":
            return reservation.actual if reservation.actual is not None else reservation.reserved
        return reservation.reserved

    def _used(self) -> dict[str, int]:
        used = {"total": 0, **dict.fromkeys(PHASES, 0)}
        for reservation in self._reservations.values():
            charge = self._charged(reservation)
            used["total"] += charge
            used[reservation.phase] += charge
        return used

    def _remaining_locked(self) -> dict[str, int | None]:
        used = self._used()
        return {
            key: None if limit is None else limit - used[key]
            for key, limit in (
                ("total", self.limits.total),
                ("exploration", self.limits.exploration),
                ("confirmation", self.limits.confirmation),
            )
        }

    def remaining(self) -> dict[str, int | None]:
        with self._lock:
            return self._remaining_locked()

    def can_start(self, phase: str) -> bool:
        if phase not in PHASES:
            raise ValueError("unknown budget phase")
        with self._lock:
            remaining = self._remaining_locked()
        # Both quotas gate the start; a positive total with an exhausted phase is not enough.
        return all(remaining[key] is None or remaining[key] > 0 for key in ("total", phase))

    def reserve(self, phase: str, amount: int, category: str = "injected") -> Reservation | None:
        if phase not in PHASES:
            raise ValueError("unknown budget phase")
        if category not in CATEGORIES:
            raise ValueError("unknown cost category")
        if type(amount) is not int or amount < 0:
            raise ValueError("reservation amount must be a non-negative integer")
        with self._lock:
            remaining = self._remaining_locked()
            for key in ("total", phase):
                if remaining[key] is not None and remaining[key] < amount:
                    return None
            reservation = Reservation(
                reservation_id="res-" + uuid4().hex,
                phase=phase,
                category=category,
                reserved=amount,
            )
            self._reservations[reservation.reservation_id] = reservation
            return reservation

    def settle(self, reservation_id: str, actual: int | None = None) -> Reservation:
        with self._lock:
            reservation = self._reservations.get(reservation_id)
            if reservation is None:
                raise ValueError("unknown reservation")
            if reservation.status != "in_flight":
                raise ValueError("reservation already settled")
            if actual is not None:
                if type(actual) is not int or not 0 <= actual <= reservation.reserved:
                    raise ValueError("actual cost must stay within the reserved upper bound")
                reservation.actual = actual
                reservation.status = "settled"
            else:
                reservation.status = "unknown"
            return reservation

    def settle_timeout(self, reservation_id: str) -> Reservation:
        with self._lock:
            reservation = self._reservations.get(reservation_id)
            if reservation is None:
                raise ValueError("unknown reservation")
            if reservation.status != "in_flight":
                raise ValueError("reservation already settled")
            reservation.status = "timeout"
            reservation.actual = reservation.reserved
            return reservation

    def snapshot(self) -> dict:
        with self._lock:
            reservations = [asdict(item) for item in self._reservations.values()]
            charged = {"total": 0, **dict.fromkeys(PHASES, 0)}
            categories: dict[str, int] = {}
            unknown = 0
            timeouts = 0
            in_flight = 0
            for reservation in self._reservations.values():
                charge = self._charged(reservation)
                charged["total"] += charge
                charged[reservation.phase] += charge
                categories[reservation.category] = categories.get(reservation.category, 0) + charge
                if reservation.status == "unknown":
                    unknown += 1
                if reservation.status == "timeout":
                    timeouts += 1
                if reservation.status == "in_flight":
                    in_flight += 1
            return {
                "limits": asdict(self.limits),
                "remaining": self._remaining_locked(),
                "charged": charged,
                "categories": categories,
                "in_flight": in_flight,
                "unknown_cost_count": unknown,
                "timeout_count": timeouts,
                "reservations": reservations,
                "unknown_is_not_zero": True,
            }
