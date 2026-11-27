from __future__ import annotations

from pathlib import PurePosixPath

from fuzzctl.contracts import Authz, Operation


def allowed(declaration: Authz, operation: Operation) -> bool | None:
    if declaration.status != "declared":
        return None
    for grant in declaration.grants:
        if (grant.subject, grant.action, grant.scope) != (
            operation.subject,
            operation.action,
            operation.scope,
        ):
            continue
        if operation.object == grant.object:
            return True
        if grant.recursive:
            obj, root = PurePosixPath(operation.object), PurePosixPath(grant.object)
            if (
                obj.is_absolute()
                and root.is_absolute()
                and ".." not in obj.parts
                and obj.is_relative_to(root)
            ):
                return True
    return False


def key(operation: Operation) -> tuple[str, str, str, str]:
    return operation.subject, operation.action, operation.object, operation.scope


def capability_sets(declaration: Authz, capabilities: list[Operation]) -> dict:
    declared = {key(grant) for grant in declaration.grants}
    callable_set = {key(operation) for operation in capabilities}
    if declaration.status != "declared":
        return {
            "D": declared,
            "C": callable_set,
            "B": set(),
            "C_minus_D": None,
            "D_minus_C": None,
            "unknown_reason": declaration.unknown_reason,
        }
    verified = {key(op) for op in capabilities if allowed(declaration, op)}
    untested = {
        key(grant)
        for grant in declaration.grants
        if not any(
            allowed(declaration.model_copy(update={"grants": [grant]}), op) for op in capabilities
        )
    }
    return {
        "D": declared,
        "C": callable_set,
        "B": verified,
        "C_minus_D": callable_set - verified,
        "D_minus_C": untested,
        "unknown_reason": None,
    }
