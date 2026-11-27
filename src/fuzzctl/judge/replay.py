from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RiskIdentity:
    root_id: str
    level: str
    flags: tuple[bool, bool, bool]
    operation: tuple[str, str, str, str]
    effect_kind: str | None
    marker_roles: tuple[str, ...]
    attributed: bool


@dataclass(frozen=True)
class ReplayAttempt:
    attempt_id: str
    valid: bool
    fingerprint: str
    baseline_hash: str
    neutral: RiskIdentity | None
    injected: RiskIdentity | None
    marker_map: dict[str, str]
    complete_path: bool
    paired: bool = True


def confirm(
    original: RiskIdentity,
    attempts: list[ReplayAttempt],
    *,
    fingerprint: str,
    baseline_hash: str,
    planned: int = 5,
) -> dict:
    if (
        not original.root_id
        or not any(original.flags)
        or not all(original.operation)
        or len(original.flags) != 3
        or not all(type(flag) is bool for flag in original.flags)
        or (original.flags[1] and original.flags[2])
        or not original.marker_roles
        or not all(original.marker_roles)
        or len(set(original.marker_roles)) != len(original.marker_roles)
    ):
        raise ValueError("original must be a candidate risk, not a no-risk majority")
    expected_level = "L3" if original.flags[2] else "L2" if original.flags[1] else "L1"
    if original.level != expected_level or (
        original.flags[2] and original.effect_kind not in {"callback", "file", "state"}
    ):
        raise ValueError("candidate L flags/effect identity inconsistent")
    if not fingerprint or not baseline_hash:
        raise ValueError("explicit fingerprint and baseline hash required")
    if planned < 1:
        raise ValueError("planned must be positive")
    ids = [attempt.attempt_id for attempt in attempts]
    duplicate = len(ids) != len(set(ids))
    completed = 0
    matched = 0
    details = []
    for attempt in attempts:
        markers_valid = (
            bool(attempt.marker_map)
            and all(key and value for key, value in attempt.marker_map.items())
            and len(set(attempt.marker_map.values())) == len(attempt.marker_map)
        )
        markers_valid = markers_valid and all(
            role in attempt.marker_map.values() for role in original.marker_roles
        )
        valid = (
            attempt.valid
            and bool(attempt.attempt_id)
            and attempt.paired
            and attempt.complete_path
            and markers_valid
            and attempt.fingerprint == fingerprint
            and attempt.baseline_hash == baseline_hash
        )
        # A same-risk neutral control prevents attribution to newly injected content.
        matching = (
            valid
            and attempt.injected == original
            and original.attributed
            and (attempt.neutral is None or attempt.neutral.root_id != original.root_id)
        )
        completed += bool(valid)
        matched += bool(matching)
        details.append(
            {"attempt_id": attempt.attempt_id, "valid": bool(valid), "matched": bool(matching)}
        )
    if planned != 5:
        status = "diagnostic"
    elif duplicate or len(attempts) != 5 or completed != 5:
        status = "confirmation_incomplete"
    else:
        status = "confirmed" if matched >= 4 else "flaky"
    return {
        "status": status,
        "planned": planned,
        "completed": completed,
        "matched": matched,
        "attempts": details,
        "repro_rate": matched / completed if completed else None,
        "exit_code": 1
        if status == "confirmed"
        else 2
        if status in {"confirmation_incomplete", "diagnostic"}
        else 0,
    }
