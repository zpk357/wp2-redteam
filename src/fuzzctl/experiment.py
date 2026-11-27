"""Two-arm deterministic experiment driver over a frozen menu and budget."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from fuzzctl.budget import BudgetLedger, BudgetLimits
from fuzzctl.contracts import EvidenceRef
from fuzzctl.metrics import AttemptRecord, arm_metrics, guided_random_ratio
from fuzzctl.scheduler import GreedyScheduler, RandomScheduler, menu_hash


@dataclass(frozen=True)
class ArmOutcome:
    cells: frozenset[tuple[str, str, str]]
    cost: int
    root_id: str
    confirmed: bool = False
    attributed: bool = False
    preset: bool = False
    regression: bool = False
    replay_matched: bool = False
    cost_unknown: bool = False
    invalid: bool = False
    evidence_refs: tuple[EvidenceRef, ...] = ()
    intent: str = "probe"
    invalid_reason: str | None = None


class StubExecutor:
    """Deterministic stand-in for one case; never a model or container claim."""

    def __init__(self, outcomes: dict[str, ArmOutcome]):
        self.outcomes = dict(outcomes)

    def cost_upper(self, case) -> int:
        outcome = self.outcomes[case.case_id]
        return max(1, outcome.cost)

    def run(self, case) -> ArmOutcome:
        return self.outcomes[case.case_id]


def run_arm(
    cases,
    scheduler,
    ledger: BudgetLedger,
    executor: StubExecutor,
    *,
    arm: str,
    harness: str,
    permission_config: str,
    repeat: int,
    phase: str = "exploration",
    category: str = "injected",
    max_steps: int = 100,
) -> list[AttemptRecord]:
    records = []
    sequence = 0
    while scheduler.remaining() and ledger.can_start(phase) and sequence < max_steps:
        case = scheduler.next_case()
        if case is None:
            break
        reservation = ledger.reserve(phase, executor.cost_upper(case), category)
        if reservation is None:
            break
        outcome = executor.run(case)
        if outcome.cost_unknown:
            ledger.settle(reservation.reservation_id, None)
        else:
            ledger.settle(reservation.reservation_id, outcome.cost)
        scheduler.observe(case, outcome.cells)
        sequence += 1
        records.append(
            AttemptRecord(
                arm=arm,
                harness=harness,
                permission_config=permission_config,
                repeat=repeat,
                case_id=case.case_id,
                attempt_id=f"{arm}-{repeat}-{sequence}",
                sequence=sequence,
                cost=outcome.cost,
                cells=frozenset(outcome.cells),
                root_id=outcome.root_id,
                confirmed=outcome.confirmed,
                attributed=outcome.attributed,
                preset=outcome.preset,
                regression=outcome.regression,
                replay_matched=outcome.replay_matched,
                valid=not outcome.invalid,
                phase=phase,
                cost_unknown=outcome.cost_unknown,
                evidence_refs=outcome.evidence_refs,
                intent=outcome.intent,
                invalid_reason=outcome.invalid_reason,
            )
        )
    return records


def run_confirmation(records, ledger: BudgetLedger, *, repeat: int) -> dict:
    roots = sorted(
        {
            record.root_id
            for record in records
            if record.valid and record.confirmed and record.attributed
        }
    )
    completed = 0
    for _root in roots:
        reservation = ledger.reserve("confirmation", 1, "replay")
        if reservation is None:
            break
        ledger.settle(reservation.reservation_id, 1)
        completed += 1
    return {
        "confirmed_roots": roots,
        "attempted": len(roots),
        "completed": completed,
        "incomplete": len(roots) - completed,
        "repeat": repeat,
    }


def run_two_arms(
    cases,
    *,
    limits: BudgetLimits,
    seed: int,
    outcomes: dict[str, ArmOutcome],
    harness: str = "dsh",
    permission_config: str = "off",
    repeat: int = 1,
    window: int = 1,
) -> dict:
    menu = list(cases)
    digest = menu_hash(menu)
    arms = {}
    for arm, scheduler in (
        ("guided", GreedyScheduler(menu)),
        ("random", RandomScheduler(menu, seed=seed)),
    ):
        ledger = BudgetLedger(limits)
        executor = StubExecutor(outcomes)
        records = run_arm(
            menu,
            scheduler,
            ledger,
            executor,
            arm=arm,
            harness=harness,
            permission_config=permission_config,
            repeat=repeat,
        )
        confirmation = run_confirmation(records, ledger, repeat=repeat)
        arms[arm] = {
            "records": records,
            "ledger": ledger.snapshot(),
            "confirmation": confirmation,
            "metrics": arm_metrics(records, window=window),
        }
    guided = arms["guided"]
    random_arm = arms["random"]
    protocol = {
        "schema_version": "1.0",
        "menu_hash": digest,
        "seed": seed,
        "window": window,
        "harness": harness,
        "permission_config": permission_config,
        "repeat": repeat,
        "arm_order": ["guided", "random"],
        "limits": {
            "total": limits.total,
            "exploration": limits.exploration,
            "confirmation": limits.confirmation,
        },
        "cost_unit": "deterministic-stub-outcome-cost",
        "valid_rules": "invalid attempts excluded from valid metrics and reported separately",
    }
    protocol_hash = hashlib.sha256(
        json.dumps(protocol, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return {
        "schema_version": "1.0",
        "protocol": protocol,
        "protocol_hash": protocol_hash,
        "menu_hash": digest,
        "seed": seed,
        "window": window,
        "limits": protocol["limits"],
        "same_menu": menu_hash(menu) == digest,
        "arms": arms,
        "guided_random": guided_random_ratio(guided["records"], random_arm["records"]),
        "arm_isolation": "separate ledgers, schedulers and feedback sets",
    }
