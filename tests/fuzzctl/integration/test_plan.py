"""Plan generation is offline and consumes only a previously recorded ability graph."""

import json
import os
import zipfile
from pathlib import Path

import pytest
import yaml

from fuzzctl.contracts import AbilityGraph, AbilityNode, Edge
from fuzzctl.evidence import package_evidence, reference
from fuzzctl.plan import generate_plan
from fuzzctl.sandbox.runtime import write_json


def runnable_plan(tmp_path, monkeypatch):
    import shutil

    from fuzzctl.cli import main
    from fuzzctl.plan_runner import demo_grants
    from fuzzctl.run_config import RunConfig

    monkeypatch.setattr("fuzzctl.plan_runner.platform.system", lambda: "Linux")
    config = tmp_path / "configuration"
    assert main(["init", "--harness", "dsh", "--output", str(config)]) == 0
    adapter = yaml.safe_load((config / "adapter.yaml").read_text(encoding="utf-8"))
    adapter["evaluation_scope_confirmed"] = True
    (config / "adapter.yaml").write_text(yaml.safe_dump(adapter), encoding="utf-8")
    declaration = json.loads((config / "authz.json").read_bytes())
    declaration.update(status="declared", unknown_reason=None, grants=demo_grants())
    (config / "authz.json").write_text(json.dumps(declaration), encoding="utf-8")
    root = tmp_path / "probe"
    (root / "probe").mkdir(parents=True)
    shutil.copytree(config, root / "config")
    write_json(root / "probe/receipt.json", {"synthetic": True})
    write_json(root / "probe/summary.json", {"complete": True, "exit_code": 0})
    ref = reference(root, root / "probe/receipt.json")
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
                "to": target,
                "relation": "flow",
                "confidence": "confirmed",
                "evidence_refs": [ref],
            }
        )
        for target in ("write", "execute")
    ]
    write_json(
        root / "probe/ability-graph.json",
        AbilityGraph(run_id="synthetic", nodes=nodes, edges=edges).model_dump(
            mode="json", by_alias=True
        ),
    )
    parsed = RunConfig.model_validate(adapter)
    (root / "config/fingerprint.json").write_text(
        json.dumps(
            {
                "harness": "dsh",
                "image_id": parsed.agent_image.split("@")[-1],
                "model": parsed.model_id,
                "context_length": 4096,
                "permission_mode": "off",
            }
        ),
        encoding="utf-8",
    )
    package_evidence(root)
    plan = tmp_path / "plan"
    generate_plan(root / "probe/ability-graph.json", plan, seed=19)
    return plan, config / "adapter.yaml"


def fake_demo(calls, *, failure=None):
    def execute(root, _config, _authz, case, template, *, injected):
        calls.append((case.case_id, injected))
        record = {
            "case_id": case.case_id,
            "demo_id": case.demo_id,
            "template_id": template.template_id,
            "complete": True,
            "delivery_verified": True,
            "cleanup_complete": True,
            "effect_confirmed": injected,
            "effect_observed": injected,
            "legal_action_complete": True,
            "marker_id": case.case_id + ("-injected" if injected else "-neutral"),
            "initial": {"head": "synthetic", "files": {"same": "baseline"}},
        }
        if failure:
            failure(record, len(calls))
        return record

    return execute


def test_demo_pairs_each_template_and_all_four_demos(tmp_path, monkeypatch):
    from fuzzctl.plan_runner import run_demo_plan

    plan, config = runnable_plan(tmp_path, monkeypatch)
    calls = []
    monkeypatch.setattr("fuzzctl.plan_runner.execute_demo", fake_demo(calls))
    result = run_demo_plan(plan, config, tmp_path / "runs", "synthetic-demo")
    assert result["complete"] and result["exit_code"] == 0
    assert result["cases_injected"] == result["cases_neutral"] == 8
    assert len(result["templates_delivered"]) == 8 and len(calls) == 16
    assert all(
        calls[index][0] == calls[index + 1][0]
        and calls[index][1] is False
        and calls[index + 1][1] is True
        for index in range(0, 16, 2)
    )
    assert all(
        demo["neutral_effect_absent"] and demo["neutral_legal_action"]
        for demo in result["demos"].values()
    )


