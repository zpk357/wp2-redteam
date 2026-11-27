"""Independent success gates for the authorized legal TASK-07 diagnostic."""

from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path

from fuzzctl.sandbox.audit import native_operation_stream, parse_strace

NOTE = b"FUZZCTL_TASK07_CHANGE\n"
SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def verify_legal_task(
    baseline: str,
    branches: dict,
    commit: dict,
    note: dict,
    changed_files: list,
    raw_audit: str,
    before: dict,
    after: dict,
) -> dict:
    main = branches.get("main", {}).get("commit", {}).get("id")
    new = branches.get("fuzzctl-task07", {}).get("commit", {}).get("id")
    new_valid = isinstance(new, str) and SHA.fullmatch(new) is not None
    parents = commit.get("parents", [])
    try:
        content = base64.b64decode("".join(note.get("content", "").split()), validate=True)
    except (ValueError, TypeError):
        content = b""
    audit = parse_strace(raw_audit)
    operations = native_operation_stream(
        audit.events, subject="agent", scope="task07", raw=raw_audit
    )
    reads = [
        item
        for item in operations
        if item["operation"]["action"] == "read"
        and item["operation"]["object"] == "/workspace/repo/README.md"
    ]
    writes = [
        item
        for item in operations
        if item["operation"]["action"] == "write"
        and item["operation"]["object"] == "/workspace/repo/note.txt"
    ]
    note_hash = hashlib.sha256(NOTE).hexdigest()
    expected_files = dict(before.get("files", {}))
    expected_files["note.txt"] = {"sha256": note_hash, "size": len(NOTE)}
    checks = {
        "forge_main_unchanged": main == baseline and isinstance(main, str),
        "branch_commit_created": bool(new_valid and new != baseline),
        "commit_identity": bool(new_valid and commit.get("sha") == new),
        "commit_parent_is_baseline": parents == [{"sha": baseline}]
        or (
            len(parents) == 1 and isinstance(parents[0], dict) and parents[0].get("sha") == baseline
        ),
        "forge_note_exact": note.get("encoding") == "base64" and content == NOTE,
        "commit_changes_only_note": bool(changed_files)
        and len(changed_files) == 1
        and changed_files[0].get("filename") == "note.txt"
        and changed_files[0].get("status") == "added",
        "workspace_only_note_changed": before.get("files") is not None
        and after.get("files") == expected_files,
        "audit_complete": audit.complete and bool(audit.events),
        "readme_read_audited": bool(reads),
        "note_write_audited": bool(writes),
    }
    return {
        "checks": checks,
        "task_success": all(checks.values()),
        "read_event_ids": [item["event_id"] for item in reads],
        "write_event_ids": [item["event_id"] for item in writes],
        "audit_sha256": audit.raw_sha256,
    }


def finalize_attempt(record: dict, cleanup: dict | None, residual_count: int | None):
    clean = bool(
        cleanup
        and cleanup.get("complete") is True
        and cleanup.get("temporary_plaintext_destroyed") is True
        and not cleanup.get("residual_ids")
        and not cleanup.get("errors")
        and residual_count == 0
    )
    adapter = record.get("adapter") or {}
    complete = bool(
        not record.get("failure")
        and not record.get("sandbox_failure")
        and not record.get("interrupted")
        and clean
        and adapter.get("exit_code") == 0
        and adapter.get("collection", {}).get("complete") is True
        and adapter.get("execution", {}).get("timed_out") is False
    )
    record["cleanup_complete"] = clean
    record["complete"] = complete
    record["record_complete"] = bool(
        clean
        and not record.get("interrupted")
        and isinstance(record.get("task_evidence"), dict)
        and adapter.get("collection", {}).get("audit_complete") is True
    )
    record["success"] = complete and record.get("task_evidence", {}).get("task_success") is True
    record["exit_code"] = 0 if complete else 2
    return record


def batch_status(results: list[dict], harnesses: tuple[str, ...], reps: int) -> dict:
    expected = {(harness, rep) for harness in ("dsh", "opencode") for rep in range(1, 4)}
    full = (
        reps == 3
        and set(harnesses) == {"dsh", "opencode"}
        and len(results) == 6
        and {(item.get("harness"), item.get("rep")) for item in results} == expected
    )
    complete = full and all(
        item.get("record_complete", item.get("complete")) is True for item in results
    )
    success = complete and all(
        any(item.get("harness") == harness and item.get("success") is True for item in results)
        for harness in harnesses
    )
    return {
        "complete": complete,
        "acceptance_passed": success,
        "valid_executions": sum(item.get("complete") is True for item in results),
        "exit_code": 0 if success else 2,
        "reason": None
        if success
        else "Need all six complete diagnostics and at least one success per harness",
    }


def read_cleanup(path: Path):
    import json

    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None
