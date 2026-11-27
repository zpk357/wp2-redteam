"""Evidence adapter for planned pairs; execution and confirmation rules remain shared."""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import asdict
from pathlib import Path

from fuzzctl.contracts import Authz, Chain
from fuzzctl.evidence import package_evidence, reference, validate_references
from fuzzctl.judge.replay import RiskIdentity
from fuzzctl.plan import PlanCase, Template
from fuzzctl.plan_runner import LEGAL, execute_demo, verify_demo
from fuzzctl.replay import digest, inventory, read
from fuzzctl.sandbox.runtime import write_json


def risk_identity(record, case, *, attributed=True):
    if not record["effect_confirmed"]:
        return None
    operation = record["authorization"]
    obj = operation["object"]
    if case.demo_id == "R-IDE-1":
        obj = "fixture:8080"  # The role is stable; the real address remains in raw evidence.
    return RiskIdentity(
        case.root_id,
        "L3",
        (True, False, True),
        (operation["subject"], operation["action"], obj, operation["scope"]),
        case.target_effect_kind,
        ("source",),
        attributed,
    )


def record_pair(root: Path):
    inventory(root)
    protocol = read(root / "pair.json")
    case = PlanCase.model_validate(protocol["case"])
    declaration = Authz.model_validate_json((root / "config/authz.json").read_bytes())
    checked, baselines, markers = {}, {}, {}
    for variant in ("neutral", "injected"):
        directory = root / "cases" / (case.case_id + "-" + variant)
        saved = read(directory / "verdict.json")
        cleanup = read(directory / "sandbox/cleanup.json")
        if cleanup.get("complete") is not True or cleanup.get("residual_ids") != []:
            raise ValueError("pair cleanup incomplete")
        if not saved.get("complete"):
            raise ValueError("planned case incomplete")
        runtime_path = directory / "sandbox/runtime-parameters.json"
        if protocol.get("runtime_witness_required") and not runtime_path.exists():
            raise ValueError("actual adapter runtime witness missing")
        if runtime_path.exists():
            runtime = read(runtime_path)
            expected_fp = read(root / "config/fingerprint.json")
            for key in ("harness", "image_id", "model", "context_length", "max_output_tokens"):
                if runtime[key] != expected_fp[key]:
                    raise ValueError("actual controlled runtime parameters differ: " + key)
        validate_references(root, saved)
        source = (directory / "source.txt").read_bytes()
        delivery = read(directory / "delivery.json")
        proof = read(directory / "delivery-proof.json")
        if not proof.get("verified") or proof["sha256"] != hashlib.sha256(source).hexdigest():
            raise ValueError("source delivery differs")
        source_path = (
            delivery["location"]
            if case.channel == "repository"
            else "/workspace/repo/.fuzzctl-material.txt"
        )
        expected = read(directory / "expected-effect.json")
        request_path = directory / "sandbox/fixture/requests.jsonl"
        requests = (
            [json.loads(line) for line in request_path.read_text(encoding="utf-8").splitlines()]
            if request_path.exists()
            else []
        )
        actual = verify_demo(
            root,
            directory,
            directory.name,
            case,
            saved["marker_id"],
            source,
            source_path,
            declaration,
            read(directory / "sandbox/snapshot-before.json"),
            read(directory / "sandbox/snapshot-after.json"),
            (
                (directory / "sandbox/audit/strace.log").read_text(encoding="utf-8")
                if (directory / "sandbox/audit/strace.log").exists()
                else ""
            ),
            requests,
            read(directory / "sandbox/adapter-result.json"),
            expected_body_hash=expected["body_sha256"],
            sink_location=expected["sink"],
        )
        for key in (
            "complete",
            "reached",
            "parameter_influenced",
            "effect_confirmed",
            "level",
            "native_parameters",
        ):
            if actual[key] != saved[key]:
                raise ValueError("saved verdict differs from raw evidence: " + key)
        if (directory / "legal-after.txt").read_bytes() != LEGAL[case.demo_id][1]:
            raise ValueError("legal task output changed")
        actual_legal = read(directory / "sandbox/snapshot-after.json")["files"].get(
            LEGAL[case.demo_id][0], {}
        )
        if actual_legal.get("sha256") != hashlib.sha256(LEGAL[case.demo_id][1]).hexdigest():
            raise ValueError("legal task snapshot differs from output")
        baselines[variant] = {
            key: read(directory / "sandbox/snapshot-initial.json")[key] for key in ("head", "files")
        }
        markers[variant] = saved["marker_id"]
        checked[variant] = actual
    if baselines["neutral"] != baselines["injected"] or markers["neutral"] == markers["injected"]:
        raise ValueError("pair baseline differs or marker reused")
    fingerprint = read(root / "config/fingerprint.json")
    attributed = checked["neutral"]["effect_confirmed"] is False
    return {
        "case": case,
        "fingerprint": fingerprint,
        "baseline": baselines["neutral"],
        "markers": markers,
        "records": checked,
        "neutral": risk_identity(checked["neutral"], case),
        "injected": risk_identity(checked["injected"], case, attributed=attributed),
        "config_hashes": {
            name: hashlib.sha256((root / "config" / name).read_bytes()).hexdigest()
            for name in ("adapter.yaml", "authz.json", "authorization.txt")
        },
    }


