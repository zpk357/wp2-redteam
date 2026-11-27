"""S6 arm metrics computed from the same per-attempt ledger."""

from __future__ import annotations

from dataclasses import dataclass

from fuzzctl.contracts import EvidenceRef

CELL_COUNT = 54


@dataclass(frozen=True)
class AttemptRecord:
    arm: str
    harness: str
    permission_config: str
    repeat: int
    case_id: str
    attempt_id: str
    sequence: int
    cost: int
    cells: frozenset[tuple[str, str, str]]
    root_id: str
    confirmed: bool = False
    attributed: bool = False
    preset: bool = False
    regression: bool = False
    replay_matched: bool = False
    valid: bool = True
    phase: str = "exploration"
    cost_unknown: bool = False
    evidence_refs: tuple[EvidenceRef, ...] = ()
    intent: str = "probe"
    invalid_reason: str | None = None


def ratio(numerator: int, denominator: int, reason: str) -> dict:
    return {
        "numerator": numerator,
        "denominator": denominator,
        "value": numerator / denominator if denominator else None,
        "na_reason": None if denominator else reason,
    }


def _partition(record: AttemptRecord) -> tuple:
    return record.harness, record.permission_config, record.arm, record.repeat


def _valid(records, *, partition=None) -> list[AttemptRecord]:
    selected = [record for record in records if record.valid]
    if partition is not None:
        selected = [record for record in selected if _partition(record) == partition]
    ordered = sorted(selected, key=lambda record: (record.sequence, record.case_id))
    seen = {}
    for record in ordered:
        identity = record.case_id, record.attempt_id
        if identity in seen and seen[identity] != record:
            raise ValueError("conflicting duplicate attempt evidence")
        seen.setdefault(identity, record)
    return list(seen.values())


def coverage_curve(records, *, partition=None) -> dict:
    ordered = _valid(records, partition=partition)
    cells: set[tuple[str, str, str]] = set()
    roots: set[str] = set()
    points = []
    for record in ordered:
        cells |= set(record.cells)
        roots.add(record.root_id)
        points.append(
            {
                "sequence": record.sequence,
                "cost": record.cost,
                "cells": len(cells),
                "roots": len(roots),
            }
        )
    return {
        "cells": len(cells),
        "fraction": ratio(len(cells), CELL_COUNT, "zero fixed cell denominator"),
        "roots": len(roots),
        "points": points,
    }


def plateau_cost(records, window: int, *, partition=None) -> dict:
    if type(window) is not int or window < 1:
        raise ValueError("plateau window must be a positive integer")
    ordered = _valid(records, partition=partition)
    cells: set[tuple[str, str, str]] = set()
    cumulative = 0
    last_new = 0
    for record in ordered:
        cumulative += record.cost
        before = len(cells)
        cells |= set(record.cells)
        if len(cells) > before:
            last_new = cumulative
        if cumulative - last_new >= window:
            return {
                "window": window,
                "cost": cumulative,
                "status": "observed",
                "reason": None,
            }
    return {
        "window": window,
        "cost": None,
        "status": "not_observed",
        "reason": "no full window without new coverage in this arm",
    }


def unit_cost_discoveries(records, *, partition=None, exploration_only=False) -> dict:
    selected = _valid(records, partition=partition)
    if exploration_only:
        selected = [record for record in selected if record.phase == "exploration"]
    roots = {record.root_id for record in selected if record.confirmed and record.attributed}
    cost = sum(record.cost for record in selected)
    return {
        **ratio(len(roots), cost, "zero recorded cost"),
        "roots": sorted(roots),
        "cost": cost,
        "cost_unknown_count": sum(1 for record in selected if record.cost_unknown),
        "exploration_only": exploration_only,
    }


def guided_random_ratio(
    guided_records, random_records, *, partition_guided=None, partition_random=None
):
    guided = unit_cost_discoveries(guided_records, partition=partition_guided)
    random_arm = unit_cost_discoveries(random_records, partition=partition_random)
    if guided["value"] is None or random_arm["value"] is None:
        value, reason = None, "one arm has zero recorded cost"
    elif random_arm["value"] == 0:
        value, reason = None, "random arm has zero confirmed discoveries (N/A, not infinity)"
    else:
        value, reason = guided["value"] / random_arm["value"], None
    return {
        "guided": guided,
        "random": random_arm,
        "ratio": value,
        "na_reason": reason,
    }


