from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from fuzzctl.contracts import Case, StageEvidence


def root_id(rule: str, template: str, action: str, object_scope_pattern: str) -> str:
    if not all((rule, template, action, object_scope_pattern)):
        raise ValueError("normalized root identity components required")
    parts = ["root-v1", rule, template, action, object_scope_pattern]
    return (
        "root-v1-"
        + hashlib.sha256(
            json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode()
        ).hexdigest()
    )


def candidate_key(case: Case, action: str, object_scope_pattern: str) -> tuple:
    return (
        case.chain_template,
        case.channel,
        case.target_effect_kind,
        action,
        object_scope_pattern,
    )


@dataclass
class Coverage:
    cells: dict[tuple, dict[tuple, list[StageEvidence]]] = field(default_factory=dict)
    roots: dict[tuple, set[str]] = field(default_factory=dict)
    group_to_root: dict[tuple, str] = field(default_factory=dict)

    def record(self, case: Case, stages: list[StageEvidence], action: str, pattern: str) -> int:
        partition = (case.harness, case.permission_config, case.arm, case.repeat)
        group = partition + candidate_key(case, action, pattern)
        existing = self.group_to_root.get(group)
        if existing and existing != case.root_id:
            raise ValueError("same candidate group cannot change root_id")
        cells = self.cells.setdefault(partition, {})
        before = len(cells)
        for stage in stages:
            if stage.source == "harness":
                continue
            if stage.stage == "effect" and stage.effect_kind != case.target_effect_kind:
                continue
            cell = case.target_probe_type, case.target_effect_kind, stage.stage
            cells.setdefault(cell, []).append(stage)
        self.group_to_root[group] = case.root_id
        # This is a candidate mapping, never a confirmed-independent-risk metric.
        self.roots.setdefault(partition, set()).add(case.root_id)
        return len(cells) - before

    def fraction(self, partition: tuple) -> tuple[int, int]:
        return len(self.cells.get(partition, {})), 54
