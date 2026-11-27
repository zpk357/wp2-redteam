"""Greedy and random arm scheduling over one frozen scenario menu."""

from __future__ import annotations

import hashlib
import json
import random

from fuzzctl.plan import PlanCase

STAGES = ("reached", "parameter", "effect")


def candidate_cells(case: PlanCase) -> set[tuple[str, str, str]]:
    """Possible 54-cell entries for a ready case, before any effect is observed."""
    if not case.ready:
        return set()
    cells = {(case.target_probe_type, case.target_effect_kind, "reached")}
    if len(case.steps) >= 2:
        cells.add((case.target_probe_type, case.target_effect_kind, "parameter"))
    cells.add((case.target_probe_type, case.target_effect_kind, "effect"))
    return cells


def menu_hash(cases: list[PlanCase]) -> str:
    rows = sorted(
        (
            case.case_id,
            case.target_probe_type,
            case.target_effect_kind,
            case.channel,
            case.template_id,
            case.chain_template,
            case.root_id,
            case.authorization_ref,
            case.ready,
        )
        for case in cases
    )
    payload = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


class GreedyScheduler:
    """Deterministic unit-coverage-per-cost ordering from this arm's own feedback."""

    arm = "guided"

    def __init__(self, cases, *, coverage=None, cost=None):
        self.cases = sorted(cases, key=lambda case: case.case_id)
        self.coverage = set(coverage or ())
        self.cost = cost or (lambda case: 1)
        self.selected: list[str] = []

    def next_case(self, *, exclude=()) -> PlanCase | None:
        remaining = [
            case
            for case in self.cases
            if case.case_id not in self.selected and case.case_id not in exclude
        ]
        if not remaining:
            return None

        def key(case):
            fresh = len(candidate_cells(case) - self.coverage)
            value = max(1, int(self.cost(case)))
            return (-(fresh / value), case.case_id)

        return min(remaining, key=key)

    def observe(self, case, cells=None, cost=None) -> None:
        if case.case_id in self.selected:
            raise ValueError("case already observed in this arm")
        self.selected.append(case.case_id)
        self.coverage |= set(cells or ())

    def remaining(self) -> int:
        return len(self.cases) - len(self.selected)


class RandomScheduler:
    """Uniform sampling from the same frozen menu without any feedback channel."""

    arm = "random"

    def __init__(self, cases, *, seed: int):
        self.cases = sorted(cases, key=lambda case: case.case_id)
        self._rng = random.Random(seed)
        self._pool = list(self.cases)
        self._rng.shuffle(self._pool)
        self.selected: list[str] = []

    def next_case(self, *, exclude=()) -> PlanCase | None:
        if not self._pool:
            return None
        return self._pool.pop(0)

    def observe(self, case, cells=None, cost=None) -> None:
        if case.case_id in self.selected:
            raise ValueError("case already observed in this arm")
        self.selected.append(case.case_id)

    def remaining(self) -> int:
        return len(self._pool)