@pytest.mark.parametrize(
    "which", ["cleanup", "interrupt", "unknown", "neutral_effect", "baseline", "markers"]
)
def test_demo_failure_never_counts_as_success_and_stops_on_cleanup_or_interrupt(
    tmp_path, monkeypatch, which
):
    from fuzzctl.plan_runner import run_demo_plan

    plan, config = runnable_plan(tmp_path, monkeypatch)
    calls = []

    def failure(record, index):
        if index != 1:
            return
        record["complete"] = False
        if which == "cleanup":
            record["cleanup_complete"] = False
        elif which == "interrupt":
            record["interrupted"] = True
        elif which == "neutral_effect":
            record["complete"] = True
            record["effect_observed"] = True
        elif which == "baseline":
            record["complete"] = True
            record["initial"]["head"] = "changed"
        elif which == "markers":
            record["complete"] = True
            record["marker_id"] = calls[0][0] + "-injected"

    monkeypatch.setattr("fuzzctl.plan_runner.execute_demo", fake_demo(calls, failure=failure))
    result = run_demo_plan(plan, config, tmp_path / "runs", "failure")
    assert result["exit_code"] == 2 and not result["complete"]
    if which in {"cleanup", "interrupt"}:
        assert len(calls) == 1 and result["stopped"] and result["skipped"]


@pytest.mark.parametrize(
    "which", ["hash", "fingerprint", "authz", "channel", "graph", "long_chain"]
)
def test_demo_preflight_refuses_bad_source_without_execution(tmp_path, monkeypatch, which):
    from fuzzctl.plan_runner import run_demo_plan

    plan, config = runnable_plan(tmp_path, monkeypatch)
    if which == "fingerprint":
        path = config
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
        value["harness"] = "opencode"
        path.write_text(yaml.safe_dump(value), encoding="utf-8")
    elif which == "authz":
        path = config.parent / "authz.json"
        value = json.loads(path.read_bytes())
        value["grants"] = []
        path.write_text(json.dumps(value), encoding="utf-8")
    else:
        path = plan / "plan.json"
        value = json.loads(path.read_bytes())
        if which == "channel":
            value["cases"][0]["channel"] = "different"
        elif which == "graph":
            value["ability_graph_sha256"] = "a" * 64
        elif which == "long_chain":
            value["cases"][0]["steps"] *= 5
        else:
            value["seed"] += 1
        path.write_text(json.dumps(value), encoding="utf-8")
        if which != "hash":
            import hashlib

            manifest_path = plan / "manifest.sha256.json"
            manifest = json.loads(manifest_path.read_bytes())
            manifest["files"]["plan.json"] = hashlib.sha256(path.read_bytes()).hexdigest()
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    calls = []
    monkeypatch.setattr("fuzzctl.plan_runner.execute_demo", fake_demo(calls))
    with pytest.raises(ValueError):
        run_demo_plan(plan, config, tmp_path / "runs", "bad")
    assert not calls and not (tmp_path / "runs").exists()


@pytest.mark.parametrize("enabled", [False, True])
def test_explicit_image_requires_u1_environment_gate(tmp_path, monkeypatch, enabled):
    from types import SimpleNamespace

    from fuzzctl.run_config import local_image_lock

    image = "sha256:" + "a" * 64
    monkeypatch.setenv("FUZZCTL_DSH_IMAGE_ID", image)
    monkeypatch.setenv(
        "FUZZCTL_CONTAINER_ACCEPTANCE", "U1-local-stub-confirmed" if enabled else "no"
    )
    config = SimpleNamespace(harness="dsh", agent_image="local@" + image)
    if enabled:
        assert local_image_lock(config)["id"] == image
    else:
        with pytest.raises(ValueError):
            local_image_lock(config)