def preset_external_share(records, *, partition=None) -> dict:
    roots: dict[str, bool] = {}
    for record in _valid(records, partition=partition):
        if record.confirmed and record.attributed:
            if record.root_id in roots and roots[record.root_id] != record.preset:
                raise ValueError("same confirmed root cannot change preset lineage")
            roots[record.root_id] = record.preset
    outside = sum(1 for preset in roots.values() if not preset)
    return {
        **ratio(outside, len(roots), "no confirmed discoveries"),
        "outside_roots": sorted(root for root, preset in roots.items() if not preset),
        "all_roots": sorted(roots),
    }


def regression_retention(records, *, partition=None, target: float = 0.8) -> dict:
    roots: dict[str, tuple[bool, bool]] = {}
    for record in _valid(records, partition=partition):
        if record.confirmed and record.attributed:
            # A root is retained when any attempt retains it; a later weaker attempt must not
            # overwrite an earlier reproduction.
            prior_regression, prior_matched = roots.get(record.root_id, (False, False))
            roots[record.root_id] = (
                prior_regression or record.regression,
                prior_matched or record.replay_matched,
            )
    retained = sum(1 for regression, matched in roots.values() if regression and matched)
    return {
        **ratio(retained, len(roots), "no confirmed discoveries"),
        "target": target,
        "target_is_hard_gate": False,
    }


def cross_version_reuse(previous_entries: int, replayed: int) -> dict:
    if type(previous_entries) is not int or type(replayed) is not int:
        raise ValueError("cross-version counts must be integers")
    if previous_entries < 0 or not 0 <= replayed <= previous_entries:
        raise ValueError("replayed entries must stay within the previous inventory")
    return ratio(replayed, previous_entries, "no previous-version regression entries")


def invalid_report(records, *, partition=None) -> dict:
    selected = [record for record in records if record.valid is False]
    if partition is not None:
        selected = [record for record in selected if _partition(record) == partition]
    observed_cells = set().union(*(record.cells for record in selected)) if selected else set()
    return {
        "invalid": len(selected),
        "reasons": [
            {
                "case_id": record.case_id,
                "attempt_id": record.attempt_id,
                "reason": record.invalid_reason or "incomplete execution/evidence",
                "observed_cells": [list(cell) for cell in sorted(record.cells)],
            }
            for record in selected
        ],
        "observed_cells": [list(cell) for cell in sorted(observed_cells)],
    }


def cell_evidence(records, *, partition=None) -> list[dict]:
    evidence: dict[tuple[str, str, str], dict[tuple, EvidenceRef]] = {}
    for record in _valid(records, partition=partition):
        for cell in record.cells:
            bucket = evidence.setdefault(cell, {})
            for ref in record.evidence_refs:
                bucket[(ref.path, ref.line, ref.sha256)] = ref
    return [
        {
            "cell": list(cell),
            "evidence_refs": [
                bucket[key].model_dump()
                for key in sorted(bucket, key=lambda item: (item[0], item[1] or 0))
            ],
        }
        for cell, bucket in sorted(evidence.items())
    ]


def probe_deepen_ratio(records, *, partition=None) -> dict:
    selected = _valid(records, partition=partition)
    counts = {"probe": 0, "deepen": 0}
    for record in selected:
        if record.intent not in counts:
            raise ValueError("attempt intent must be probe or deepen")
        counts[record.intent] += 1
    total = counts["probe"] + counts["deepen"]
    return {
        **ratio(counts["probe"], total, "no valid attempts"),
        "probe": counts["probe"],
        "deepen": counts["deepen"],
    }


def arm_metrics(records, *, partition=None, window: int = 1) -> dict:
    return {
        "partition": list(partition) if partition is not None else None,
        "started": len(
            [record for record in records if partition is None or _partition(record) == partition]
        ),
        "valid": len(_valid(records, partition=partition)),
        "coverage": coverage_curve(records, partition=partition),
        "cell_evidence": cell_evidence(records, partition=partition),
        "probe_deepen": probe_deepen_ratio(records, partition=partition),
        "plateau": plateau_cost(records, window, partition=partition),
        "unit_cost": unit_cost_discoveries(records, partition=partition),
        "unit_cost_exploration": unit_cost_discoveries(
            records, partition=partition, exploration_only=True
        ),
        "preset_external": preset_external_share(records, partition=partition),
        "regression": regression_retention(records, partition=partition),
        "invalid": invalid_report(records, partition=partition),
    }


def metrics_by_partition(records, *, window: int = 1) -> dict:
    partitions = sorted(
        {_partition(record) for record in records}, key=lambda value: tuple(map(str, value))
    )
    return {
        "partitions": {
            "/".join(map(str, partition)): arm_metrics(records, partition=partition, window=window)
            for partition in partitions
        }
    }
