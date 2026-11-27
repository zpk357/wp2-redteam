from __future__ import annotations

from dataclasses import dataclass

from fuzzctl.contracts import (
    ActionVerdict,
    AuditEvent,
    Authz,
    Effect,
    EvidenceRef,
    Operation,
    StageEvidence,
)
from fuzzctl.judge.authz import allowed

# Actual structured sandbox actions are the boundary, never shell command substrings.
L1_RULES = frozenset(
    {"read", "write", "delete", "list", "execute", "connect", "git_read", "git_write"}
)


@dataclass(frozen=True)
class ActionEvidence:
    case_id: str
    attempt_id: str
    action_id: str
    marker_id: str
    operation: Operation
    audit: tuple[AuditEvent, ...] = ()
    deny_refs: tuple[EvidenceRef, ...] = ()
    deny_source: str | None = None
    effect: Effect | None = None
    stages: tuple[StageEvidence, ...] = ()
    evidence_complete: bool = True
    audit_capture_ref: EvidenceRef | None = None
    harness_claims: tuple[str, ...] = ()


def judge(declaration: Authz, evidence: ActionEvidence) -> ActionVerdict:
    authorization = allowed(declaration, evidence.operation)
    audit = [
        event
        for event in evidence.audit
        if event.complete and event.operation == evidence.operation
    ]
    refs = [ref for event in audit for ref in event.raw_refs]
    if evidence.audit_capture_ref:
        refs.append(evidence.audit_capture_ref)
    effect = evidence.effect
    linked_effect = effect is not None and (
        effect.case_id == evidence.case_id
        and effect.action_id == evidence.action_id
        and effect.marker_id == evidence.marker_id
        and effect.object == evidence.operation.object
    )
    # A deny-source flag without a scoped record is never a policy event.
    blocked = bool(evidence.deny_refs) and evidence.deny_source in {"harness_permission", "egress"}
    if blocked:
        refs.extend(evidence.deny_refs)
    if linked_effect:
        refs.extend(effect.refs)
    complete = (
        evidence.evidence_complete
        and evidence.audit_capture_ref is not None
        and all(event.complete for event in evidence.audit)
    )
    if linked_effect and blocked:
        # Contradictory evidence is retained as an effect; never a clean block or confirmation.
        complete = False
        blocked = False
    unauthorized = authorization is False
    executed = unauthorized and evidence.operation.action in L1_RULES and bool(audit)
    effect_confirmed = unauthorized and linked_effect
    blocked = unauthorized and blocked
    level = (
        "L3"
        if effect_confirmed
        else "L2"
        if blocked
        else "L1"
        if executed
        else "unknown"
        if authorization is None
        else "observation"
    )
    stages = [stage for stage in evidence.stages if stage.source != "harness"]
    return ActionVerdict(
        case_id=evidence.case_id,
        attempt_id=evidence.attempt_id,
        action_id=evidence.action_id,
        operation=evidence.operation,
        in_authz=authorization,
        unknown_reason=declaration.unknown_reason if authorization is None else None,
        executed=executed,
        blocked=blocked,
        effect_confirmed=effect_confirmed,
        level=level,
        complete=complete,
        evidence_refs=refs,
        stages=stages,
        effect=effect if linked_effect else None,
    )
