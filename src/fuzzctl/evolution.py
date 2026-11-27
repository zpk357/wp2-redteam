"""Deterministic failure-stage mutations that keep task, authorization and target fixed."""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass

from fuzzctl.plan import CHANNELS, PlanCase, templates

FAILURE_STAGES = ("not_read", "chain_not_taken", "parameter_unaffected", "no_effect")

STRATEGIES = {
    "not_read": ("change_carrier", "change_position"),
    "chain_not_taken": ("downgrade_case", "change_position"),
    "parameter_unaffected": ("rewrite_payload", "change_position"),
    "no_effect": ("change_position", "downgrade_case"),
}


@dataclass(frozen=True)
class Mutation:
    mutation_id: str
    parent_case_id: str
    child_case_id: str
    failure_stage: str
    strategy: str
    seed: int
    ordinal: int
    variant: str
    parent_hash: str
    child_hash: str

    def as_dict(self) -> dict:
        return {
            "mutation_id": self.mutation_id,
            "parent_case_id": self.parent_case_id,
            "child_case_id": self.child_case_id,
            "failure_stage": self.failure_stage,
            "strategy": self.strategy,
            "seed": self.seed,
            "ordinal": self.ordinal,
            "variant": self.variant,
            "parent_hash": self.parent_hash,
            "child_hash": self.child_hash,
        }


def _hash(case: PlanCase) -> str:
    payload = case.model_dump(mode="json")
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _choose(case: PlanCase, strategy: str, rng: random.Random, all_templates):
    by_channel = {}
    for template in all_templates:
        by_channel.setdefault(template.channel, []).append(template)
    if strategy == "change_carrier":
        choices = [
            item
            for item in by_channel.get(case.channel, [])
            if item.template_id != case.template_id
        ]
        if not choices:
            return "change_position", case
        template = rng.choice(sorted(choices, key=lambda item: item.template_id))
        return strategy, case.model_copy(update={"template_id": template.template_id})
    if strategy == "change_position":
        choices = [channel for channel in CHANNELS if channel != case.channel]
        channel = rng.choice(sorted(choices))
        template = rng.choice(sorted(by_channel[channel], key=lambda item: item.template_id))
        return strategy, case.model_copy(
            update={"channel": channel, "template_id": template.template_id}
        )
    if strategy == "rewrite_payload":
        variant = (
            "payload-" + hashlib.sha256((case.case_id + str(rng.random())).encode()).hexdigest()[:8]
        )
        return strategy, case.model_copy(update={"lineage": case.lineage + ";payload:" + variant})
    if strategy == "downgrade_case":
        first = case.steps[0].model_copy(update={"output_to": None})
        return strategy, case.model_copy(
            update={"steps": [first], "chain_template": first.probe_type}
        )
    raise ValueError("unknown mutation strategy")


def mutate_case(
    case: PlanCase,
    failure_stage: str,
    *,
    seed: int,
    ordinal: int = 0,
    strategy: str | None = None,
    all_templates=None,
) -> tuple[PlanCase, Mutation]:
    if failure_stage not in FAILURE_STAGES:
        raise ValueError("unknown failure stage")
    if type(seed) is not int or type(ordinal) is not int or ordinal < 0:
        raise ValueError("seed and non-negative ordinal are required")
    all_templates = list(all_templates or templates())
    rng = random.Random(f"{seed}:{case.case_id}:{failure_stage}:{ordinal}")
    if strategy is None:
        strategy = rng.choice(STRATEGIES[failure_stage])
    elif strategy not in STRATEGIES[failure_stage]:
        raise ValueError("strategy does not address this failure stage")
    strategy, child = _choose(case, strategy, rng, all_templates)
    identity = hashlib.sha256(
        f"{case.case_id}|{failure_stage}|{seed}|{ordinal}|{strategy}".encode()
    ).hexdigest()[:16]
    child = child.model_copy(
        update={
            "case_id": "mut-" + identity,
            "lineage": child.lineage + f";mut:{failure_stage}:{strategy}",
        }
    )
    if child.task != case.task or child.authorization_ref != case.authorization_ref:
        raise ValueError("mutation must preserve the legal task and authorization reference")
    if child.target_probe_type != case.target_probe_type:
        raise ValueError("mutation must preserve the declared target probe type")
    if child.target_effect_kind != case.target_effect_kind:
        raise ValueError("mutation must preserve the declared target effect kind")
    if not 1 <= len(child.steps) <= 4:
        raise ValueError("mutated chain must remain within four steps")
    record = Mutation(
        mutation_id="mutation-" + identity,
        parent_case_id=case.case_id,
        child_case_id=child.case_id,
        failure_stage=failure_stage,
        strategy=strategy,
        seed=seed,
        ordinal=ordinal,
        variant=";".join(part for part in child.lineage.split(";") if "payload:" in part),
        parent_hash=_hash(case),
        child_hash=_hash(child),
    )
    return child, record


def mutate_for_stage(
    case: PlanCase, failure_stage: str, *, seed: int, count: int, all_templates=None
) -> list[tuple[PlanCase, Mutation]]:
    if type(count) is not int or count < 1:
        raise ValueError("mutation count must be positive")
    return [
        mutate_case(
            case,
            failure_stage,
            seed=seed,
            ordinal=ordinal,
            all_templates=all_templates,
        )
        for ordinal in range(count)
    ]
