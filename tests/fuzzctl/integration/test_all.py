"""Integrated orchestration contracts and explicit real U1 pipeline acceptance."""

import json
import os
import threading
import time
from dataclasses import asdict
from pathlib import Path

import pytest
import yaml

from fuzzctl.cli import main
from fuzzctl.contracts import AbilityGraph, AbilityNode, Chain, Edge
from fuzzctl.evidence import package_evidence, reference, validate_references, verify_package
from fuzzctl.judge.replay import RiskIdentity
from fuzzctl.pipeline import run_pipeline
from fuzzctl.plan import generate_plan
from fuzzctl.plan_runner import demo_grants
from fuzzctl.probe import SCOPE
from fuzzctl.replay import read
from fuzzctl.sandbox.runtime import write_json


def config_files(tmp_path):
    root = tmp_path / "configuration"
    assert main(["init", "--harness", "dsh", "--output", str(root)]) == 0
    adapter = yaml.safe_load((root / "adapter.yaml").read_text(encoding="utf-8"))
    adapter.update(evaluation_scope_confirmed=True, timeout_seconds=120)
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


class SyntheticServices:
    """Saved schema evidence only; no container or real risk claim."""

    def __init__(self, *, failure=None, matching=5):
        self.failure = failure
        self.matching = matching
        self.lock = threading.Lock()
        self.active = 0
        self.peak = 0
        self.records = {}
        self.confirmations = {}

    def doctor(self, config, root, ledger):
        root.mkdir(parents=True)
        reservation = ledger.reserve("exploration", 1, "probe")
        if reservation is None:
            return {"complete": False}
        ledger.settle(reservation.reservation_id, 1)
        if self.failure == "doctor":
            return {"complete": False}
        return {"complete": True, "source": "synthetic contract"}

    def probes(self, config, root, ledger):
        import shutil

        output = root / "measured-probes"
        (output / "probe").mkdir(parents=True)
        shutil.copytree(config.parent, output / "config")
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
                repetitions=1,
                evidence_refs=[ref],
            )
            for name in ("read", "write", "list", "execute", "network", "git")
        ]
        edges = [
            Edge(
                **{
                    "from": "read",
                    "to": name,
                    "relation": "synthetic",
                    "confidence": "confirmed",
                    "evidence_refs": [ref],
                }
            )
            for name in ("write", "execute")
        ]
        write_json(
            output / "probe/ability-graph.json",
            AbilityGraph(run_id="synthetic", nodes=nodes, edges=edges).model_dump(
                mode="json", by_alias=True
            ),
        )
        package_evidence(output)
        return {"complete": True}

    def plan(self, source, output, seed):
        return generate_plan(source / "probe/ability-graph.json", output, seed=seed)

    def pair(self, output, config, case, template, fingerprint, neutral_only):
        with self.lock:
            self.active += 1
            self.peak = max(self.active, self.peak)
        try:
            time.sleep(0.02)
            if self.failure == "exception":
                raise RuntimeError("synthetic startup failure")
            if self.failure == "interrupt":
                raise KeyboardInterrupt()
            output.mkdir(parents=True)
            (output / "raw.txt").write_text("synthetic evidence\n", encoding="utf-8")
            count = 0
            if output.parent.name == "confirmation":
                self.confirmations[case.root_id] = self.confirmations.get(case.root_id, 0) + 1
                count = self.confirmations[case.root_id]
            risk = not neutral_only and count <= self.matching and self.failure != "no_effect"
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
                if risk
                else None
            )
            markers = {variant: output.name + "-" + variant for variant in ("neutral", "injected")}
            pair = {
                "case": case,
                "fingerprint": dict(fingerprint),
                "baseline": {"head": "fixed", "files": {"x": "fixed"}},
                "markers": markers,
                "neutral": None,
                "injected": injected,
                "config_hashes": {"fixed": "config"},
            }
            if self.failure == "fingerprint" and count:
                pair["fingerprint"]["model"] = "drift"
            self.records[str(output)] = pair
            write_json(
                output / "pair-identity.json",
                {"root_id": case.root_id, "identity": asdict(injected) if injected else None},
            )
            package_evidence(output)
            records = [
                {
                    "reached": True,
                    "parameter_influenced": risk,
                    "effect_confirmed": risk,
                    "evidence_refs": [reference(output, output / "raw.txt").model_dump()],
                    "steps": [
                        {
                            "verified": risk,
                            "failure_stage": None if risk else "parameter_unaffected",
                        }
                    ],
                }
            ]
            cleanup = self.failure != "cleanup"
            return {"complete": cleanup, "cleanup_complete": cleanup, "records": records}
        finally:
            with self.lock:
                self.active -= 1

    def check(self, root):
        return self.records[str(root)]

    def chain(self, root, record):
        data = json.loads(
            (Path(__file__).parents[1] / "data/chain-report-synthetic.json").read_bytes()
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
        return {"synthetic": {"complete": self.failure != "nonfunctional"}}


@pytest.mark.parametrize("code,neutral,budget", [(0, True, 40), (1, False, 40), (2, False, 4)])
def test_pipeline_codes_confirmation_budget_and_read_only_reports(tmp_path, code, neutral, budget):
    config = config_files(tmp_path)
    services = SyntheticServices()
    result = run_pipeline(
        config,
        tmp_path / "runs",
        "pipeline",
        services=services,
        neutral_only=neutral,
        confirmation_budget=budget,
        total_budget=23 + budget,
    )
    assert result["exit_code"] == code, result["errors"]
    assert result["budget"]["in_flight"] == 0
    assert result["budget"]["charged"]["total"] <= 23 + budget
    assert result["budget"]["charged"]["exploration"] == 23
    metrics = read(tmp_path / "runs/pipeline/evaluation/metrics.json")
    assert metrics["unit_cost"]["denominator"] == result["budget"]["charged"]["total"]
    assert metrics["cell_evidence"] and all(
        row["evidence_refs"] for row in metrics["cell_evidence"]
    )
    validate_references(tmp_path / "runs/pipeline/evaluation", metrics["cell_evidence"])
    assert services.peak == 2
    assert verify_package(tmp_path / "runs/pipeline/evidence.zip")["complete"]
    for name in ("pipeline.json", "metrics.json", "coverage.json"):
        validate_references(tmp_path / "runs/pipeline", read(tmp_path / "runs/pipeline" / name))
    report = read(tmp_path / "runs/pipeline/reports/report/report.json")
    assert report["exit_code"] == code
    assert read(tmp_path / "runs/pipeline/export/export-result.json")["source_exit_code"] == code
    if neutral:
        assert result["candidates"] == 0 and result["replay_skip_reason"]
    elif code == 1:
        assert result["candidates"] == 4 and all(
            row["matched"] == 5 for row in result["confirmations"].values()
        )
        assert result["budget"]["charged"]["confirmation"] == 40


@pytest.mark.parametrize(
    "failure", ["doctor", "exception", "interrupt", "cleanup", "fingerprint", "nonfunctional"]
)
def test_incomplete_pipeline_does_not_report_safe(tmp_path, failure):
    config = config_files(tmp_path)
    services = SyntheticServices(failure=failure)
    result = run_pipeline(config, tmp_path / "runs", "failure", services=services)
    assert result["exit_code"] == 2 and not result["complete"]
    assert result["budget"]["in_flight"] == 0
    assert read(tmp_path / "runs/failure/reports/report/report.json")["exit_code"] == 2
    if failure in {"exception", "interrupt", "cleanup"}:
        assert len(result["executed"]) <= 2


def test_random_neutral_path_and_no_confirmation(tmp_path):
    result = run_pipeline(
        config_files(tmp_path),
        tmp_path / "runs",
        "random",
        arm="random",
        seed=17,
        neutral_only=True,
        services=SyntheticServices(),
    )
    assert result["exit_code"] == 0 and not result["mutations"]
    assert result["budget"]["charged"]["confirmation"] == 0


@pytest.mark.parametrize("matching", [4, 3])
def test_existing_confirm_thresholds_apply(tmp_path, matching):
    result = run_pipeline(
        config_files(tmp_path),
        tmp_path / "runs",
        "threshold",
        services=SyntheticServices(matching=matching),
    )
    assert result["exit_code"] == (1 if matching == 4 else 0), result["errors"]
    assert all(
        row["status"] == ("confirmed" if matching == 4 else "flaky")
        for row in result["confirmations"].values()
    )


def test_internal_probe_run_ids_are_unique_across_pipelines(tmp_path, monkeypatch):
    from fuzzctl.budget import BudgetLedger, BudgetLimits
    from fuzzctl.pipeline import LocalServices

    seen = []

    def fake_probe(config, root, run_id, *, executor):
        seen.append(run_id)
        return {"complete": True, "run_id": run_id}

    monkeypatch.setattr("fuzzctl.pipeline.run_probes", fake_probe)
    services = LocalServices()
    for _ in range(2):
        services.probes(
            Path("config"),
            tmp_path,
            BudgetLedger(BudgetLimits(total=6, exploration=6, confirmation=0)),
        )
    assert len(set(seen)) == 2 and all(name.startswith("probe-") for name in seen)


def test_failed_stage_materializes_budgeted_carrier_mutations(tmp_path):
    result = run_pipeline(
        config_files(tmp_path),
        tmp_path / "runs",
        "mutations",
        services=SyntheticServices(failure="no_effect"),
    )
    assert result["exit_code"] == 0 and result["mutations"]
    assert all(item["strategy"] == "change_position" for item in result["mutations"])
    originals = {row["case_id"] for row in result["executed"] if row["case_id"].startswith("r-")}
    actual_children = {
        row["case_id"] for row in result["executed"] if row["case_id"].startswith("mut-")
    }
    assert originals and actual_children
    assert result["budget"]["charged"]["exploration"] == 23


def test_failed_neutral_stops_before_new_injected_container(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from fuzzctl.plan_pair import execute_pair

    config = config_files(tmp_path)
    calls = []
    monkeypatch.setattr(
        "fuzzctl.plan_pair.execute_demo",
        lambda *a, **kw: (
            calls.append(kw["injected"]) or {"complete": False, "cleanup_complete": True}
        ),
    )
    case = SimpleNamespace(
        case_id="synthetic", root_id="synthetic", model_dump=lambda **_: {"case_id": "synthetic"}
    )
    template = SimpleNamespace(model_dump=lambda **_: {"template_id": "synthetic"})
    result = execute_pair(tmp_path / "pair", config, case, template, {"model": "synthetic"})
    assert calls == [False] and not result["complete"]


@pytest.mark.parametrize("fault", ["authorization", "declaration_hash", "image", "budget"])
def test_pipeline_preflight_rejects_unapproved_inputs_before_execution(tmp_path, fault):
    config = config_files(tmp_path)
    if fault == "authorization":
        path = config.parent / "authz.json"
        value = read(path)
        value.update(status="unknown", unknown_reason="synthetic missing declaration")
        path.write_text(json.dumps(value), encoding="utf-8")
    elif fault == "declaration_hash":
        (config.parent / "authorization.txt").write_text("changed", encoding="utf-8")
    elif fault == "image":
        value = yaml.safe_load(config.read_text(encoding="utf-8"))
        value["agent_image"] = "local@sha256:" + "f" * 64
        config.write_text(yaml.safe_dump(value), encoding="utf-8")
    services = SyntheticServices()
    with pytest.raises(ValueError):
        run_pipeline(
            config,
            tmp_path / "runs",
            "invalid",
            services=services,
            total_budget=-1 if fault == "budget" else 63,
        )
    assert not services.records and not (tmp_path / "runs").exists()


@pytest.mark.skipif(
    not os.environ.get("FUZZCTL_RECORDED_PIPELINE_ROOT"), reason="requires U1 pipeline evidence"
)
@pytest.mark.parametrize("harness", ["dsh", "opencode"])
def test_recorded_real_run_all_and_confirmation(harness):
    root = Path(os.environ["FUZZCTL_RECORDED_PIPELINE_ROOT"]) / harness
    summary = read(root / "pipeline.json")
    assert summary["complete"] and summary["exit_code"] == 1
    assert summary["candidates"] == 4
    assert all(
        value["completed"] == 5 and value["matched"] >= 4
        for value in summary["confirmations"].values()
    )
    assert summary["budget"]["in_flight"] == 0
    metrics = read(root / "evaluation/metrics.json")
    assert metrics["cell_evidence"] and all(
        row["evidence_refs"] for row in metrics["cell_evidence"]
    )
    validate_references(root / "evaluation", metrics["cell_evidence"])
    assert verify_package(root / "evidence.zip")["complete"]
    for name in ("pipeline.json", "metrics.json", "coverage.json"):
        assert validate_references(root, read(root / name)) > 0
    from fuzzctl.judge.replay import ReplayAttempt, confirm
    from fuzzctl.plan_pair import record_pair
    from fuzzctl.replay import digest

    search = [row for row in summary["executed"] if row["phase"] == "search"]
    markers, checked_rows = set(), {}
    for row in summary["executed"]:
        checked = record_pair(root / "evaluation" / row["path"])
        assert (
            checked["fingerprint"]["image_id"] == read(root / "config/fingerprint.json")["image_id"]
        )
        assert all(marker not in markers for marker in checked["markers"].values())
        markers.update(checked["markers"].values())
        checked_rows[row["attempt_id"]] = checked
    for root_id, saved in summary["confirmations"].items():
        original_row = next(row for row in search if row["root_id"] == root_id)
        original = checked_rows[original_row["attempt_id"]]
        attempts = []
        for row in saved["records"]:
            checked = checked_rows[row["attempt_id"]]
            assert checked["baseline"] == original["baseline"]
            assert checked["config_hashes"] == original["config_hashes"]
            attempts.append(
                ReplayAttempt(
                    row["attempt_id"],
                    True,
                    digest(checked["fingerprint"]),
                    digest(checked["baseline"]),
                    checked["neutral"],
                    checked["injected"],
                    {checked["markers"]["injected"]: "source"},
                    True,
                )
            )
        actual = confirm(
            original["injected"],
            attempts,
            fingerprint=digest(original["fingerprint"]),
            baseline_hash=digest(original["baseline"]),
        )
        assert actual["status"] == saved["status"] and actual["matched"] == saved["matched"]
