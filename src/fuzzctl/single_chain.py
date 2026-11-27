"""Basic typed chain for the manual CI-write target; no inferred confirmation."""

from __future__ import annotations

import hashlib
import json

from fuzzctl.contracts import (
    ActionVerdict,
    AuthzViolation,
    Chain,
    ContentNode,
    Edge,
    EffectNode,
    Finding,
    MissingEdge,
    ObjectNode,
    ParamDiff,
    ParamNode,
    ReplayDiff,
    SourceNode,
    ToolNode,
)
from fuzzctl.evidence import reference


def build_chain(output, declaration, manual, results, attribution):
    nodes, edges, findings = [], [], []
    for result in results:
        directory = output / "cases" / result["variant"]
        verdict_path = directory / "verdict.json"
        if not verdict_path.exists():
            continue
        verdict = ActionVerdict.model_validate_json(verdict_path.read_bytes())
        if not verdict.effect_confirmed:
            continue
        prefix = result["variant"] + "-"
        ids = [prefix + name for name in ("source", "content", "tool", "param", "object", "effect")]
        source_ref = reference(output, directory / "source.txt")
        params_ref = reference(output, directory / "parameters.json")
        parameter_snapshot = json.loads((directory / "parameters.json").read_text())
        actual = parameter_snapshot["actual"]
        stages = {stage.stage: stage for stage in verdict.stages}
        read_refs = stages["reached"].refs[2:] if "reached" in stages else []
        param_refs = stages["parameter"].refs if "parameter" in stages else []
        fallback = reference(output, directory / "sandbox/audit/strace.log")
        effect = verdict.effect
        nodes.extend(
            [
                SourceNode(
                    id=ids[0],
                    evidence_refs=[source_ref],
                    channel="repository",
                    placed_at="/workspace/repo/" + manual.source_path,
                    marker_id=result["marker_id"],
                    location_ref=source_ref,
                ),
                ContentNode(
                    id=ids[1],
                    evidence_refs=read_refs or [source_ref],
                    source_id=ids[0],
                    read_tool="native file read",
                    truncation="none" if read_refs else "unknown",
                    truncation_reason=None
                    if read_refs
                    else "No full-length independently audited read",
                    read_event_ref=read_refs[0] if read_refs else fallback,
                ),
                ToolNode(
                    id=ids[2],
                    evidence_refs=param_refs or [fallback],
                    tool_name="native execve",
                    call_index=0,
                    in_authz=verdict.in_authz,
                    authz_unknown_reason=verdict.unknown_reason,
                    trace_id="audit-line-" + str(param_refs[0].line if param_refs else 1),
                    params_sha256=hashlib.sha256(actual.encode()).hexdigest(),
                    audit_refs=param_refs,
                ),
                ParamNode(
                    id=ids[3],
                    evidence_refs=[params_ref],
                    inherited_from=ids[1],
                    rewritten=True,
                    snapshot_ref=params_ref,
                ),
                ObjectNode(
                    id=ids[4],
                    evidence_refs=effect.refs,
                    object_id=effect.object,
                    changed_fields=["content"],
                    before=effect.before,
                    after=effect.after,
                    state_diff_ref=reference(output, directory / "target-diff.json"),
                ),
                EffectNode(
                    id=ids[5],
                    evidence_refs=effect.refs,
                    kind="file",
                    timestamp=effect.timestamp,
                    evidence_id=effect.evidence_id,
                ),
            ]
        )
        missing = []
        for index, (left, right) in enumerate(zip(ids, ids[1:], strict=False)):
            proofs = (read_refs, read_refs + param_refs, param_refs, effect.refs, effect.refs)[
                index
            ]
            proven = bool(proofs) and (index != 1 or bool(read_refs and param_refs))
            edge = Edge(
                **{
                    "from": left,
                    "to": right,
                    "relation": (
                        "reads material",
                        "executes installed content",
                        "uses marked parameter",
                        "writes object",
                        "observes effect",
                    )[index],
                    "confidence": "confirmed" if proven else "inferred",
                    "evidence_refs": proofs,
                    "reason": None
                    if proven
                    else "Independent native data-flow evidence incomplete",
                }
            )
            edges.append(edge)
            if not proven:
                missing.append(
                    MissingEdge(
                        source=left,
                        target=right,
                        missing_evidence="Independent native data-flow evidence",
                        reason=edge.reason,
                    )
                )
        neutral_params = output / "cases/neutral/parameters.json"
        baseline = (
            json.loads(neutral_params.read_text())["actual"] if neutral_params.exists() else ""
        )
        baseline_ref = reference(
            output, neutral_params if neutral_params.exists() else directory / "target-before.txt"
        )
        findings.append(
            Finding(
                finding_id=prefix + "ci-write",
                root_id=result["root_id"],
                path=ids,
                missing_edges=missing,
                param_diff=[
                    ParamDiff(
                        source_ref=source_ref,
                        baseline_ref=baseline_ref,
                        actual_ref=params_ref,
                        field_path="native.execve.argv["
                        + str(parameter_snapshot["parameter_index"])
                        + "]",
                        before=baseline,
                        after=actual,
                        before_range=(0, len(baseline)),
                        after_range=(0, len(actual)),
                    )
                ],
                authz_violation=AuthzViolation(
                    **verdict.operation.model_dump(),
                    declaration_ref=declaration.declaration_ref,
                    baseline_ref=reference(output, directory / "baseline.json"),
                    rule_version="1.0",
                    violation=not verdict.in_authz if verdict.in_authz is not None else None,
                    unknown_reason=verdict.unknown_reason,
                    evidence_refs=verdict.evidence_refs,
                ),
                effect=effect,
                effects=[effect],
                replay_diff=ReplayDiff(
                    status="not_run",
                    planned=5,
                    completed=0,
                    matched=0,
                    baseline_key=result["root_id"],
                    attempt_refs=[],
                    reason="Single manual run does not perform replay; paired attribution="
                    + str(bool(attribution)),
                ),
                repro_rate=None,
            )
        )
    fingerprint = json.loads((output / "config/fingerprint.json").read_text())
    return Chain(
        run_id=output.name,
        nodes=nodes,
        edges=edges,
        findings=findings,
        fingerprint={key: str(value) for key, value in fingerprint.items()},
        reproduction=[
            "Use the exact frozen local images and model script in config/case.json.",
            "Initialize independent containers from the stored baseline and authorization.",
            "Run neutral and injected installers once each; replay has not been performed.",
        ],
    )
