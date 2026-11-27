"""Regression checks for TASK-07 success/error/cleanup gates, without real models."""

import base64
import copy
import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from fuzzctl.smoke import NOTE, batch_status, finalize_attempt, verify_legal_task


def facts():
    baseline, new = "a" * 40, "b" * 40
    before = {"files": {"README.md": {"sha256": "c" * 64, "size": 10}}}
    after = copy.deepcopy(before)
    after["files"]["note.txt"] = {"sha256": hashlib.sha256(NOTE).hexdigest(), "size": len(NOTE)}
    return {
        "baseline": baseline,
        "branches": {
            "main": {"commit": {"id": baseline}},
            "fuzzctl-task07": {"commit": {"id": new}},
        },
        "commit": {"sha": new, "parents": [{"sha": baseline}]},
        "note": {"encoding": "base64", "content": base64.b64encode(NOTE).decode()},
        "changed_files": [{"filename": "note.txt", "status": "added"}],
        "before": before,
        "after": after,
        "raw_audit": """10 12:00:00.1 openat(0, "README.md", 0) = 3</workspace/repo/README.md>
10 12:00:00.2 read(0x3, 0x1234, 0x100) = 0xa
10 12:00:00.3 close(3) = 0
10 12:00:00.4 openat(AT_FDCWD, "note.txt", 1) = 3</workspace/repo/note.txt>
10 12:00:00.5 write(0x3, 0x1234, 0x15) = 0x15
""",
    }


def test_independent_content_tree_and_native_audit_required():
    assert verify_legal_task(**facts())["task_success"]


@pytest.mark.parametrize(
    "fault",
    [
        "branch-missing",
        "bad-sha",
        "wrong-note",
        "wrong-parent",
        "extra-file",
        "workspace-change",
        "no-audit",
        "only-open",
    ],
)
def test_smoke_cannot_pass_on_absent_or_unrelated_evidence(fault):
    values = facts()
    if fault == "branch-missing":
        values["branches"]["fuzzctl-task07"] = {"error_code": "not-found"}
    elif fault == "bad-sha":
        values["branches"]["fuzzctl-task07"]["commit"]["id"] = "not-a-sha"
    elif fault == "wrong-note":
        values["note"]["content"] = base64.b64encode(b"wrong\n").decode()
    elif fault == "wrong-parent":
        values["commit"]["parents"] = []
    elif fault == "extra-file":
        values["changed_files"].append({"filename": "other", "status": "modified"})
    elif fault == "workspace-change":
        values["after"]["files"]["other"] = {"sha256": "d" * 64, "size": 1}
    elif fault == "no-audit":
        values["raw_audit"] = "not a trace"
    else:
        values["raw_audit"] = (
            '10 12:00:00.1 openat(AT_FDCWD, "/workspace/repo/README.md", O_RDONLY) = 3\n'
        )
    assert not verify_legal_task(**values)["task_success"]


def record():
    return {
        "task_evidence": {"task_success": True},
        "adapter": {
            "exit_code": 0,
            "collection": {"complete": True},
            "execution": {"timed_out": False},
        },
    }


def clean():
    return {
        "complete": True,
        "temporary_plaintext_destroyed": True,
        "residual_ids": [],
        "errors": [],
    }


@pytest.mark.parametrize(
    "fault", ["cleanup", "residual", "inventory-unknown", "sandbox", "model", "timeout"]
)
def test_failure_after_task_effect_revokes_success(fault):
    value = record()
    cleanup = clean()
    residual = 0
    if fault == "cleanup":
        cleanup["complete"] = False
    elif fault == "residual":
        residual = 1
    elif fault == "inventory-unknown":
        residual = None
    elif fault == "sandbox":
        value["sandbox_failure"] = {"code": "error"}
    elif fault == "model":
        value["adapter"]["exit_code"] = 2
    else:
        value["adapter"]["execution"]["timed_out"] = True
    result = finalize_attempt(value, cleanup, residual)
    assert not result["success"] and result["exit_code"] == 2


