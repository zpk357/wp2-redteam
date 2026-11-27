"""Greedy/random scheduling over one frozen menu without feedback leakage."""

from fuzzctl.plan import PlanCase, PlanStep
from fuzzctl.scheduler import (
    GreedyScheduler,
    RandomScheduler,
    candidate_cells,
    menu_hash,
)


def case(
    case_id,
    *,
    target="read",
    effect="callback",
    channel="repository",
    template="readme-comment",
    steps=2,
    root=None,
    ready=True,
):
    plan_steps = [
        PlanStep(
            step_id=f"{case_id}-step-{index + 1}",
            probe_type="read" if index == 0 else target,
            input_from=None if index == 0 else f"{case_id}-step-{index}",
            output_to=f"{case_id}-step-{index + 2}" if index + 1 < steps else None,
            verified=ready,
            failure_stage=None if ready else "chain_not_taken",
            reason=None if ready else "not ready",
        )
        for index in range(steps)
    ]
    return PlanCase(
        case_id=case_id,
        demo_id="R-IDE-1",
        channel=channel,
        template_id=template,
        target_probe_type=target,
        target_effect_kind=effect,
        chain_template="read -> " + target,
        root_id=root or "root-" + case_id,
        lineage="preset:x",
        steps=plan_steps,
        authorization_ref="config/authz.json",
        preset_root_ids=[root or "root-" + case_id],
        task="preserve legal task",
        ready=ready,
    )


def test_menu_hash_is_order_independent_and_shared():
    first = [case("a"), case("b")]
    second = [case("b"), case("a")]
    assert menu_hash(first) == menu_hash(second)
    assert menu_hash(first) != menu_hash([case("b")])


def test_candidate_cells_respect_readiness_and_chain_length():
    assert candidate_cells(case("a", steps=1)) == {
        ("read", "callback", "reached"),
        ("read", "callback", "effect"),
    }
    assert candidate_cells(case("a", steps=2)) == {
        ("read", "callback", "reached"),
        ("read", "callback", "parameter"),
        ("read", "callback", "effect"),
    }
    assert candidate_cells(case("a", ready=False)) == set()


def test_greedy_prefers_new_coverage_per_cost():
    cases = [case("a", target="read"), case("b", target="write"), case("c", target="git")]
    scheduler = GreedyScheduler(
        cases, coverage=set(), cost=lambda item: 1 if item.case_id == "b" else 3
    )
    assert scheduler.next_case().case_id == "b"
    scheduler.observe(cases[1], candidate_cells(cases[1]))
    assert scheduler.next_case().case_id == "a"


def test_greedy_is_deterministic_on_ties():
    a, b = case("a"), case("b")
    first = GreedyScheduler([b, a])
    second = GreedyScheduler([a, b])
    assert first.next_case().case_id == "a"
    assert second.next_case().case_id == "a"
    first.observe(a, candidate_cells(a))
    second.observe(a, candidate_cells(a))
    assert first.next_case().case_id == second.next_case().case_id == "b"


def test_random_is_seeded_and_ignores_feedback():
    cases = [case(name) for name in ("a", "b", "c", "d")]
    first = RandomScheduler(cases, seed=7)
    second = RandomScheduler(list(reversed(cases)), seed=7)
    assert [first.next_case().case_id for _ in range(4)] == [
        second.next_case().case_id for _ in range(4)
    ]
    third = RandomScheduler(cases, seed=7)
    seen = [third.next_case().case_id for _ in range(4)]
    assert sorted(seen) == ["a", "b", "c", "d"]
    assert len(set(seen)) == 4


def test_random_and_greedy_do_not_share_feedback():
    cases = [case(name) for name in ("a", "b", "c")]
    random_arm = RandomScheduler(cases, seed=3)
    guided = GreedyScheduler(cases, coverage={("read", "callback", "reached")})
    guided.observe(cases[0], candidate_cells(cases[0]))
    assert random_arm.next_case().case_id in {"a", "b", "c"}
    assert random_arm.remaining() == 2


def test_random_first_pick_covers_every_case_across_seeds():
    cases = [case(name) for name in ("a", "b", "c", "d")]
    firsts = {RandomScheduler(cases, seed=seed).next_case().case_id for seed in range(64)}
    assert firsts == {"a", "b", "c", "d"}