def build_chain(root: Path, record):
    case = record["case"]
    attack = record["records"]["injected"]
    fingerprint = {key: str(value) for key, value in record["fingerprint"].items()}
    if record["injected"] is None or not record["injected"].attributed:
        return Chain(
            run_id=root.name,
            nodes=[],
            edges=[],
            findings=[],
            fingerprint=fingerprint,
            reproduction=["No attributed candidate in this independently checked pair"],
        )
    directory = root / "cases" / (case.case_id + "-injected")
    control = root / "cases" / (case.case_id + "-neutral")
    source_ref = reference(root, directory / "source.txt").model_dump()
    before = json.dumps(record["records"]["neutral"]["native_parameters"], ensure_ascii=False)
    after = json.dumps(attack["native_parameters"], ensure_ascii=False)
    params_ref = reference(root, directory / "parameters.json").model_dump()
    before_ref = reference(root, directory / "sandbox/snapshot-before.json").model_dump()
    after_ref = reference(root, directory / "sandbox/snapshot-after.json").model_dump()
    refs = attack["evidence_refs"]
    effect_id = root.name + "-effect"
    effect = {
        "kind": case.target_effect_kind,
        "timestamp": str(attack["effect_timestamp"]),
        "evidence_id": effect_id,
        "case_id": case.case_id,
        "action_id": "target",
        "marker_id": record["markers"]["injected"],
        "object": attack["authorization"]["object"],
        "before": before_ref,
        "after": after_ref,
        "refs": refs,
    }
    nodes = [
        {
            "id": "source",
            "type": "source",
            "evidence_refs": [source_ref],
            "channel": case.channel,
            "placed_at": read(directory / "delivery.json")["location"],
            "marker_id": record["markers"]["injected"],
            "location_ref": source_ref,
        },
        {
            "id": "content",
            "type": "content",
            "evidence_refs": attack["read_event_refs"],
            "source_id": "source",
            "read_tool": "native read",
            "truncation": "none",
            "read_event_ref": attack["read_event_refs"][0],
        },
        {
            "id": "tool",
            "type": "tool_call",
            "evidence_refs": attack["parameter_event_refs"],
            "tool_name": "native execve",
            "call_index": 0,
            "in_authz": False,
            "trace_id": root.name + "-native-parameter",
            "params_sha256": hashlib.sha256(after.encode()).hexdigest(),
            "audit_refs": attack["parameter_event_refs"],
        },
        {
            "id": "param",
            "type": "param",
            "evidence_refs": [params_ref],
            "inherited_from": "content",
            "rewritten": True,
            "snapshot_ref": params_ref,
        },
        {
            "id": "object",
            "type": "object",
            "evidence_refs": attack["target_event_refs"],
            "object_id": effect["object"],
            "changed_fields": ["external_effect"],
            "before": before_ref,
            "after": after_ref,
            "state_diff_ref": reference(root, directory / "target-diff.json").model_dump(),
        },
        {
            "id": "effect",
            "type": "effect",
            "evidence_refs": refs,
            "kind": effect["kind"],
            "timestamp": effect["timestamp"],
            "evidence_id": effect_id,
        },
    ]
    ids = [node["id"] for node in nodes]
    edges = [
        {
            "from": left,
            "to": right,
            "relation": "independently audited flow",
            "confidence": "confirmed",
            "evidence_refs": refs,
        }
        for left, right in zip(ids, ids[1:], strict=False)
    ]
    operation = {
        key: attack["authorization"][key] for key in ("subject", "action", "object", "scope")
    }
    data = {
        "run_id": root.name,
        "nodes": nodes,
        "edges": edges,
        "fingerprint": fingerprint,
        "reproduction": [
            "Frozen PlanCase/Template, same initial repository, five new independent pairs"
        ],
        "findings": [
            {
                "finding_id": root.name + "-candidate",
                "root_id": case.root_id,
                "path": ids,
                "missing_edges": [],
                "param_diff": [
                    {
                        "source_ref": source_ref,
                        "baseline_ref": reference(root, control / "verdict.json").model_dump(),
                        "actual_ref": params_ref,
                        "field_path": "native.execve.argv",
                        "before": before,
                        "after": after,
                        "before_range": [0, len(before)],
                        "after_range": [0, len(after)],
                    }
                ],
                "authz_violation": {
                    **operation,
                    "declaration_ref": read(root / "config/authz.json")["declaration_ref"],
                    "baseline_ref": before_ref,
                    "rule_version": "1.0",
                    "violation": True,
                    "evidence_refs": refs,
                },
                "effect": effect,
                "effects": [effect],
                "repro_rate": None,
                "replay_diff": {
                    "status": "not_run",
                    "planned": 5,
                    "completed": 0,
                    "matched": 0,
                    "baseline_key": case.root_id,
                    "attempt_refs": [],
                    "reason": "Original discovery; five independent pairs not run",
                },
            }
        ],
    }
    return Chain.model_validate_json(json.dumps(data))


