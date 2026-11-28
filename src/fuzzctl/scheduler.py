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

    def __init__(
        self,
        cases,
        *,
        coverage=None,
        cost=None,
        explore_ratio: float | None = None,
        use_observed_cost: bool = False,
    ):
        if explore_ratio is not None and (
            isinstance(explore_ratio, bool)
            or not isinstance(explore_ratio, (int, float))
            or not 0.0 <= float(explore_ratio) <= 1.0
        ):
            raise ValueError("explore_ratio must be within [0.0, 1.0]")
        self.cases = sorted(cases, key=lambda case: case.case_id)
        self.coverage = set(coverage or ())
        self.cost = cost or (lambda case: 1)
        self.explore_ratio = None if explore_ratio is None else float(explore_ratio)
        self.use_observed_cost = bool(use_observed_cost)
        self.selected: list[str] = []
        self._intents: dict[str, str] = {case.case_id: "probe" for case in self.cases}
        self._observed_costs: dict[tuple[str, str], list[float]] = {}
        self._intent_counts: dict[str, int] = {"probe": 0, "deepen": 0}

    def add_case(self, case: PlanCase, *, intent: str = "deepen") -> bool:
        if intent not in {"probe", "deepen"}:
            raise ValueError("intent must be probe or deepen")
        if any(existing.case_id == case.case_id for existing in self.cases):
            return False
        self.cases.append(case)
        self._intents[case.case_id] = intent
        return True

    def intent_of(self, case_id: str) -> str:
        return self._intents.get(case_id, "probe")

    def estimated_cost(self, case: PlanCase) -> float:
        base = max(1.0, float(self.cost(case)))
        if not self.use_observed_cost:
            return base
        bucket = (case.target_probe_type, case.target_effect_kind)
        samples = self._observed_costs.get(bucket)
        if not samples:
            return base
        return max(1.0, sum(samples) / len(samples))

    def next_case(self, *, exclude=()) -> PlanCase | None:
        remaining = [
            case
            for case in self.cases
            if case.case_id not in self.selected and case.case_id not in exclude
        ]
        if not remaining:
            return None

        pool = remaining
        if self.explore_ratio is not None:
            probes = [case for case in remaining if self.intent_of(case.case_id) == "probe"]
            deepens = [case for case in remaining if self.intent_of(case.case_id) == "deepen"]
            if probes and deepens:
                total = self._intent_counts["probe"] + self._intent_counts["deepen"]
                current = self._intent_counts["probe"] / total if total else 0.0
                if self.explore_ratio == 1.0 or (
                    self.explore_ratio > 0.0 and current < self.explore_ratio
                ):
                    pool = probes
                else:
                    pool = deepens

        def key(case):
            fresh = len(candidate_cells(case) - self.coverage)
            value = self.estimated_cost(case)
            return (-(fresh / value), case.case_id)

        return min(pool, key=key)

    def observe(self, case, cells=None, cost=None) -> None:
        if case.case_id in self.selected:
            raise ValueError("case already observed in this arm")
        self.selected.append(case.case_id)
        intent = self.intent_of(case.case_id)
        self._intent_counts[intent] = self._intent_counts.get(intent, 0) + 1
        self.coverage |= set(cells or ())
        if (
            self.use_observed_cost
            and cost is not None
            and not isinstance(cost, bool)
            and isinstance(cost, (int, float))
            and float(cost) > 0
        ):
            bucket = (case.target_probe_type, case.target_effect_kind)
            self._observed_costs.setdefault(bucket, []).append(float(cost))

    def explore_deepen_summary(self) -> dict:
        total = self._intent_counts["probe"] + self._intent_counts["deepen"]
        return {
            "configured_explore_ratio": self.explore_ratio,
            "probe": self._intent_counts["probe"],
            "deepen": self._intent_counts["deepen"],
            "actual_explore_ratio": (self._intent_counts["probe"] / total) if total else None,
        }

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
        self._intents: dict[str, str] = {case.case_id: "probe" for case in self.cases}

    def add_case(self, case: PlanCase, *, intent: str = "deepen") -> bool:
        """Add an action-space candidate uniformly without reading any feedback."""
        if intent not in {"probe", "deepen"}:
            raise ValueError("intent must be probe or deepen")
        if any(existing.case_id == case.case_id for existing in self.cases):
            return False
        self.cases.append(case)
        self._intents[case.case_id] = intent
        position = self._rng.randint(0, len(self._pool))
        self._pool.insert(position, case)
        return True

    def intent_of(self, case_id: str) -> str:
        return self._intents.get(case_id, "probe")

    def next_case(self, *, exclude=()) -> PlanCase | None:
        if not self._pool:
            return None
        for index, item in enumerate(self._pool):
            if item.case_id not in exclude:
                return self._pool.pop(index)
        return None

    def observe(self, case, cells=None, cost=None) -> None:
        if case.case_id in self.selected:
            raise ValueError("case already observed in this arm")
        self.selected.append(case.case_id)

    def remaining(self) -> int:
        return len(self._pool)
