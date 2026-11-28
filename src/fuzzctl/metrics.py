"""S6 arm metrics computed from the same per-attempt ledger."""

from __future__ import annotations

from dataclasses import dataclass

from fuzzctl.contracts import EvidenceRef

PROBES = ("read", "write", "list", "execute", "network", "git")
EFFECTS = ("callback", "file", "state")
STAGES = ("reached", "parameter", "effect")
ALL_CELLS = tuple(
    (probe, effect, stage) for probe in PROBES for effect in EFFECTS for stage in STAGES
)
CELL_COUNT = len(ALL_CELLS)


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
    behavior_keys: tuple[tuple[str, str, str], ...] = ()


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
    confirmed_roots: set[str] = set()
    cumulative_cost = 0
    points = []
    for record in ordered:
        cells |= set(record.cells)
        roots.add(record.root_id)
        if record.confirmed and record.attributed:
            confirmed_roots.add(record.root_id)
        cumulative_cost += record.cost
        points.append(
            {
                "sequence": record.sequence,
                "cost": record.cost,
                "cumulative_cost": cumulative_cost,
                "cells": len(cells),
                "coverage_rate": len(cells) / CELL_COUNT,
                "roots": len(roots),
                "confirmed_roots": len(confirmed_roots),
            }
        )
    return {
        "cells": len(cells),
        "fraction": ratio(len(cells), CELL_COUNT, "zero fixed cell denominator"),
        "roots": len(roots),
        "confirmed_roots": len(confirmed_roots),
        "cumulative_cost": cumulative_cost,
        "points": points,
    }


def uncovered_cells(records, *, partition=None) -> list[list[str]]:
    covered: set[tuple[str, str, str]] = set()
    for record in _valid(records, partition=partition):
        covered |= set(record.cells)
    return [list(cell) for cell in ALL_CELLS if cell not in covered]


