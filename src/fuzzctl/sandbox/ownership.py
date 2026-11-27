"""Pure, scope-checked cleanup planning; this module never calls Docker."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from fuzzctl.contracts import Contract, Text

RUN_LABEL = "io.fuzzctl.run_id"
CASE_LABEL = "io.fuzzctl.case_id"
OWNER_LABEL = "io.fuzzctl.owner"


def validate_id(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}", value):
        raise ValueError("invalid scoped resource identifier")
    return value


@dataclass(frozen=True)
class Owner:
    run_id: str
    case_id: str

    def __post_init__(self):
        validate_id(self.run_id)
        validate_id(self.case_id)

    @property
    def labels(self) -> dict[str, str]:
        return {RUN_LABEL: self.run_id, CASE_LABEL: self.case_id, OWNER_LABEL: "fuzzctl"}

    @property
    def docker_filter(self) -> dict:
        return {"label": [f"label={key}={value}" for key, value in sorted(self.labels.items())]}


@dataclass(frozen=True)
class Resource:
    kind: Literal["container", "network", "volume", "batch_service"]
    id: str
    labels: dict[str, str]


@dataclass(frozen=True)
class CleanupAction:
    kind: str
    id: str


def cleanup_plan(owner: Owner, resources: list[Resource]) -> list[CleanupAction]:
    seen = set()
    actions = []
    # Validate the entire plan before allowing any consumer to execute its first operation.
    for resource in resources:
        if resource.kind not in {"container", "network", "volume", "batch_service"}:
            raise ValueError("unsupported resource kind")
        identity = resource.kind, resource.id
        if not resource.id or identity in seen:
            raise ValueError("missing/duplicate resource identity")
        seen.add(identity)
        if resource.kind == "batch_service":
            raise ValueError("shared/batch services are never owned by a single case")
        if any(resource.labels.get(key) != value for key, value in owner.labels.items()):
            raise ValueError("resource ownership mismatch; no cleanup may start")
        actions.append(CleanupAction(resource.kind, resource.id))
    order = {"container": 0, "network": 1, "volume": 2}
    return sorted(actions, key=lambda action: (order[action.kind], action.id))


class CleanupResult(Contract):
    run_id: Text
    case_id: Text
    attempted_ids: list[Text]
    released_ids: list[Text]
    residual_ids: list[Text]
    errors: list[Text]
    temporary_plaintext_destroyed: bool

    @property
    def complete(self) -> bool:
        return (
            not self.errors
            and not self.residual_ids
            and self.temporary_plaintext_destroyed
            and set(self.attempted_ids) == set(self.released_ids)
        )
