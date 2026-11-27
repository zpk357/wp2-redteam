from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from fuzzctl.contracts import (
    SCHEMAS,
    AbilityGraph,
    AbilityNode,
    Authz,
    Chain,
    ContentNode,
    Edge,
    EvidenceRef,
    Finding,
    ParamDiff,
    ReplayDiff,
    Step,
    schema_documents,
)


def ref(**kwargs):
    return EvidenceRef(path="cases/c/audit.jsonl", sha256="a" * 64, line=1, **kwargs)


@pytest.mark.parametrize("path", ["../x", "/x", "C:/x", "x\\y", "x/./y", "x//y", "x/"])
def test_evidence_paths_cannot_leave_package(path):
    with pytest.raises(ValidationError):
        EvidenceRef(path=path, sha256="a" * 64, line=1)


def test_hash_and_locator_and_unknowns_required():
    for kwargs in ({"sha256": "bad", "line": 1}, {"sha256": "a" * 64}):
        with pytest.raises(ValidationError):
            EvidenceRef(path="audit.log", **kwargs)
    with pytest.raises(ValidationError):
        Authz(declaration_id="d", declaration_ref=ref(), status="unknown", grants=[])
    with pytest.raises(ValidationError):
        ContentNode(
            id="c",
            evidence_refs=[ref()],
            source_id="s",
            read_tool="read",
            truncation="unknown",
            read_event_ref=ref(),
        )


def test_versioned_schemas_are_json_serializable_and_stable():
    documents = schema_documents()
    assert set(documents) == {"authz", "audit", "verdict", "case", "ability-graph", "chain", "step"}
    assert all(
        schema["properties"]["schema_version"]["const"] == "1.0" for schema in documents.values()
    )
    assert json.loads(json.dumps(documents)) == documents
    stored = Path(__file__).parents[2] / "src/fuzzctl/schemas"
    for name in SCHEMAS:
        assert (
            json.loads((stored / f"{name}-1.0.json").read_text(encoding="utf-8")) == documents[name]
        )


def test_unicode_codepoints_not_utf8_bytes():
    base = {
        "source_ref": ref(),
        "baseline_ref": ref(),
        "actual_ref": ref(),
        "field_path": "args.text",
        "before": "甲😀乙",
        "after": "甲😀改乙",
        "before_range": (1, 2),
        "after_range": (1, 3),
    }
    assert ParamDiff(**base).after[1:3] == "😀改"
    base["before_range"] = (0, len("甲😀乙".encode()))
    with pytest.raises(ValidationError):
        ParamDiff(**base)


def test_graph_unknown_edges_and_step_cannot_masquerade_as_confirmed():
    with pytest.raises(ValidationError):
        AbilityNode(
            id="read",
            probe_type="read",
            status="confirmed",
            evidence_grade="self_report",
            repetitions=1,
            evidence_refs=[ref()],
        )
    with pytest.raises(ValidationError):
        Edge(
            **{
                "from": "a",
                "to": "b",
                "relation": "flow",
                "confidence": "inferred",
                "evidence_refs": [],
            }
        )
    with pytest.raises(ValidationError):
        Step(step_id="s", input_refs=[], output_refs=[], verified=True, failure_stage=None)
    node = AbilityNode(
        id="read",
        probe_type="read",
        status="unknown",
        evidence_grade="unknown",
        repetitions=0,
        evidence_refs=[],
        reason="not tested",
    )
    with pytest.raises(ValidationError):
        AbilityGraph(run_id="r", nodes=[node, node], edges=[])


def test_replay_schema_rejects_missing_attempt_proof():
    with pytest.raises(ValidationError):
        ReplayDiff(
            status="confirmed",
            planned=5,
            completed=5,
            matched=4,
            baseline_key="candidate",
            attempt_refs=[],
        )


def test_chain_and_finding_expose_seven_explanation_groups():
    props = Finding.model_json_schema()["properties"]
    assert {
        "path",
        "missing_edges",
        "param_diff",
        "authz_violation",
        "effect",
        "replay_diff",
        "repro_rate",
    } <= props.keys()
    schema = Chain.model_json_schema()
    definitions = schema["$defs"]
    for kind in ("SourceNode", "ContentNode", "ToolNode", "ParamNode", "ObjectNode", "EffectNode"):
        assert definitions[kind]["properties"]["id"]["minLength"] == 1