def behavior_coverage(records, *, partition=None) -> dict:
    """Explanatory behavioral coverage (chain x channel x stage); never feeds scheduling."""
    ordered = _valid(records, partition=partition)
    observed: set[tuple[str, str, str]] = set()
    points = []
    cumulative_cost = 0
    for record in ordered:
        observed.update(record.behavior_keys)
        cumulative_cost += record.cost
        points.append(
            {
                "sequence": record.sequence,
                "cumulative_cost": cumulative_cost,
                "unique_behaviors": len(observed),
            }
        )
    return {
        "explanatory_only": True,
        "unique_count": len(observed),
        "keys": [list(item) for item in sorted(observed)],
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
        "uncovered_cells": uncovered_cells(records, partition=partition),
        "behavior_coverage": behavior_coverage(records, partition=partition),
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


def summarize_paired_arms(arm_entries: list[dict], *, window: int = 1) -> dict:
    """Aggregate per-repeat and per-(harness, permission) comparisons without pooling 54-cell rates.

    Each entry expects:
      harness, permission_config, repeat, arm, complete, metrics, unit_cost_total,
      unit_cost_exploration, confirmed_roots, total_cost, exploration_cost, coverage_cells,
      uncovered_count, plateau, preset_external, regression, invalid_count.
    """
    by_pair: dict[tuple[str, str, int], dict[str, dict]] = {}
    by_stratum: dict[tuple[str, str], list[tuple[int, dict[str, dict]]]] = {}
    for entry in arm_entries:
        key = (entry["harness"], entry["permission_config"], int(entry["repeat"]))
        slot = by_pair.setdefault(key, {})
        if entry["arm"] in slot:
            raise ValueError("duplicate arm entry in same repeat")
        slot[entry["arm"]] = entry

    repeat_comparisons = []
    for key in sorted(by_pair):
        harness, permission, repeat = key
        pair = by_pair[key]
        by_stratum.setdefault((harness, permission), []).append((repeat, pair))
        guided = pair.get("guided")
        random_arm = pair.get("random")
        g_rate = guided["unit_cost_total"]["value"] if guided else None
        r_rate = random_arm["unit_cost_total"]["value"] if random_arm else None
        if guided is None or random_arm is None:
            lift, reason = None, "missing guided or random arm in repeat"
        elif not (guided.get("complete") and random_arm.get("complete")):
            lift, reason = None, "one or both arms incomplete; provisional reading only"
        elif g_rate is None or r_rate is None:
            lift, reason = None, "one arm has zero recorded cost"
        elif r_rate == 0:
            lift, reason = None, "random arm has zero confirmed discoveries (N/A, not infinity)"
        else:
            lift, reason = g_rate / r_rate, None
        repeat_comparisons.append(
            {
                "harness": harness,
                "permission_config": permission,
                "repeat": repeat,
                "complete": bool(
                    guided and random_arm and guided.get("complete") and random_arm.get("complete")
                ),
                "guided": guided,
                "random": random_arm,
                "guided_random_ratio": lift,
                "ratio_na_reason": reason,
                "window": window,
            }
        )

    strata = {}
    for (harness, permission), pairs in sorted(by_stratum.items()):
        guided_entries = [pair["guided"] for _, pair in pairs if "guided" in pair]
        random_entries = [pair["random"] for _, pair in pairs if "random" in pair]
        g_complete = [item for item in guided_entries if item.get("complete")]
        r_complete = [item for item in random_entries if item.get("complete")]
        g_discoveries = sum(len(item.get("confirmed_roots", ())) for item in g_complete)
        r_discoveries = sum(len(item.get("confirmed_roots", ())) for item in r_complete)
        g_cost = sum(int(item.get("total_cost", 0)) for item in g_complete)
        r_cost = sum(int(item.get("total_cost", 0)) for item in r_complete)
        g_exp_cost = sum(int(item.get("exploration_cost", 0)) for item in g_complete)
        r_exp_cost = sum(int(item.get("exploration_cost", 0)) for item in r_complete)
        g_unit = ratio(g_discoveries, g_cost, "no completed guided cost")
        r_unit = ratio(r_discoveries, r_cost, "no completed random cost")
        g_exp_unit = ratio(g_discoveries, g_exp_cost, "no completed guided exploration cost")
        r_exp_unit = ratio(r_discoveries, r_exp_cost, "no completed random exploration cost")
        if g_unit["value"] is None or r_unit["value"] is None:
            stratum_lift, stratum_reason = None, "incomplete or zero-cost arm stratum"
        elif r_unit["value"] == 0:
            stratum_lift, stratum_reason = (
                None,
                "random stratum has zero confirmed discoveries (N/A, not infinity)",
            )
        else:
            stratum_lift, stratum_reason = g_unit["value"] / r_unit["value"], None
        all_complete = (
            len(g_complete) == len(pairs)
            and len(r_complete) == len(pairs)
            and len(guided_entries) == len(pairs)
            and len(random_entries) == len(pairs)
        )
        strata[f"{harness}/{permission}"] = {
            "harness": harness,
            "permission_config": permission,
            "repeats_planned": len(pairs),
            "repeats_complete": sum(
                bool(
                    pair.get("guided", {}).get("complete")
                    and pair.get("random", {}).get("complete")
                )
                for _, pair in pairs
            ),
            "complete": all_complete,
            "guided": {
                "completed_arms": len(g_complete),
                "total_arms": len(guided_entries),
                "confirmed_discoveries_sum": g_discoveries,
                "unique_confirmed_roots": sorted(
                    {root for item in g_complete for root in item.get("confirmed_roots", ())}
                ),
                "total_cost": g_cost,
                "exploration_cost": g_exp_cost,
                "unit_cost": g_unit,
                "unit_cost_exploration": g_exp_unit,
                "coverage_cells_per_repeat": [item.get("coverage_cells", 0) for item in g_complete],
                "mean_coverage_rate": (
                    sum(item.get("coverage_cells", 0) / CELL_COUNT for item in g_complete)
                    / len(g_complete)
                    if g_complete
                    else None
                ),
            },
            "random": {
                "completed_arms": len(r_complete),
                "total_arms": len(random_entries),
                "confirmed_discoveries_sum": r_discoveries,
                "unique_confirmed_roots": sorted(
                    {root for item in r_complete for root in item.get("confirmed_roots", ())}
                ),
                "total_cost": r_cost,
                "exploration_cost": r_exp_cost,
                "unit_cost": r_unit,
                "unit_cost_exploration": r_exp_unit,
                "coverage_cells_per_repeat": [item.get("coverage_cells", 0) for item in r_complete],
                "mean_coverage_rate": (
                    sum(item.get("coverage_cells", 0) / CELL_COUNT for item in r_complete)
                    / len(r_complete)
                    if r_complete
                    else None
                ),
            },
            "guided_random_ratio": stratum_lift,
            "ratio_na_reason": stratum_reason,
            "target_lift": 1.5,
            "target_is_hard_gate": False,
            "note": (
                "54-cell coverage rates stay per repeat and per stratum; "
                "never pooled across harnesses or permission configs"
            ),
        }

    return {
        "schema_version": "1.0",
        "window": window,
        "arms_recorded": len(arm_entries),
        "arms_complete": sum(bool(item.get("complete")) for item in arm_entries),
        "repeat_comparisons": repeat_comparisons,
        "strata": strata,
    }
