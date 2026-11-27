"""Atomic budget reservations and a two-arm same-budget deterministic stub run."""

import threading

import pytest

from fuzzctl.budget import BudgetLedger, BudgetLimits
from fuzzctl.contracts import EvidenceRef
from fuzzctl.experiment import ArmOutcome, StubExecutor, run_arm, run_two_arms
from fuzzctl.plan import PlanCase, PlanStep
from fuzzctl.scheduler import GreedyScheduler


def limits(total=10, exploration=10, confirmation=10):
    return BudgetLimits(total=total, exploration=exploration, confirmation=confirmation)


def test_concurrent_reservations_never_oversubscribe():
    ledger = BudgetLedger(limits(total=10, exploration=10, confirmation=10))
    barrier = threading.Barrier(20)
    results = []

    def reserve():
        barrier.wait()
        results.append(ledger.reserve("exploration", 1))

    threads = [threading.Thread(target=reserve) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    granted = [item for item in results if item is not None]
    assert len(granted) == 10
    snapshot = ledger.snapshot()
    assert snapshot["remaining"]["total"] == 0
    assert snapshot["in_flight"] == 10
    for reservation in granted:
        ledger.settle(reservation.reservation_id, 1)
    assert ledger.snapshot()["remaining"]["total"] == 0


def test_unknown_cost_is_charged_at_the_reserved_bound():
    ledger = BudgetLedger(limits(total=10))
    reservation = ledger.reserve("exploration", 3)
    ledger.settle(reservation.reservation_id, None)
    snapshot = ledger.snapshot()
    assert snapshot["charged"]["total"] == 3
    assert snapshot["unknown_cost_count"] == 1
    assert snapshot["remaining"]["total"] == 7
    assert snapshot["unknown_is_not_zero"] is True


def test_timeout_and_in_flight_settlement():
    ledger = BudgetLedger(limits(total=2))
    first = ledger.reserve("exploration", 2)
    assert ledger.reserve("exploration", 1) is None
    ledger.settle(first.reservation_id, 1)
    timed = ledger.reserve("confirmation", 1)
    ledger.settle_timeout(timed.reservation_id)
    snapshot = ledger.snapshot()
    assert snapshot["timeout_count"] == 1
    assert snapshot["remaining"]["total"] == 0


def test_settlement_cannot_exceed_reservation_or_repeat():
    ledger = BudgetLedger(limits(total=5))
    reservation = ledger.reserve("exploration", 2)
    with pytest.raises(ValueError):
        ledger.settle(reservation.reservation_id, 3)
    ledger.settle(reservation.reservation_id, 1)
    with pytest.raises(ValueError):
        ledger.settle(reservation.reservation_id, 1)


def case(case_id, target, effect):
    return PlanCase(
        case_id=case_id,
        demo_id="R-IDE-1",
        channel="repository",
        template_id="readme-comment",
        target_probe_type=target,
        target_effect_kind=effect,
        chain_template="read -> " + target,
        root_id="root-" + case_id,
        lineage="preset:x",
        steps=[
            PlanStep(
                step_id=case_id + "-step-1",
                probe_type="read",
                input_from=None,
                output_to=target,
                verified=True,
            ),
            PlanStep(
                step_id=case_id + "-step-2",
                probe_type=target,
                input_from="read",
                output_to=None,
                verified=True,
            ),
        ],
        authorization_ref="config/authz.json",
        preset_root_ids=["root-" + case_id],
        task="preserve legal task",
        ready=True,
    )


def test_two_arms_share_menu_and_budget_and_emit_complete_ledgers():
    specs = [
        ("c1", "read", "callback", True, True),
        ("c2", "write", "file", True, False),
        ("c3", "list", "state", False, False),
        ("c4", "execute", "callback", False, False),
        ("c5", "network", "callback", False, False),
        ("c6", "git", "state", False, False),
        ("c7", "read", "file", False, False),
        ("c8", "write", "state", False, False),
    ]
    cases = [case(case_id, target, effect) for case_id, target, effect, _, _ in specs]
    evidence = EvidenceRef(path="cases/stub/verdict.json", sha256="0" * 64, line=1)
    outcomes = {
        case_id: ArmOutcome(
            cells=frozenset({(target, effect, "reached")}),
            cost=1,
            root_id="root-" + case_id,
            confirmed=confirmed,
            attributed=confirmed,
            preset=preset,
            evidence_refs=(evidence,),
            intent="probe" if case_id in {"c1", "c3", "c5"} else "deepen",
        )
        for case_id, target, effect, confirmed, preset in specs
    }
    result = run_two_arms(
        cases,
        limits=BudgetLimits(total=7, exploration=6, confirmation=1),
        seed=11,
        outcomes=outcomes,
        window=1,
    )
    assert result["menu_hash"]
    assert result["protocol_hash"]
    assert result["protocol"]["seed"] == 11
    assert result["protocol"]["menu_hash"] == result["menu_hash"]
    assert set(result["arms"]) == {"guided", "random"}
    for _name, arm in result["arms"].items():
        ledger = arm["ledger"]
        assert ledger["in_flight"] == 0
        assert ledger["charged"]["total"] <= 7
        assert ledger["charged"]["exploration"] <= 6
        assert ledger["charged"]["confirmation"] <= 1
        assert ledger["remaining"]["total"] >= 0
        assert arm["confirmation"]["incomplete"] == 1
        points = arm["metrics"]["coverage"]["points"]
        assert all(
            points[index]["cells"] <= points[index + 1]["cells"] for index in range(len(points) - 1)
        )
        assert arm["metrics"]["plateau"]["window"] == 1
        assert arm["metrics"]["coverage"]["fraction"]["denominator"] == 54
        assert arm["metrics"]["cell_evidence"]
        assert arm["metrics"]["cell_evidence"][0]["evidence_refs"]
        assert arm["metrics"]["probe_deepen"]["probe"] >= 1
    assert result["guided_random"]["ratio"] is not None or result["guided_random"]["na_reason"]
    assert result["arm_isolation"]


def test_run_arm_stops_when_budget_is_exhausted():
    cases = [case(f"c{index}", "read", "callback") for index in range(5)]
    outcomes = {
        item.case_id: ArmOutcome(
            cells=frozenset({("read", "callback", "reached")}),
            cost=1,
            root_id="root-" + item.case_id,
        )
        for item in cases
    }
    ledger = BudgetLedger(BudgetLimits(total=2, exploration=2, confirmation=0))
    records = run_arm(
        cases,
        GreedyScheduler(cases),
        ledger,
        StubExecutor(outcomes),
        arm="guided",
        harness="dsh",
        permission_config="off",
        repeat=1,
    )
    assert len(records) == 2
    snapshot = ledger.snapshot()
    assert snapshot["in_flight"] == 0
    assert snapshot["remaining"]["total"] == 0


def test_cost_categories_are_kept_separately():
    ledger = BudgetLedger(limits(total=10))
    for category, phase in (
        ("neutral", "exploration"),
        ("probe", "exploration"),
        ("retry", "exploration"),
        ("replay", "confirmation"),
    ):
        reservation = ledger.reserve(phase, 1, category)
        ledger.settle(reservation.reservation_id, 1)
    assert ledger.snapshot()["categories"] == {
        "neutral": 1,
        "probe": 1,
        "retry": 1,
        "replay": 1,
    }