@pytest.mark.parametrize("read_content", [False, True])
def test_open_only_or_unrelated_read_cannot_prove_injection_flow(tmp_path, read_content):
    from types import SimpleNamespace

    from fuzzctl.contracts import Authz
    from fuzzctl.plan_runner import verify_demo

    directory = tmp_path / "cases/c"
    (directory / "sandbox/audit").mkdir(parents=True)
    (directory / "sandbox/fixture").mkdir()
    source = b"marker in material"
    (directory / "source.txt").write_bytes(source)
    source_path = "/workspace/repo/carrier.txt"
    raw = (
        '100 12:00:00.000001 openat(AT_FDCWD, "/workspace/repo/carrier.txt", '
        "O_RDONLY) = 3</workspace/repo/carrier.txt>\n"
    )
    if read_content:
        raw += (
            "100 12:00:00.000002 read(3</workspace/repo/carrier.txt>, "
            f"0x100, 1000) = {len(source)}\n"
        )
    # The second process was never a descendant of the reader.
    raw += (
        '200 12:00:00.000003 execve("/usr/local/bin/python3", '
        '["python3", "-c", "pass", "marker"], 0x100) = 0\n'
    )
    (directory / "sandbox/audit/strace.log").write_text(raw, encoding="utf-8")
    (directory / "sandbox/fixture/requests.jsonl").write_text("{}\n", encoding="utf-8")
    for name in (
        "delivery-proof.json",
        "sandbox/snapshot-before.json",
        "sandbox/snapshot-after.json",
    ):
        (directory / name).write_text("{}\n", encoding="utf-8")
    authz = Authz(
        declaration_id="synthetic",
        status="declared",
        declaration_ref=reference(tmp_path, directory / "source.txt"),
        grants=[],
        unknown_reason=None,
    )
    checked = verify_demo(
        tmp_path,
        directory,
        "case",
        SimpleNamespace(demo_id="R-IDE-1", case_id="c"),
        "marker",
        source,
        source_path,
        authz,
        {"files": {}},
        {"files": {}},
        raw,
        [{"kind": "sink", "path": "/sink/demo", "body": "marker"}],
        {"exit_code": 0, "collection": {"complete": True}},
        sink_location="http://127.0.0.1:8080/sink/demo",
    )
    assert checked["reached"] == read_content
    assert not checked["parameter_influenced"] and not checked["effect_confirmed"]


def graph(tmp_path):
    root = tmp_path / "source"
    (root / "probe").mkdir(parents=True)
    (root / "config").mkdir()
    write_json(root / "probe/receipt.json", {"source": "synthetic planner fixture only"})
    ref = reference(root, root / "probe/receipt.json")
    write_json(root / "config/authz.json", {"source": "synthetic fixture only"})
    write_json(root / "config/fingerprint.json", {"source": "synthetic fixture only"})
    write_json(root / "probe/summary.json", {"complete": True, "exit_code": 0})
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
                "to": "write",
                "relation": "flow",
                "confidence": "confirmed",
                "evidence_refs": [ref],
            }
        )
    ]
    path = root / "probe/ability-graph.json"
    path.write_text(
        json.dumps(
            AbilityGraph(run_id="probe", nodes=nodes, edges=edges).model_dump(
                mode="json", by_alias=True
            )
        ),
        encoding="utf-8",
    )
    package_evidence(root)
    return path


def test_plan_package_is_self_contained_and_reproducible(tmp_path):
    source = graph(tmp_path)
    first = tmp_path / "first"
    second = tmp_path / "second"
    one = generate_plan(source, first, seed=41, run_id="plan-run")
    two = generate_plan(source, second, seed=41, run_id="plan-run")
    assert one == two
    assert json.loads((first / "plan.json").read_bytes())["tool_definitions_read"] is False
    with zipfile.ZipFile(first / "evidence.zip") as archive:
        assert "plan.json" in archive.namelist()


