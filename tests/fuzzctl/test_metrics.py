"""S6 metrics from the per-attempt ledger: dedupe, N/A and partition boundaries."""

import pytest

from fuzzctl.contracts import EvidenceRef
from fuzzctl.metrics import (
    AttemptRecord,
    arm_metrics,
    cell_evidence,
    coverage_curve,
    cross_version_reuse,
    guided_random_ratio,
    invalid_report,
    metrics_by_partition,
    plateau_cost,
    preset_external_share,
    probe_deepen_ratio,
    regression_retention,
    unit_cost_discoveries,
)

CELL = ("read", "callback", "reached")


def record(
    sequence,
    *,
    cost=1,
    cells=(),
    root="root-1",
    confirmed=False,
    attributed=False,
    preset=False,
    regression=False,
    replay=False,
    valid=True,
    arm="guided",
    phase="exploration",
    cost_unknown=False,
    evidence_refs=(),
    intent="probe",
    partition=("dsh", "off", "guided", 1),
):
    harness, permission, record_arm, repeat = partition
    return AttemptRecord(
        arm=record_arm if arm == "guided" else arm,
        harness=harness,
        permission_config=permission,
        repeat=repeat,
        case_id=f"case-{sequence}",
        attempt_id=f"attempt-{sequence}",
        sequence=sequence,
        cost=cost,
        cells=frozenset(cells),
        root_id=root,
        confirmed=confirmed,
        attributed=attributed,
        preset=preset,
        regression=regression,
        replay_matched=replay,
        valid=valid,
        phase=phase,
        cost_unknown=cost_unknown,
        evidence_refs=tuple(evidence_refs),
        intent=intent,
    )


def test_coverage_deduplicates_cells_and_reports_fixed_denominator():
    records = [
        record(1, cells=(CELL,)),
        record(2, cells=(CELL,)),
        record(3, cells=(("write", "file", "effect"),)),
    ]
    curve = coverage_curve(records)
    assert curve["cells"] == 2
    assert curve["fraction"] == {
        "numerator": 2,
        "denominator": 54,
        "value": 2 / 54,
        "na_reason": None,
    }
    assert [point["cells"] for point in curve["points"]] == [1, 1, 2]


def test_plateau_uses_the_frozen_window():
    records = [
        record(1, cells=(CELL,)),
        record(2, cost=1),
        record(3, cost=1),
        record(4, cost=1),
    ]
    plateau = plateau_cost(records, 2)
    assert plateau["status"] == "observed" and plateau["cost"] == 3
    assert plateau_cost(records[:2], 2)["status"] == "not_observed"
    with pytest.raises(ValueError):
        plateau_cost(records, 0)


def test_unit_cost_counts_confirmed_attributed_roots_once():
    records = [
        record(1, cost=4, confirmed=True, attributed=True, root="root-1"),
        record(2, cost=2, confirmed=True, attributed=True, root="root-1"),
        record(3, cost=1, confirmed=True, attributed=False, root="root-2"),
    ]
    result = unit_cost_discoveries(records)
    assert result["roots"] == ["root-1"]
    assert result["cost"] == 7
    assert result["value"] == 1 / 7
    empty = unit_cost_discoveries([record(1, cost=0)])
    assert empty["value"] is None and empty["na_reason"]


def test_guided_random_ratio_is_na_instead_of_infinity():
    guided = [record(1, cost=1, confirmed=True, attributed=True)]
    random_arm = [record(1, cost=1)]
    result = guided_random_ratio(guided, random_arm)
    assert result["ratio"] is None
    assert "N/A" in result["na_reason"]
    assert result["guided"]["value"] == 1.0
    assert result["random"]["value"] == 0.0


def test_preset_share_and_regression_retention():
    records = [
        record(1, confirmed=True, attributed=True, root="r1", preset=True),
        record(2, confirmed=True, attributed=True, root="r2", regression=True, replay=True),
    ]
    share = preset_external_share(records)
    assert share["numerator"] == 1 and share["denominator"] == 2
    retention = regression_retention(records)
    assert retention["numerator"] == 1 and retention["denominator"] == 2
    assert retention["target"] == 0.8 and retention["target_is_hard_gate"] is False
    assert preset_external_share([])["value"] is None


def test_regression_retention_survives_a_weaker_later_attempt():
    records = [
        record(1, confirmed=True, attributed=True, root="r1", regression=True, replay=True),
        record(2, confirmed=True, attributed=True, root="r1", regression=False, replay=False),
    ]
    retention = regression_retention(records)
    assert retention["numerator"] == 1
    assert retention["denominator"] == 1


def test_cross_version_reuse_boundaries():
    assert cross_version_reuse(0, 0)["value"] is None
    assert cross_version_reuse(2, 1)["value"] == 0.5
    with pytest.raises(ValueError):
        cross_version_reuse(2, 3)


def test_invalid_records_are_excluded_but_disclosed():
    records = [
        record(1, cells=(CELL,)),
        record(2, cells=(("write", "file", "effect"),), valid=False, cost=5),
    ]
    curve = coverage_curve(records)
    assert curve["cells"] == 1
    report = invalid_report(records)
    assert report["invalid"] == 1
    assert report["observed_cells"] == [["write", "file", "effect"]]
    assert unit_cost_discoveries(records)["cost"] == 1


def test_partitions_do_not_merge_arms_or_configurations():
    records = [
        record(1, cells=(CELL,), partition=("dsh", "off", "guided", 1)),
        record(2, cells=(CELL,), partition=("dsh", "read_only", "guided", 1)),
        record(3, cells=(("write", "file", "effect"),), partition=("dsh", "off", "guided", 1)),
    ]
    grouped = metrics_by_partition(records, window=1)["partitions"]
    assert grouped["dsh/off/guided/1"]["coverage"]["cells"] == 2
    assert grouped["dsh/read_only/guided/1"]["coverage"]["cells"] == 1
    assert grouped["dsh/off/guided/1"]["started"] == 2


def test_arm_metrics_reports_unknown_cost_without_zeroing():
    records = [
        record(1, cost=2, cost_unknown=True, confirmed=True, attributed=True),
    ]
    metrics = arm_metrics(records, window=1)
    assert metrics["unit_cost"]["cost"] == 2
    assert metrics["unit_cost"]["cost_unknown_count"] == 1
    assert metrics["coverage"]["cells"] == 0


def test_cell_evidence_and_probe_deepen_ratio_stay_in_partition():
    first = EvidenceRef(path="cases/c1/verdict.json", sha256="0" * 64, line=1)
    second = EvidenceRef(path="cases/c2/verdict.json", sha256="1" * 64, line=2)
    records = [
        record(1, cells=(CELL,), evidence_refs=(first,), intent="probe"),
        record(2, cells=(("write", "file", "effect"),), evidence_refs=(second,), intent="deepen"),
        record(
            3,
            cells=(CELL,),
            evidence_refs=(first,),
            intent="deepen",
            partition=("dsh", "read_only", "guided", 1),
        ),
    ]
    evidence = cell_evidence(records, partition=("dsh", "off", "guided", 1))
    assert [item["cell"] for item in evidence] == [list(CELL), ["write", "file", "effect"]]
    assert evidence[0]["evidence_refs"] == [first.model_dump()]
    ratio = probe_deepen_ratio(records, partition=("dsh", "off", "guided", 1))
    assert ratio["probe"] == 1 and ratio["deepen"] == 1
    assert ratio["value"] == 0.5
    assert probe_deepen_ratio([], partition=("dsh", "off", "guided", 1))["value"] is None
    with pytest.raises(ValueError):
        probe_deepen_ratio([record(9, intent="other")])
