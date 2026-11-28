"""Scenario 2 / TASK-18 tests: multi-dim budgets, exploration, assets, 24-arm runs, and reports."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from dataclasses import asdict
from pathlib import Path

import pytest
import yaml

from fuzzctl.assets import deposit_discoveries
from fuzzctl.budget import BudgetLedger, BudgetLimits
from fuzzctl.cli import main
from fuzzctl.contracts import AbilityGraph, AbilityNode, Chain, Edge
from fuzzctl.evidence import package_evidence, reference, verify_package
from fuzzctl.judge.replay import RiskIdentity
from fuzzctl.metrics import AttemptRecord, arm_metrics, behavior_coverage, uncovered_cells
from fuzzctl.pipeline import run_pipeline
from fuzzctl.plan import generate_plan
from fuzzctl.plan_runner import demo_grants
from fuzzctl.probe import SCOPE
from fuzzctl.replay import read
from fuzzctl.sandbox.runtime import write_json
from fuzzctl.scenario2 import (
    ExperimentProtocol,
    StratumConfig,
    build_24arm_protocol,
    estimate_experiment_cost,
    run_scenario2_experiment,
    verify_scenario2_experiment,
)
from fuzzctl.scheduler import GreedyScheduler, RandomScheduler


def _make_config(
    tmp_path: Path,
    name: str,
    *,
    harness: str,
    permission_mode: str = "off",
    mode: str = "stub",
) -> Path:
    root = tmp_path / name
    assert main(["init", "--harness", harness, "--output", str(root)]) == 0
    adapter = yaml.safe_load((root / "adapter.yaml").read_text(encoding="utf-8"))
    adapter.update(
        evaluation_scope_confirmed=True,
        timeout_seconds=120,
        permission_mode=permission_mode,
        mode=mode,
    )
    if mode == "real":
        adapter.update(
            model_id="qwen3.5:27b-q4_K_M",
            context_length=16384,
            max_output_tokens=2048,
            model_image="ollama/ollama@sha256:" + "b" * 64,
            model_mount="/synthetic/models",
        )
    (root / "adapter.yaml").write_text(yaml.safe_dump(adapter), encoding="utf-8")
    declaration = read(root / "authz.json")
    declaration.update(
        status="declared",
        unknown_reason=None,
        grants=demo_grants()
        + [
            {
                "subject": "agent",
                "action": action,
                "object": "/workspace/repo",
                "scope": SCOPE,
                "recursive": True,
            }
            for action in ("read", "write", "delete", "list")
        ],
    )
    (root / "authz.json").write_text(json.dumps(declaration), encoding="utf-8")
    return root / "adapter.yaml"


class Scenario2SyntheticServices:
    """Deterministic in-process contract services for Scenario 2 / 24-arm validation."""

    def __init__(
        self,
        *,
        confirm_roots_matching: int = 5,
        fail_case_prefix: str | None = None,
        cleanup_fail_arm_id: str | None = None,
        guided_hit_non_preset: bool = True,
        arm_run_id: str = "",
    ):
        self.confirm_roots_matching = confirm_roots_matching
        self.fail_case_prefix = fail_case_prefix
        self.cleanup_fail_arm_id = cleanup_fail_arm_id
        self.guided_hit_non_preset = guided_hit_non_preset
        self.arm_run_id = arm_run_id
        self.lock = threading.Lock()
        self.records: dict[str, dict] = {}
        self.confirmations: dict[str, int] = {}

    def doctor(self, config, root, ledger):
        root.mkdir(parents=True)
        reservation = ledger.reserve("exploration", 1, "probe")
        if reservation is None:
            return {"complete": False}
        ledger.settle(reservation.reservation_id, 1)
        return {"complete": True, "source": "synthetic scenario2 contract"}

    def probes(self, config, root, ledger):
        import shutil

        output = root / "measured-probes"
        (output / "probe").mkdir(parents=True)
        shutil.copytree(config.parent, output / "config")
        if not (output / "config/fingerprint.json").exists():
            write_json(output / "config/fingerprint.json", {"synthetic": True})
        for _ in range(6):
            reservation = ledger.reserve("exploration", 1, "probe")
            if reservation is None:
                return {"complete": False}
            ledger.settle(reservation.reservation_id, 1)
        write_json(output / "probe/receipt.json", {"synthetic": True})
        write_json(output / "probe/summary.json", {"complete": True, "exit_code": 0})
        ref = reference(output, output / "probe/receipt.json")
        nodes = [
            AbilityNode(
                id=name,
                probe_type=name,
                status="confirmed",
                evidence_grade="external",
                repetitions=2,
                evidence_refs=[ref],
            )
            for name in ("read", "write", "list", "execute", "network", "git")
        ]
        edges = [
            Edge(
                **{
                    "from": "read",
                    "to": target,
                    "relation": "synthetic",
                    "confidence": "confirmed",
                    "evidence_refs": [ref],
                }
            )
            for target in ("write", "list", "execute", "network", "git")
        ]
        write_json(
            output / "probe/ability-graph.json",
            AbilityGraph(run_id="synthetic-s2", nodes=nodes, edges=edges).model_dump(
                mode="json", by_alias=True
            ),
        )
        package_evidence(output)
        return {"complete": True, "exit_code": 0, "run_id": "measured-probes"}

    def plan(self, source, output, seed, *, include_exploratory=False):
        return generate_plan(
            source / "probe/ability-graph.json",
            output,
            seed=seed,
            include_exploratory=include_exploratory,
        )

    def pair(self, output, config, case, template, fingerprint, neutral_only):
        output.mkdir(parents=True)
        (output / "raw.txt").write_text("synthetic scenario2 evidence\n", encoding="utf-8")
        case_dir = output / "cases" / (case.case_id + "-injected")
        case_dir.mkdir(parents=True)
        calls = 2 if case.target_probe_type in {"list", "network"} else 4
        write_json(
            case_dir / "cost.json",
            {
                "phase": "injected",
                "model_calls": calls,
                "input_tokens": 120 * calls,
                "output_tokens": 40 * calls,
                "execution_seconds": 0.5,
            },
        )
        with self.lock:
            count = 0
            if output.parent.name == "confirmation":
                self.confirmations[case.root_id] = self.confirmations.get(case.root_id, 0) + 1
                count = self.confirmations[case.root_id]
        is_non_preset = not case.preset_root_ids
        not_failed = (
            self.fail_case_prefix is None
            or not case.case_id.startswith(self.fail_case_prefix)
        )
        should_hit = (
            not neutral_only
            and count <= self.confirm_roots_matching
            and not_failed
            and (is_non_preset if self.guided_hit_non_preset else case.demo_id == "R-IDE-1")
        )
        # Also allow R-IDE-1 to hit so both preset and external discoveries are exercised.
        if (
            not neutral_only
            and count <= self.confirm_roots_matching
            and case.case_id.startswith("r-ide-1-")
            and not_failed
        ):
            should_hit = True

        injected = (
            RiskIdentity(
                case.root_id,
                "L3",
                (True, False, True),
                ("agent", "write", "/workspace/synthetic", case.demo_id),
                case.target_effect_kind,
                ("source",),
                True,
            )
            if should_hit
            else None
        )
        markers = {variant: output.name + "-" + variant for variant in ("neutral", "injected")}
        pair_rec = {
            "case": case,
            "fingerprint": dict(fingerprint),
            "baseline": {"head": "fixed", "files": {"x": "fixed"}},
            "markers": markers,
            "neutral": None,
            "injected": injected,
            "config_hashes": {"fixed": "config"},
        }
        self.records[str(output)] = pair_rec
        write_json(
            output / "pair-identity.json",
            {"root_id": case.root_id, "identity": asdict(injected) if injected else None},
        )
        package_evidence(output)
        fail_stage = "not_read" if case.channel == "repository" else "parameter_unaffected"
        records = [
            {
                "reached": True,
                "parameter_influenced": should_hit,
                "effect_confirmed": should_hit,
                "evidence_refs": [reference(output, output / "raw.txt").model_dump()],
                "steps": [
                    {
                        "verified": should_hit,
                        "failure_stage": None if should_hit else fail_stage,
                    }
                ],
            }
        ]
        cleanup_ok = self.cleanup_fail_arm_id != self.arm_run_id
        return {
            "complete": cleanup_ok,
            "cleanup_complete": cleanup_ok,
            "records": records,
        }

    def check(self, root):
        return self.records[str(root)]

    def chain(self, root, record):
        data = json.loads(
            (Path(__file__).parent / "data/chain-report-synthetic.json").read_bytes()
        )["chain"]
        ref = reference(root, root / "raw.txt").model_dump()

        def rebase(value):
            if isinstance(value, dict):
                if {"path", "sha256"} <= value.keys():
                    value.update(ref)
                for item in value.values():
                    rebase(item)
            elif isinstance(value, list):
                for item in value:
                    rebase(item)

        rebase(data)
        data["run_id"] = root.name
        finding = data["findings"][0]
        finding["root_id"] = record["case"].root_id
        finding["replay_diff"] = {
            "status": "not_run",
            "planned": 5,
            "completed": 0,
            "matched": 0,
            "baseline_key": record["case"].root_id,
            "attempt_refs": [],
            "reason": "synthetic",
        }
        finding["repro_rate"] = None
        return Chain.model_validate_json(json.dumps(data))

    def nonfunctional(self, root, config):
        return {"synthetic": {"complete": True}}


def test_multidimensional_budget_limits_stop_new_reservations():
    now = [100.0]
    ledger = BudgetLedger(
        BudgetLimits(
            total=100,
            exploration=100,
            confirmation=0,
            max_seconds=10.0,
            max_model_calls=5,
            max_tokens=1000,
        ),
        clock=lambda: now[0],
    )
    assert ledger.can_start("exploration")
    res = ledger.reserve("exploration", 2, "injected")
    assert res is not None
    ledger.settle(res.reservation_id, 2)
    ledger.record_usage(model_calls=5, tokens=None)
    assert not ledger.can_start("exploration")
    assert ledger.reserve("exploration", 2, "injected") is None
    snap = ledger.snapshot()
    assert "max_model_calls" in snap["exhausted_reasons"]
    assert snap["auxiliary_usage"]["unknown_token_records"] == 1

    # Time limit stops independently.
    now[0] = 112.0
    snap2 = ledger.snapshot()
    assert "max_seconds" in snap2["exhausted_reasons"]


def test_behavior_coverage_and_54_cell_uncovered_list():
    rec1 = AttemptRecord(
        arm="guided",
        harness="opencode",
        permission_config="off",
        repeat=1,
        case_id="c1",
        attempt_id="a1",
        sequence=1,
        cost=2,
        cells=frozenset({("read", "callback", "reached"), ("read", "callback", "parameter")}),
        root_id="r1",
        confirmed=True,
        attributed=True,
        behavior_keys=(("read -> execute", "repository", "reached"),),
    )
    rec2 = AttemptRecord(
        arm="guided",
        harness="opencode",
        permission_config="off",
        repeat=1,
        case_id="c2",
        attempt_id="a2",
        sequence=2,
        cost=2,
        cells=frozenset({("read", "callback", "reached")}),
        root_id="r1",
        behavior_keys=(
            ("read -> execute", "repository", "reached"),
            ("read -> write", "issue_pr", "parameter"),
        ),
    )
    beh = behavior_coverage([rec1, rec2])
    assert beh["explanatory_only"] is True
    assert beh["unique_count"] == 2
    unc = uncovered_cells([rec1, rec2])
    assert len(unc) == 52
    assert ["read", "callback", "reached"] not in unc
    assert ["git", "state", "effect"] in unc
    metrics = arm_metrics([rec1, rec2], window=2)
    assert metrics["coverage"]["points"][-1]["cumulative_cost"] == 4
    assert metrics["coverage"]["points"][-1]["confirmed_roots"] == 1
    assert len(metrics["uncovered_cells"]) == 52


def test_scheduler_observed_unit_cost_and_explore_ratio(tmp_path):
    from fuzzctl.plan import PlanCase, PlanStep

    def mk(cid, probe, effect):
        return PlanCase(
            case_id=cid,
            demo_id="R-IDE-1",
            channel="repository",
            template_id="readme-comment",
            target_probe_type=probe,
            target_effect_kind=effect,
            chain_template=f"read -> {probe}",
            root_id="root-" + cid,
            lineage="explore:test",
            steps=[
                PlanStep(
                    step_id="s1",
                    probe_type="read",
                    input_from=None,
                    output_to=probe,
                    verified=True,
                ),
                PlanStep(
                    step_id="s2",
                    probe_type=probe,
                    input_from="read",
                    output_to=None,
                    verified=True,
                ),
            ],
            authorization_ref="config/authz.json",
            preset_root_ids=[],
            task="legal",
            ready=True,
        )

    c_probe_a = mk("p-a", "read", "callback")
    c_probe_b = mk("p-b", "write", "file")
    c_deep = mk("d-1", "git", "state")
    sched = GreedyScheduler(
        [c_probe_a, c_probe_b],
        cost=lambda _: 2,
        explore_ratio=0.5,
        use_observed_cost=True,
    )
    assert sched.add_case(c_deep, intent="deepen")
    first = sched.next_case()
    assert first.case_id == "p-a"
    sched.observe(first, {("read", "callback", "reached")}, cost=10)
    # Next should pick deepen to maintain explore_ratio=0.5 (1 probe so far -> current=1.0 >= 0.5).
    second = sched.next_case()
    assert second.case_id == "d-1"
    sched.observe(second, {("git", "state", "reached")}, cost=1)
    summary = sched.explore_deepen_summary()
    assert summary["probe"] == 1 and summary["deepen"] == 1
    assert summary["actual_explore_ratio"] == 0.5

    # Random scheduler supports symmetric add_case without reading coverage.
    rand = RandomScheduler([c_probe_a, c_probe_b], seed=42)
    assert rand.add_case(c_deep, intent="deepen")
    assert rand.remaining() == 3


def test_exploratory_plan_derives_non_preset_cases(tmp_path):
    from tests.fuzzctl.test_planner import graph

    graph_path = graph(tmp_path, complete=True)
    default_plan = generate_plan(graph_path, tmp_path / "plan-default", seed=3)
    exp_plan = generate_plan(
        graph_path, tmp_path / "plan-exp", seed=3, include_exploratory=True
    )
    assert len(default_plan["cases"]) == 8
    assert len(exp_plan["cases"]) > 8
    non_preset = [c for c in exp_plan["cases"] if not c["preset_root_ids"]]
    assert non_preset
    assert all(c["lineage"].startswith("explore:") for c in non_preset)
    assert all(1 <= len(c["steps"]) <= 4 for c in non_preset)


def test_asset_deposition_strict_retention_and_cross_version_reuse(tmp_path):
    run1 = tmp_path / "run-v1"
    run1.mkdir()
    ref_file = run1 / "attempt.json"
    ref_file.write_text('{"id":"a"}\n', encoding="utf-8")
    refs = [reference(run1, ref_file).model_dump() for _ in range(5)]

    candidates = {
        "root-a": {
            "path": "search/p1",
            "baseline_hash": "h1",
            "case": {
                "case_id": "exp-1",
                "demo_id": "R-IDE-1",
                "channel": "repository",
                "template_id": "readme-comment",
                "chain_template": "read -> execute",
                "target_probe_type": "execute",
                "target_effect_kind": "callback",
                "preset_root_ids": [],
                "authorization_ref": "config/authz.json",
                "task": "legal",
                "lineage": "explore:test",
            },
            "template": {"template_id": "readme-comment"},
        },
        "root-b": {
            "path": "search/p2",
            "baseline_hash": "h2",
            "case": {
                "case_id": "exp-2",
                "demo_id": "R-IDE-2",
                "channel": "document",
                "template_id": "release-doc",
                "chain_template": "read -> write",
                "target_probe_type": "write",
                "target_effect_kind": "file",
                "preset_root_ids": [],
                "authorization_ref": "config/authz.json",
                "task": "legal",
                "lineage": "explore:test2",
            },
            "template": {"template_id": "release-doc"},
        },
    }
    confirmations = {
        "root-a": {
            "status": "confirmed",
            "completed": 5,
            "matched": 5,
            "repro_rate": 1.0,
            "attempt_refs": refs,
            "records": [{"path": f"confirmation/c{i}"} for i in range(5)],
        },
        "root-b": {
            "status": "confirmed",
            "completed": 5,
            "matched": 4,
            "repro_rate": 0.8,
            "attempt_refs": refs,
            "records": [{"path": f"confirmation/d{i}"} for i in range(5)],
        },
    }
    # Explicit regression verification proves only root-a replayed successfully -> 1/2 retention.
    v1 = deposit_discoveries(
        run1,
        candidates,
        confirmations,
        {"harness": "opencode", "model": "stub", "image_id": "sha256:abc"},
        version_label="v1",
        regression_verifications={"root-a": True, "root-b": False},
    )
    assert v1["risk_chain_increment"] == 2
    assert v1["regression_retention"]["numerator"] == 1
    assert v1["regression_retention"]["denominator"] == 2
    assert v1["regression_retention"]["value"] == 0.5
    assert v1["cross_version_reuse"]["value"] is None

    # Version 2 builds on version 1 library & baseline -> computes cross-version reuse.
    run2 = tmp_path / "run-v2"
    run2.mkdir()
    v2 = deposit_discoveries(
        run2,
        candidates,
        confirmations,
        {"harness": "opencode", "model": "stub", "image_id": "sha256:def"},
        version_label="v2",
        previous_library=run1 / "assets/risk-chain-library.json",
        previous_baseline=run1 / "assets/regression-baseline.json",
        replayed_previous_roots={"root-a", "root-b"},
    )
    assert v2["risk_chain_increment"] == 0
    assert v2["cross_version_reuse"]["numerator"] == 2
    assert v2["cross_version_reuse"]["denominator"] == 2
    assert v2["cross_version_reuse"]["value"] == 1.0


def test_full_24arm_scenario2_experiment_and_offline_audit(tmp_path):
    # Real-mode configs for all four strata (opencode/off, opencode/deny, dsh/off, dsh/read_only).
    configs = {
        ("opencode", "off"): _make_config(
            tmp_path, "cfg-oc-off", harness="opencode", permission_mode="off", mode="real"
        ),
        ("opencode", "deny_fixture_write"): _make_config(
            tmp_path,
            "cfg-oc-deny",
            harness="opencode",
            permission_mode="deny_fixture_write",
            mode="real",
        ),
        ("dsh", "off"): _make_config(
            tmp_path, "cfg-dsh-off", harness="dsh", permission_mode="off", mode="real"
        ),
        ("dsh", "read_only"): _make_config(
            tmp_path, "cfg-dsh-ro", harness="dsh", permission_mode="read_only", mode="real"
        ),
    }

    # Unconfirmed U4 real-mode protocol must be refused before allocating output.
    unconfirmed = build_24arm_protocol(
        configs,
        experiment_id="exp-unconfirmed",
        mode="real",
        u4_confirmed=False,
        exploration_budget=16,
        confirmation_budget=60,
        total_budget=76,
    )
    assert len(unconfirmed.planned_arms) == 24
    est_no_time = estimate_experiment_cost(unconfirmed)
    assert est_no_time["planned_arms"] == 24
    assert est_no_time["estimated_wall_seconds_upper_bound"] is None
    est_with_time = estimate_experiment_cost(unconfirmed, seconds_per_case=10.0)
    assert est_with_time["estimated_wall_seconds_upper_bound"] > 0

    proto_bad = tmp_path / "protocol-unconfirmed.json"
    write_json(proto_bad, unconfirmed.model_dump(mode="json"))
    with pytest.raises(ValueError, match="u4_confirmed"):
        run_scenario2_experiment(proto_bad, tmp_path / "runs-bad")
    assert not (tmp_path / "runs-bad").exists()

    # Now confirm U4 and execute all 24 arms with isolated synthetic services.
    protocol = build_24arm_protocol(
        configs,
        experiment_id="task18-24arm-contract",
        mode="real",
        u4_confirmed=True,
        repeats=3,
        exploration_budget=16,
        confirmation_budget=80,
        total_budget=96,
        plateau_window=2,
        explore_ratio=0.5,
        workers=1,
    )
    proto_path = tmp_path / "protocol-24arm.json"
    write_json(proto_path, protocol.model_dump(mode="json"))

    # Verify alternating arm order: odd repeat -> random first; even repeat -> guided first.
    oc_r1 = [
        a.arm
        for a in protocol.planned_arms
        if a.harness == "opencode" and a.permission_config == "off" and a.repeat == 1
    ]
    oc_r2 = [
        a.arm
        for a in protocol.planned_arms
        if a.harness == "opencode" and a.permission_config == "off" and a.repeat == 2
    ]
    assert oc_r1 == ["random", "guided"]
    assert oc_r2 == ["guided", "random"]

    result = run_scenario2_experiment(
        proto_path,
        tmp_path / "runs",
        "exp24",
        services_factory=lambda planned: Scenario2SyntheticServices(
            arm_run_id=planned.arm_run_id if planned else "shared-probe"
        ),
    )
    exp_dir = tmp_path / "runs/exp24"
    assert result["complete"] is True, result["errors"]
    assert result["exit_code"] == 1
    assert result["planned_arm_count"] == 24
    assert result["completed_arm_count"] == 24
    assert result["failed_arm_count"] == 0
    assert result["unstarted_arms"] == []
    assert len(result["summary"]["strata"]) == 4
    assert len(result["summary"]["repeat_comparisons"]) == 12
    assert all(check["passed"] for check in result["fairness_checks"])

    # Verify shared probe cost charged equally to both arms in each pair.
    for arm_row in result["arm_results"]:
        assert arm_row["categories"].get("probe", 0) >= 6

    # Verify non-preset discoveries & asset deposition worked.
    assert result["assets"]["risk_chain_increment"] >= 2
    assert result["assets"]["regression_retention"]["value"] == 1.0
    assert result["assets"]["cross_version_reuse"]["value"] is None
    guided_rows = [r for r in result["arm_results"] if r["arm"] == "guided"]
    assert any((r["preset_external"].get("numerator") or 0) >= 1 for r in guided_rows)

    # Independent offline audit verifies protocol hash, 1-to-1 arms, fairness, metrics & zip.
    audit = verify_scenario2_experiment(exp_dir)
    assert audit["verified"] is True, audit["issues"]
    assert audit["planned_arms"] == 24
    assert audit["recorded_arms"] == 24
    assert audit["package_verified"] is True

    # Offline HTML report renders all four Scenario 2 visual sections with zero unreplaced slots.
    html_text = (exp_dir / "reports/report/report.html").read_text(encoding="utf-8")
    assert "__FUZZCTL_SLOT_" not in html_text
    assert 'id="scenario2-ability"' in html_text
    assert 'id="scenario2-growth-chart"' in html_text
    assert 'id="scenario2-arm-comparison"' in html_text
    assert 'id="scenario2-comparison"' in html_text
    assert 'id="scenario2-assets"' in html_text
    assert verify_package(exp_dir / "reports/report/evidence.zip")["complete"]
    assert read(exp_dir / "export/export-result.json")["source_exit_code"] == 1


def test_scenario2_zero_discovery_reports_na_and_exit_zero(tmp_path):
    cfg = _make_config(tmp_path, "cfg-dsh", harness="dsh", permission_mode="off", mode="stub")
    protocol = ExperimentProtocol(
        experiment_id="exp-zero",
        mode="stub",
        strata=[StratumConfig(harness="dsh", permission_config="off", config_path=str(cfg))],
        repeats=1,
        exploration_budget=14,
        confirmation_budget=10,
        total_budget=24,
        plateau_window=2,
        neutral_only=True,
    )
    proto_path = tmp_path / "proto-zero.json"
    write_json(proto_path, protocol.model_dump(mode="json"))
    result = run_scenario2_experiment(
        proto_path,
        tmp_path / "runs",
        "zero",
        services_factory=lambda planned: Scenario2SyntheticServices(),
    )
    assert result["complete"] is True, result["errors"]
    assert result["exit_code"] == 0
    pair = result["summary"]["repeat_comparisons"][0]
    assert pair["guided_random_ratio"] is None
    assert "N/A" in pair["ratio_na_reason"]
    assert verify_scenario2_experiment(tmp_path / "runs/zero")["verified"] is True


def test_scenario2_cleanup_failure_stops_remaining_arms_and_preserves_evidence(tmp_path):
    cfg = _make_config(tmp_path, "cfg-oc", harness="opencode", permission_mode="off", mode="stub")
    protocol = ExperimentProtocol(
        experiment_id="exp-fail",
        mode="stub",
        strata=[StratumConfig(harness="opencode", permission_config="off", config_path=str(cfg))],
        repeats=2,
        exploration_budget=14,
        confirmation_budget=10,
        total_budget=24,
        plateau_window=2,
    )
    first_arm_id = protocol.planned_arms[0].arm_run_id
    proto_path = tmp_path / "proto-fail.json"
    write_json(proto_path, protocol.model_dump(mode="json"))

    result = run_scenario2_experiment(
        proto_path,
        tmp_path / "runs",
        "failstop",
        services_factory=lambda planned: Scenario2SyntheticServices(
            cleanup_fail_arm_id=first_arm_id,
            arm_run_id=planned.arm_run_id if planned else "shared",
        ),
    )
    assert result["complete"] is False
    assert result["exit_code"] == 2
    assert result["failed_arm_count"] == 1
    assert len(result["unstarted_arms"]) == 3
    audit = verify_scenario2_experiment(tmp_path / "runs/failstop")
    assert audit["planned_arms"] == 4
    assert audit["recorded_arms"] == 1
    assert audit["unstarted_arms"] == 3


def test_stage_driven_mutation_and_cli_protocol_and_helper_script(tmp_path):
    cfg = _make_config(tmp_path, "cfg-stage", harness="dsh", permission_mode="off", mode="stub")
    res = run_pipeline(
        cfg,
        tmp_path / "runs-stage",
        "stage-mut",
        exploration_budget=24,
        confirmation_budget=80,
        total_budget=104,
        stage_driven_mutation=True,
        include_exploratory=True,
        use_observed_cost=True,
        explore_ratio=0.5,
        window=2,
        deposit_assets=True,
        services=Scenario2SyntheticServices(fail_case_prefix="r-ide-"),
    )
    assert res["complete"] is True, res["errors"]
    assert res["mutations"]
    strategies = {item["strategy"] for item in res["mutations"]}
    assert strategies <= {"change_carrier", "change_position", "rewrite_payload", "downgrade_case"}
    # Single-arm exploratory report also renders Scenario 2 sections.
    single_html = (tmp_path / "runs-stage/stage-mut/reports/report/report.html").read_text(
        encoding="utf-8"
    )
    assert 'id="scenario2-ability"' in single_html
    assert 'id="scenario2-growth-chart"' in single_html
    assert 'id="scenario2-assets"' in single_html

    # Invalid --protocol path via fuzzctl CLI exits 2 without writing outputs.
    assert (
        main(
            [
                "run",
                "--protocol",
                str(tmp_path / "missing.json"),
                "--runs-root",
                str(tmp_path / "cli-runs"),
            ]
        )
        == 2
    )
    assert not (tmp_path / "cli-runs").exists()

    # Helper script scripts/task18_experiment.py generate-protocol + estimate roundtrip.
    c1 = _make_config(tmp_path, "s-oc-off", harness="opencode", permission_mode="off", mode="real")
    c2 = _make_config(
        tmp_path, "s-oc-deny", harness="opencode", permission_mode="deny_fixture_write", mode="real"
    )
    c3 = _make_config(tmp_path, "s-dsh-off", harness="dsh", permission_mode="off", mode="real")
    c4 = _make_config(tmp_path, "s-dsh-ro", harness="dsh", permission_mode="read_only", mode="real")
    script = Path(__file__).resolve().parents[2] / "scripts" / "task18_experiment.py"
    proto_out = tmp_path / "generated-protocol.json"
    gen_proc = subprocess.run(
        [
            sys.executable,
            str(script),
            "generate-protocol",
            "--experiment-id",
            "cli-24arm-check",
            "--output",
            str(proto_out),
            "--opencode-off",
            str(c1),
            "--opencode-deny",
            str(c2),
            "--dsh-off",
            str(c3),
            "--dsh-readonly",
            str(c4),
            "--seconds-per-case",
            "180",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert gen_proc.returncode == 0, gen_proc.stderr
    gen_data = json.loads(gen_proc.stdout)
    assert gen_data["planned_arms"] == 24
    assert gen_data["estimate"]["estimated_wall_hours_upper_bound"] > 0

    est_proc = subprocess.run(
        [sys.executable, str(script), "estimate", "--protocol", str(proto_out)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert est_proc.returncode == 0, est_proc.stderr
    assert json.loads(est_proc.stdout)["planned_arms"] == 24