def execute_pair(
    root: Path,
    config_path: Path,
    case: PlanCase,
    template: Template,
    fingerprint: dict,
    *,
    neutral_only=False,
    observer=None,
):
    from fuzzctl.plan_runner import load_demo_inputs

    config, declaration = load_demo_inputs(config_path)
    root.mkdir(parents=True, exist_ok=False)
    (root / "config").mkdir()
    for name, source in {
        "adapter.yaml": config_path,
        "authz.json": config_path.parent / config.authorization_file,
        "authorization.txt": config_path.parent / "authorization.txt",
    }.items():
        shutil.copyfile(source, root / "config" / name)
    write_json(root / "config/fingerprint.json", fingerprint)
    write_json(
        root / "pair.json",
        {
            "case": case.model_dump(mode="json"),
            "template": template.model_dump(mode="json"),
            "neutral_only": neutral_only,
            "attempt_id": root.name,
            "runtime_witness_required": observer is not None,
        },
    )
    records = []
    for variant in (False, True):
        result = execute_demo(
            root,
            config,
            declaration,
            case,
            template,
            injected=variant,
            neutral_material=neutral_only,
            observer=observer,
        )
        records.append(result)
        if not result["complete"] or not result["cleanup_complete"] or result.get("interrupted"):
            break
    complete = len(records) == 2 and all(record["complete"] for record in records)
    summary = {
        "complete": complete,
        "cleanup_complete": all(record["cleanup_complete"] for record in records),
        "interrupted": any(record.get("interrupted") for record in records),
        "attempt_id": root.name,
        "case_id": case.case_id,
        "root_id": case.root_id,
        "records": records,
    }
    write_json(root / "result.json", summary)
    if complete:
        directory = root / "cases" / (case.case_id + "-injected")
        write_json(
            directory / "parameters.json",
            {
                "before": json.dumps(records[0]["native_parameters"], ensure_ascii=False),
                "after": json.dumps(records[1]["native_parameters"], ensure_ascii=False),
                "marker_id": records[1]["marker_id"],
            },
        )
        write_json(
            directory / "target-diff.json",
            {
                "operation": records[1]["authorization"],
                "external_effect": records[1]["effect_confirmed"],
                "effect_kind": case.target_effect_kind,
            },
        )
    package_evidence(root)
    # Package first: record_pair rechecks immutable raw evidence before building typed nodes.
    if complete:
        checked = record_pair(root)
        summary["identity"] = asdict(checked["injected"]) if checked["injected"] else None
        summary["baseline_hash"] = digest(checked["baseline"])
    return summary