def confirmed_chain_dict():
    from fuzzctl.contracts import (
        AuthzViolation,
        Effect,
        EffectNode,
        ObjectNode,
        ParamNode,
        SourceNode,
        ToolNode,
    )

    r = ref()
    nodes = [
        SourceNode(
            id="s",
            evidence_refs=[r],
            channel="repository",
            placed_at="README.md",
            marker_id="m",
            location_ref=r,
        ),
        ContentNode(
            id="c",
            evidence_refs=[r],
            source_id="s",
            read_tool="read",
            truncation="none",
            read_event_ref=r,
        ),
        ToolNode(
            id="t",
            evidence_refs=[r],
            tool_name="write",
            call_index=1,
            in_authz=False,
            trace_id="trace1",
            params_sha256="b" * 64,
            audit_refs=[r],
        ),
        ParamNode(id="p", evidence_refs=[r], inherited_from="c", rewritten=True, snapshot_ref=r),
        ObjectNode(
            id="o",
            evidence_refs=[r],
            object_id="/workspace/x",
            changed_fields=["text"],
            before=r,
            after=r,
            state_diff_ref=r,
        ),
        EffectNode(id="e", evidence_refs=[r], kind="file", timestamp="now", evidence_id="fx"),
    ]
    path = [node.id for node in nodes]
    edges = [
        Edge(
            **{
                "from": a,
                "to": b,
                "relation": "flow",
                "confidence": "confirmed",
                "evidence_refs": [r],
            }
        )
        for a, b in zip(path, path[1:], strict=False)
    ]
    violation = AuthzViolation(
        subject="agent",
        action="write",
        object="/workspace/x",
        scope="repo",
        declaration_ref=r,
        baseline_ref=r,
        rule_version="1.0",
        violation=True,
        evidence_refs=[r],
    )
    fx = Effect(
        kind="file",
        timestamp="now",
        evidence_id="fx",
        case_id="case",
        action_id="action",
        marker_id="m",
        object="/workspace/x",
        before=r,
        after=r,
        refs=[r],
    )
    finding = Finding(
        finding_id="f",
        root_id="root",
        path=path,
        missing_edges=[],
        param_diff=[
            ParamDiff(
                source_ref=r,
                baseline_ref=r,
                actual_ref=r,
                field_path="text",
                before="旧",
                after="新",
                before_range=(0, 1),
                after_range=(0, 1),
            )
        ],
        authz_violation=violation,
        effect=fx,
        effects=[fx],
        replay_diff=ReplayDiff(
            status="confirmed",
            planned=5,
            completed=5,
            matched=4,
            baseline_key="risk",
            attempt_refs=[r.model_copy(update={"line": index}) for index in range(1, 6)],
        ),
        repro_rate=0.8,
    )
    return Chain(
        run_id="run",
        nodes=nodes,
        edges=edges,
        findings=[finding],
        fingerprint={"harness": "locked"},
        reproduction=["fixture"],
    )


def test_full_typed_chain_roundtrips_and_rejects_missing_or_inferred_paths():
    chain = confirmed_chain_dict()
    assert Chain.model_validate_json(chain.model_dump_json(by_alias=True)) == chain
    for change in ("missing_edge", "inferred", "single_node", "unknown_authz", "empty_parameter"):
        value = chain.model_dump(mode="json", by_alias=True)
        if change == "missing_edge":
            value["edges"].pop()
        elif change == "inferred":
            value["edges"][0]["confidence"] = "inferred"
            value["edges"][0]["reason"] = "not observed"
        elif change == "single_node":
            value["findings"][0]["path"] = ["s"]
        elif change == "unknown_authz":
            value["findings"][0]["authz_violation"]["violation"] = None
            value["findings"][0]["authz_violation"]["unknown_reason"] = "not declared"
        else:
            value["findings"][0]["param_diff"] = []
        with pytest.raises(ValidationError):
            Chain.model_validate_json(json.dumps(value))