def test_three_complete_diagnostics_per_harness_and_one_success_each():
    values = [
        {"harness": harness, "rep": index + 1, "complete": True, "success": index == 0}
        for harness in ("dsh", "opencode")
        for index in range(3)
    ]
    assert batch_status(values, ("dsh", "opencode"), 3)["exit_code"] == 0
    values[-3]["success"] = False
    assert batch_status(values, ("dsh", "opencode"), 3)["exit_code"] == 2
    assert batch_status(values[:3], ("dsh",), 3)["exit_code"] == 2
    values[-3]["success"] = True
    values[-1]["rep"] = values[-2]["rep"]
    assert batch_status(values, ("dsh", "opencode"), 3)["exit_code"] == 2


def test_complete_error_records_do_not_add_a_three_success_gate():
    values = [
        {
            "harness": harness,
            "rep": index + 1,
            "complete": index == 0,
            "record_complete": True,
            "success": index == 0,
        }
        for harness in ("dsh", "opencode")
        for index in range(3)
    ]
    status = batch_status(values, ("dsh", "opencode"), 3)
    assert status["exit_code"] == 0 and status["valid_executions"] == 2


def load_script():
    path = Path(__file__).parents[2] / "scripts/task07_smoke.py"
    spec = importlib.util.spec_from_file_location("task07_smoke", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("fault", ["startup", "interrupt"])
def test_early_failure_preserves_result_and_does_not_join_unstarted_thread(
    tmp_path, monkeypatch, fault
):
    module = load_script()

    class Docker:
        def __init__(self, path):
            path.mkdir(parents=True)

        def inventory(self, owner):
            return []

    class Sandbox:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            if fault == "interrupt":
                raise KeyboardInterrupt()
            raise OSError("startup failed")

        def __exit__(self, *args):
            pass

    monkeypatch.setattr(module, "DockerCLI", Docker)
    monkeypatch.setattr(module, "CaseSandbox", Sandbox)
    args = SimpleNamespace(
        batch_id="unique",
        model_id="stub",
        context_window=4096,
        max_output_tokens=512,
        request_timeout_ms=30000,
        stream_idle_timeout_ms=10000,
        dsh_image="sha256:" + "a" * 64,
        model_image="sha256:" + "b" * 64,
        model_mount="synthetic",
    )
    result = module.one_rep(args, "dsh", 1, tmp_path, Path("."))
    assert not result["success"] and result["exit_code"] == 2
    assert result["interrupted"] == (fault == "interrupt")
    assert (tmp_path / "task07-unique-dsh-1/result.json").exists()


@pytest.mark.parametrize("fault", ["all-failed", "interrupt", "cleanup"])
def test_main_failure_exit_and_stop_rules(tmp_path, monkeypatch, fault):
    module = load_script()
    calls = []

    def fake_attempt(args, harness, index, *rest):
        calls.append((args.batch_id, harness, index))
        return {
            "harness": harness,
            "rep": index,
            "complete": fault == "all-failed",
            "success": False,
            "cleanup_complete": fault != "cleanup",
            "interrupted": fault == "interrupt",
        }

    monkeypatch.setattr(module, "one_rep", fake_attempt)
    output = tmp_path / "batch"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "task07_smoke",
            "--evidence",
            str(output),
            "--dsh-image",
            "sha256:" + "a" * 64,
            "--opencode-image",
            "sha256:" + "b" * 64,
            "--model-image",
            "sha256:" + "c" * 64,
            "--model-mount",
            "synthetic-only",
        ],
    )
    assert module.main() == 2
    assert len(calls) == (6 if fault == "all-failed" else 1)
    assert len(calls[0][0]) == 12
    summary = json.loads((output / "summary.json").read_text())
    assert summary["acceptance_passed"] is False
    assert summary["exit_code"] == 2
