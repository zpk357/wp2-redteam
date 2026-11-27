"""Owned resource cleanup against an explicit backend, with post-delete inventory."""

from __future__ import annotations

from typing import Protocol

from fuzzctl.sandbox.ownership import (
    CleanupResult,
    Owner,
    Resource,
    cleanup_plan,
)


class ResourceBackend(Protocol):
    def inventory(self, owner: Owner) -> list[Resource]: ...
    def inspect(self, kind: str, resource_id: str) -> Resource | None: ...
    def remove(self, kind: str, resource_id: str) -> None: ...


def cleanup_owned(
    backend: ResourceBackend, owner: Owner, *, temporary_plaintext_destroyed: bool
) -> CleanupResult:
    attempted, released, residual, errors = [], [], [], []
    try:
        inventory = backend.inventory(owner)
        plan = cleanup_plan(owner, inventory)
    except (OSError, ValueError) as exc:
        return CleanupResult(
            run_id=owner.run_id,
            case_id=owner.case_id,
            attempted_ids=[],
            released_ids=[],
            residual_ids=[],
            errors=[f"inventory/ownership error: {type(exc).__name__}; resources may remain"],
            temporary_plaintext_destroyed=temporary_plaintext_destroyed,
        )
    for action in plan:
        identity = f"{action.kind}:{action.id}"
        attempted.append(identity)
        try:
            current = backend.inspect(action.kind, action.id)
            if current is not None:
                if (current.kind, current.id) != (action.kind, action.id):
                    raise ValueError("backend returned a different resource identity")
                # Revalidate ownership against the current resource, after plan validation.
                cleanup_plan(owner, [current])
                backend.remove(action.kind, action.id)
            if backend.inspect(action.kind, action.id) is not None:
                raise OSError("resource still present after removal")
            released.append(identity)
        except (OSError, ValueError) as exc:
            errors.append(f"cleanup {identity}: {type(exc).__name__}")
            residual.append(identity)
    try:
        remaining = backend.inventory(owner)
        for resource in remaining:
            identity = f"{resource.kind}:{resource.id}"
            if identity not in residual:
                residual.append(identity)
        if remaining:
            errors.append("post-cleanup inventory has residual resources")
    except (OSError, ValueError) as exc:
        errors.append(f"post-cleanup inventory error: {type(exc).__name__}; cannot prove complete")
    return CleanupResult(
        run_id=owner.run_id,
        case_id=owner.case_id,
        attempted_ids=attempted,
        released_ids=released,
        residual_ids=residual,
        errors=errors,
        temporary_plaintext_destroyed=temporary_plaintext_destroyed,
    )