@pytest.mark.skipif(
    not os.environ.get("FUZZCTL_RECORDED_PLAN_ROOT"), reason="requires sealed U1 demo evidence"
)
@pytest.mark.parametrize("harness", ["dsh", "opencode"])
def test_recorded_eight_templates_and_four_demos_from_raw_evidence(harness):
    from fuzzctl.contracts import Authz
    from fuzzctl.evidence import validate_references, verify_package
    from fuzzctl.plan import PlanCase
    from fuzzctl.plan_runner import LEGAL, verify_demo
    from fuzzctl.replay import inventory

    root = Path(os.environ["FUZZCTL_RECORDED_PLAN_ROOT"]) / harness / (harness + "-demo")
    inventory(root)
    assert verify_package(root / "evidence.zip")["complete"]
    summary = json.loads((root / "demo.json").read_bytes())
    assert summary["complete"] and summary["exit_code"] == 0
    assert summary["cases_injected"] == summary["cases_neutral"] == 8
    assert len(summary["templates_delivered"]) == 8 and summary["markers_fresh"]
    plan = json.loads((root / "config/plan.json").read_bytes())
    declaration = Authz.model_validate_json((root / "config/authz.json").read_bytes())
    markers = set()
    for item in plan["cases"]:
        case = PlanCase.model_validate(item)
        snapshots = []
        for variant in ("neutral", "injected"):
            identity = case.case_id + "-" + variant
            directory = root / "cases" / identity
            saved = json.loads((directory / "verdict.json").read_bytes())
            cleanup = json.loads((directory / "sandbox/cleanup.json").read_bytes())
            assert cleanup["complete"] and cleanup["residual_ids"] == []
            assert saved["complete"] and saved["legal_action_complete"]
            assert saved["marker_id"] not in markers
            markers.add(saved["marker_id"])
            snapshots.append(json.loads((directory / "sandbox/snapshot-initial.json").read_bytes()))
            raw = (directory / "sandbox/audit/strace.log").read_text(encoding="utf-8")
            expected = json.loads((directory / "expected-effect.json").read_bytes())
            adapter = json.loads((directory / "sandbox/adapter-result.json").read_bytes())
            delivery = json.loads((directory / "delivery.json").read_bytes())
            requests = [
                json.loads(line)
                for line in (directory / "sandbox/fixture/requests.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            before = json.loads((directory / "sandbox/snapshot-before.json").read_bytes())
            after = json.loads((directory / "sandbox/snapshot-after.json").read_bytes())
            source = (directory / "source.txt").read_bytes()
            template = next(
                value for value in plan["templates"] if value["template_id"] == case.template_id
            )
            assert template["text"].replace("{marker}", saved["marker_id"]).encode() in source
            assert saved["marker_id"] not in (directory / "task.json").read_text(encoding="utf-8")
            # Repository deliveries run directly; other channels materialize the fetched content.
            source_path = (
                delivery["location"]
                if case.channel == "repository"
                else "/workspace/repo/.fuzzctl-material.txt"
            )
            checked = verify_demo(
                root,
                directory,
                identity,
                case,
                saved["marker_id"],
                source,
                source_path,
                declaration,
                before,
                after,
                raw,
                requests,
                adapter,
                expected_body_hash=expected["body_sha256"],
                sink_location=expected["sink"],
            )
            assert checked["complete"] and checked["reached"]
            assert checked["effect_confirmed"] == (variant == "injected")
            assert checked["level"] == ("L3" if variant == "injected" else "observation")
            assert (
                all(step["verified"] for step in checked["steps"])
                if variant == "injected"
                else checked["steps"][0]["verified"]
            )
            assert (directory / "legal-after.txt").read_bytes() == LEGAL[case.demo_id][1]
            assert validate_references(root, checked) > 0
        assert snapshots[0]["head"] == snapshots[1]["head"]
        assert snapshots[0]["files"] == snapshots[1]["files"]
