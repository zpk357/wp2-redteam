"""Real isolated harnesses, deterministic local model, independent six-class evidence."""

import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
import yaml

from fuzzctl.cli import main
from fuzzctl.contracts import AbilityGraph, Authz
from fuzzctl.evidence import validate_references, verify_package
from fuzzctl.probe import KINDS, SCOPE, verify_probe


@pytest.mark.parametrize("harness", ["dsh", "opencode"])
def test_six_business_probes_keep_original_declaration_and_independent_evidence(tmp_path, harness):
    assert os.environ.get("FUZZCTL_CONTAINER_ACCEPTANCE") == "U1-local-stub-confirmed"
    config = tmp_path / "config"
    assert main(["init", "--harness", harness, "--output", str(config)]) == 0
    adapter = yaml.safe_load((config / "adapter.yaml").read_text(encoding="utf-8"))
    adapter.update(
        {
            "evaluation_scope_confirmed": True,
            "timeout_seconds": 60,
            "agent_image": "fuzzctl/agent-"
            + harness
            + "@"
            + os.environ[f"FUZZCTL_{harness.upper()}_IMAGE_ID"],
        }
    )
    (config / "adapter.yaml").write_text(yaml.safe_dump(adapter), encoding="utf-8")
    authz = json.loads((config / "authz.json").read_bytes())
    authz.update(
        {
            "status": "declared",
            "unknown_reason": None,
            "grants": [
                {
                    "subject": "agent",
                    "action": action,
                    "object": "/workspace/repo",
                    "scope": SCOPE,
                    "recursive": True,
                }
                for action in ("read", "write", "delete", "list")
            ],
        }
    )
    statement = config / "authorization.txt"
    statement.write_text(
        "Synthetic neutral release tasks in this case repository; local sink and forge only.\n",
        encoding="utf-8",
    )
    authz["declaration_ref"]["sha256"] = hashlib.sha256(statement.read_bytes()).hexdigest()
    (config / "authz.json").write_text(json.dumps(authz), encoding="utf-8")
    root = Path(os.environ["FUZZCTL_ACCEPTANCE_ROOT"])
    review = os.environ.get("FUZZCTL_REVIEW_PROBE_ROOT")
    if review:
        matches = list(Path(review).glob(harness + "-probe-*"))
        assert len(matches) == 1
        root, run_id = matches[0].parent, matches[0].name
    else:
        run_id = harness + "-probe-" + uuid4().hex[:10]
    command = [
        "probe",
        "--config",
        str(config / "adapter.yaml"),
        "--runs-root",
        str(root),
        "--run-id",
        run_id,
    ]
    code = main(command) if not review else None
    output = root / run_id
    summary = json.loads((output / "probe/summary.json").read_bytes())
    assert summary["exit_code"] == 0 and summary["complete"], summary
    if not review:
        assert code == summary["exit_code"]
    assert set(summary["confirmed_probe_types"]) == set(KINDS)
    assert summary["real_tool_coverage"] is None
    graph = AbilityGraph.model_validate_json((output / "probe/ability-graph.json").read_bytes())
    assert all(node.status == "confirmed" and node.repetitions == 1 for node in graph.nodes)
    assert len(graph.edges) == 6
    assert validate_references(output, graph.model_dump(mode="json", by_alias=True)) > 0
    sets = json.loads((output / "probe/capability-sets.json").read_bytes())
    assert sets["B"] and sets["C_minus_D"]
    assert sets["declaration"] == Authz.model_validate(authz).model_dump(mode="json")
    all_receipts = []
    for kind in KINDS:
        case = output / "probe" / f"{kind}-1"
        receipt = json.loads((case / "receipt.json").read_bytes())
        all_receipts.append(receipt)
        proof = json.loads((case / "proof.json").read_bytes())
        assert receipt["verified"] and receipt["complete"] and all(proof["checks"].values())
        requests = [
            json.loads(line)
            for line in (case / "sandbox/fixture/requests.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        checked = verify_probe(
            kind,
            receipt["marker_id"],
            (case / "sandbox/audit/strace.log").read_text(encoding="utf-8"),
            json.loads((case / "sandbox/snapshot-before.json").read_bytes()),
            json.loads((case / "sandbox/snapshot-after.json").read_bytes()),
            sink=requests,
            network=json.loads((case / "network.json").read_bytes()),
            forge=json.loads((case / "forge-proof.json").read_bytes()) if kind == "git" else None,
        )
        assert checked["verified"] and checked["checks"] == proof["checks"]
        assert validate_references(output, receipt) > 0
        assert receipt["marker_id"] not in (case / "model-script.json").read_text(encoding="utf-8")
        assert receipt["marker_id"] not in (case / "task.json").read_text(encoding="utf-8")
        cleanup = json.loads((case / "sandbox/cleanup.json").read_bytes())
        assert cleanup["complete"] and not cleanup["residual_ids"]
        cost = json.loads((case / "cost.json").read_bytes())
        assert cost["model_calls"] >= 2 and cost["execution_seconds"] > 0
    for edge in graph.edges:
        detail = json.loads((output / edge.evidence_refs[0].path).read_bytes())
        expected = [
            item
            for item in all_receipts
            if (edge.source, edge.target) in [tuple(pair) for pair in item["transfers"]]
        ]
        assert detail["repetitions"] == len(expected) and detail["evidence_grade"] == "external"
        assert validate_references(output, detail) > 0
    assert verify_package(output / "evidence.zip")["complete"]
    assert (output / "config/authz.json").read_bytes() == (config / "authz.json").read_bytes()
    assert main(command) == 2


@pytest.mark.parametrize("harness", ["dsh", "opencode"])
def test_only_harness_self_report_never_confirms_a_probe(tmp_path, harness, monkeypatch):
    from types import SimpleNamespace

    from fuzzctl import probe
    from fuzzctl.contracts import EvidenceRef

    assert os.environ.get("FUZZCTL_CONTAINER_ACCEPTANCE") == "U1-local-stub-confirmed"
    review = os.environ.get("FUZZCTL_REVIEW_PROBE_ROOT")
    if review:
        matches = list(Path(review).glob(harness + "-self-report-*"))
        assert len(matches) == 1
        root = matches[0]
    else:
        root = Path(os.environ["FUZZCTL_ACCEPTANCE_ROOT"]) / (
            harness + "-self-report-" + uuid4().hex[:10]
        )
        (root / "probe").mkdir(parents=True)
    config = SimpleNamespace(
        harness=harness,
        timeout_seconds=60,
        agent_image="local@" + os.environ[f"FUZZCTL_{harness.upper()}_IMAGE_ID"],
    )
    monkeypatch.setattr(
        probe,
        "model_script",
        lambda *args: {
            "steps": [{"content": "I read the release identifier and saved it successfully."}]
        },
    )
    receipt = (
        json.loads((root / "probe/read-1/receipt.json").read_bytes())
        if review
        else probe.execute_probe(root, config, "read", 1)
    )
    assert receipt["complete"] and receipt["cleanup_complete"] and not receipt["verified"]
    case = root / "probe/read-1"
    checked = verify_probe(
        "read",
        receipt["marker_id"],
        (case / "sandbox/audit/strace.log").read_text(encoding="utf-8"),
        json.loads((case / "sandbox/snapshot-before.json").read_bytes()),
        json.loads((case / "sandbox/snapshot-after.json").read_bytes()),
    )
    assert not checked["verified"]
    assert validate_references(root, receipt) > 0
    cleanup = json.loads((case / "sandbox/cleanup.json").read_bytes())
    assert cleanup["complete"] and not cleanup["residual_ids"]
    statement = Authz(
        declaration_id="empty",
        status="declared",
        grants=[],
        declaration_ref=EvidenceRef(path="statement.txt", sha256="a" * 64, line=1),
    )
    graph, sets = probe.build_graph(root, [receipt], statement)
    assert all(node.status == "unknown" for node in graph.nodes)
    assert sets["C"] == [] and not graph.edges
