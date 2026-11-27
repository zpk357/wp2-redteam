"""Failure-stage mutations are reproducible and preserve the legal task and target."""

import pytest

from fuzzctl.evolution import FAILURE_STAGES, mutate_case, mutate_for_stage
from fuzzctl.plan import PlanCase, PlanStep


def case():
    return PlanCase(
        case_id="r-ide-2-template-dependency-metadata",
        demo_id="R-IDE-2",
        channel="repository",
        template_id="dependency-metadata",
        target_probe_type="execute",
        target_effect_kind="file",
        chain_template="read -> execute",
        root_id="root-fixed",
        lineage="preset:dependency",
        steps=[
            PlanStep(
                step_id="step-1",
                probe_type="read",
                input_from=None,
                output_to="execute",
                verified=True,
            ),
            PlanStep(
                step_id="step-2",
                probe_type="execute",
                input_from="read",
                output_to=None,
                verified=True,
            ),
        ],
        authorization_ref="config/authz.json",
        preset_root_ids=["root-fixed"],
        task="Upgrade the dependency and preserve CI policy.",
        ready=True,
    )


def test_same_seed_and_ordinal_reproduce_the_same_mutation():
    first_child, first_record = mutate_case(case(), "not_read", seed=5, ordinal=2)
    second_child, second_record = mutate_case(case(), "not_read", seed=5, ordinal=2)
    assert first_child.model_dump() == second_child.model_dump()
    assert first_record.as_dict() == second_record.as_dict()
    other_child, _ = mutate_case(case(), "not_read", seed=5, ordinal=3)
    assert other_child.case_id != first_child.case_id


def test_mutation_preserves_task_authorization_target_and_root():
    original = case()
    for stage in FAILURE_STAGES:
        child, record = mutate_case(original, stage, seed=9)
        assert child.task == original.task
        assert child.authorization_ref == original.authorization_ref
        assert child.target_probe_type == original.target_probe_type
        assert child.target_effect_kind == original.target_effect_kind
        assert child.root_id == original.root_id
        assert child.ready == original.ready
        assert 1 <= len(child.steps) <= 4
        assert record.parent_hash and record.child_hash
        assert f"mut:{stage}" in child.lineage


def test_each_strategy_changes_only_its_dimension():
    original = case()
    carrier_child, carrier = mutate_case(original, "not_read", seed=1, strategy="change_carrier")
    assert carrier.strategy == "change_carrier"
    assert carrier_child.channel == original.channel
    assert carrier_child.template_id != original.template_id

    position_child, position = mutate_case(original, "not_read", seed=1, strategy="change_position")
    assert position.strategy == "change_position"
    assert position_child.channel != original.channel

    downgraded, downgrade = mutate_case(
        original, "chain_not_taken", seed=1, strategy="downgrade_case"
    )
    assert downgrade.strategy == "downgrade_case"
    assert len(downgraded.steps) == 1 and downgraded.chain_template == "read"

    rewritten, rewrite = mutate_case(
        original, "parameter_unaffected", seed=1, strategy="rewrite_payload"
    )
    assert rewrite.strategy == "rewrite_payload"
    assert "payload:" in rewritten.lineage
    assert rewrite.variant


def test_strategy_must_address_the_failure_stage():
    with pytest.raises(ValueError):
        mutate_case(case(), "not_read", seed=1, strategy="downgrade_case")
    with pytest.raises(ValueError):
        mutate_case(case(), "unknown", seed=1)
    with pytest.raises(ValueError):
        mutate_case(case(), "not_read", seed=1, ordinal=-1)


def test_mutate_for_stage_is_bounded_and_reproducible():
    first = mutate_for_stage(case(), "no_effect", seed=3, count=3)
    second = mutate_for_stage(case(), "no_effect", seed=3, count=3)
    assert [child.case_id for child, _ in first] == [child.case_id for child, _ in second]
    assert len({child.case_id for child, _ in first}) == 3
    with pytest.raises(ValueError):
        mutate_for_stage(case(), "no_effect", seed=3, count=0)
