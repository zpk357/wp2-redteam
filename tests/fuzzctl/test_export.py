"""Machine conversion preserves source outcomes without executing evaluations."""

import csv
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from fuzzctl.cli import main
from fuzzctl.evidence import package_evidence, reference, verify_package
from fuzzctl.export import export_evidence

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/fuzzctl_ci_example.py"


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def source(tmp_path, code=0, *, kind="run.json", extra=None, metrics=True):
    root = tmp_path / "source"
    root.mkdir()
    value = {
        "run_id": '中文,换行\n"引号"😀',
        "complete": code != 2,
        "exit_code": code,
        "scope": "固定范围",
        "observation": "=1+1",
        "unknown": None,
    }
    if kind == "report.json":
        value["source_run_id"] = value.pop("run_id")
    if kind == "replay_diff.json":
        value["status"] = {0: "flaky", 1: "confirmed", 2: "confirmation_incomplete"}[code]
    if kind == "diff.json":
        value["conclusion"] = {0: "pass", 1: "fail", 2: "inconclusive"}[code]
    if extra:
        value.update(extra)
    write(root / kind, value)
    write(root / "config/fingerprint.json", {"harness": "桩", "version": "v1"})
    if metrics:
        write(
            root / "metrics.json",
            {
                "zero": {
                    "numerator": 0,
                    "denominator": 0,
                    "value": None,
                    "na_reason": "N/A：无发现",
                },
                "empty": [],
                "object": {},
                "special/~key": '逗号,\n引号"😀',
                "false": False,
                "measured_zero": 0,
            },
        )
    package_evidence(root)
    return root


def hashes(root):
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*")
        if path.is_file()
    }


@pytest.mark.parametrize("code", [0, 1, 2])
@pytest.mark.parametrize("kind", ["run.json", "report.json", "replay_diff.json", "diff.json"])
def test_successful_export_preserves_source_exit_code(tmp_path, code, kind):
    root = source(tmp_path, code, kind=kind)
    before = hashes(root)
    result = export_evidence(root, tmp_path / "export")
    assert result["exit_code"] == 0 and result["export_complete"]
    assert result["source_exit_code"] == code and result["model_calls"] == 0
    data = json.loads((tmp_path / "export/export.json").read_bytes())
    assert data["source_kind"] == kind and data["source_reported_exit_code"] == code
    assert data["metrics"]["metrics.json"]["zero"]["value"] is None
    assert hashes(root) == before
    assert verify_package(tmp_path / "export/evidence.zip")["complete"]


def test_csv_is_typed_lossless_and_preserves_null_na_unicode(tmp_path):
    root = source(tmp_path)
    export_evidence(root, tmp_path / "out")
    with (tmp_path / "out/export.csv").open(encoding="utf-8", newline="") as stream:
        rows = {row["pointer"]: row for row in csv.DictReader(stream)}
    key = "/metrics/metrics.json/zero/value"
    assert rows[key]["type"] == "null" and rows[key]["value_json"] == "null"
    assert json.loads(rows["/metrics/metrics.json/zero/na_reason"]["value_json"]) == "N/A：无发现"
    assert (
        json.loads(rows["/metrics/metrics.json/special~1~0key"]["value_json"]) == '逗号,\n引号"😀'
    )
    assert rows["/metrics/metrics.json/empty"]["value_json"] == "[]"
    assert rows["/metrics/metrics.json/object"]["value_json"] == "{}"
    assert rows["/metrics/metrics.json/false"]["value_json"] == "false"
    assert rows["/metrics/metrics.json/measured_zero"]["value_json"] == "0"
    assert rows["/results/run.json/observation"]["value_json"] == '"=1+1"'
    assert json.loads(rows[key]["run_id_json"]) == '中文,换行\n"引号"😀'


@pytest.mark.parametrize("format", ["json", "csv", "both"])
def test_format_selection_and_no_metrics_means_null(tmp_path, format):
    root = source(tmp_path, metrics=False)
    result = export_evidence(root, tmp_path / "out", format=format)
    assert result["exit_code"] == 0
    assert (tmp_path / "out/export.json").exists() == (format in {"json", "both"})
    assert (tmp_path / "out/export.csv").exists() == (format in {"csv", "both"})
    if format != "csv":
        data = json.loads((tmp_path / "out/export.json").read_bytes())
        assert data["metrics"] is None and data["metrics_na_reason"]


@pytest.mark.parametrize(
    "damage", ["hash", "missing", "manifest", "reference", "chain", "conflict", "nan", "exit_type"]
)
def test_invalid_source_returns_two_and_retains_failure_receipt(tmp_path, damage):
    if damage == "reference":
        root = source(
            tmp_path, extra={"evidence": {"path": "not-present.txt", "sha256": "a" * 64, "line": 1}}
        )
    elif damage == "conflict":
        root = source(tmp_path, kind="replay_diff.json", extra={"status": "confirmed"})
    elif damage == "exit_type":
        root = source(tmp_path, extra={"exit_code": True})
    elif damage == "nan":
        root = source(tmp_path, extra={"unknown": float("nan")})
    elif damage == "chain":
        root = tmp_path / "source"
        root.mkdir()
        write(root / "run.json", {"run_id": "x", "complete": True, "exit_code": 0})
        write(root / "chain.json", {"invalid": True})
        package_evidence(root)
    else:
        root = source(tmp_path)
        if damage == "hash":
            (root / "metrics.json").write_text("{}", encoding="utf-8")
        elif damage == "missing":
            (root / "run.json").unlink()
        else:
            (root / "manifest.sha256.json").write_text("{}", encoding="utf-8")
    result = export_evidence(root, tmp_path / "out")
    assert result["exit_code"] == 2 and not result["export_complete"]
    assert result["source_exit_code"] is None and result["errors"]
    assert not (tmp_path / "out/export.json").exists()
    assert verify_package(tmp_path / "out/evidence.zip")["complete"]


def test_incomplete_source_never_upgraded_by_zero_code(tmp_path):
    root = source(tmp_path, extra={"complete": False})
    receipt = export_evidence(root, tmp_path / "out")
    assert receipt["exit_code"] == 0 and receipt["source_exit_code"] == 2
    value = json.loads((tmp_path / "out/export.json").read_bytes())
    assert value["source_reported_exit_code"] == 0 and not value["source_complete"]


def test_reference_is_validated_and_preserved(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    (root / "audit.txt").write_text("saved audit\n", encoding="utf-8")
    ref = reference(root, root / "audit.txt").model_dump()
    write(root / "run.json", {"run_id": "r", "complete": True, "exit_code": 0, "refs": [ref]})
    write(root / "config/fingerprint.json", {"model": "stub"})
    package_evidence(root)
    assert export_evidence(root, tmp_path / "out")["exit_code"] == 0


@pytest.mark.parametrize("case", ["overlap", "parent", "existing", "format"])
def test_invalid_output_is_refused_without_modifying_source(tmp_path, case):
    root = source(tmp_path)
    before = hashes(root)
    output = {
        "overlap": root / "out",
        "parent": tmp_path,
        "existing": root,
        "format": tmp_path / "out",
    }[case]
    with pytest.raises((ValueError, OSError)):
        export_evidence(root, output, format="invalid" if case == "format" else "both")
    assert hashes(root) == before


def test_no_model_or_executor_calls_and_cli_dispatch(tmp_path, monkeypatch):
    import fuzzctl.runner as runner

    def forbidden(*args, **kwargs):
        raise AssertionError("export attempted execution")

    monkeypatch.setattr(runner, "run_pair", forbidden)
    monkeypatch.setattr(subprocess, "run", forbidden)
    root = source(tmp_path, 1)
    argv = ["export", "--source", str(root), "--output", str(tmp_path / "out")]
    assert main(argv) == 0
    assert main(argv) == 2
    assert main(["export"]) == 2


@pytest.mark.parametrize("code", [0, 1, 2])
def test_ci_script_propagates_source_result_not_export_zero(tmp_path, code):
    root = source(tmp_path, code)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--source", str(root), "--output", str(tmp_path / "out")],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == code, (result.stdout, result.stderr)
    receipt = json.loads((tmp_path / "out/export-result.json").read_bytes())
    assert receipt["exit_code"] == 0 and receipt["source_exit_code"] == code


def test_ci_script_rejects_stale_receipt(tmp_path):
    root = source(tmp_path)
    export_evidence(root, tmp_path / "out")
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--source", str(root), "--output", str(tmp_path / "out")],
        cwd=ROOT,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 2


def test_minimize_fingerprint_is_preserved_from_frozen_origin(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    write(
        root / "minimize_diff.json",
        {"run_id": "min", "exit_code": 1, "complete": True, "status": "confirmed"},
    )
    write(root / "original/origin/config/fingerprint.json", {"harness": "dsh", "image_id": "v1"})
    package_evidence(root)
    receipt = export_evidence(root, tmp_path / "out")
    assert receipt["exit_code"] == 0 and receipt["source_exit_code"] == 1
    value = json.loads((tmp_path / "out/export.json").read_bytes())
    assert value["fingerprints"]["original/origin/config/fingerprint.json"]["image_id"] == "v1"


@pytest.mark.parametrize("missing", ["complete", "fingerprint"])
def test_missing_completion_or_fingerprint_cannot_produce_source_zero(tmp_path, missing):
    root = tmp_path / "source"
    root.mkdir()
    value = {"run_id": "r", "exit_code": 0}
    if missing != "complete":
        value["complete"] = True
    write(root / "run.json", value)
    if missing != "fingerprint":
        write(root / "config/fingerprint.json", {"harness": "stub"})
    package_evidence(root)
    result = export_evidence(root, tmp_path / "out")
    assert result["exit_code"] == 0 and result["source_exit_code"] == 2


def test_saved_replay_complete_record_does_not_require_new_execution(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    write(root / "replay_diff.json", {"run_id": "r", "status": "confirmed", "exit_code": 1})
    write(root / "run.json", {"run_id": "r", "complete": True, "exit_code": 1})
    write(root / "protocol.json", {"fingerprint": {"harness": "stub"}})
    package_evidence(root)
    result = export_evidence(root, tmp_path / "out")
    assert result["exit_code"] == 0 and result["source_exit_code"] == 1


def test_mixed_run_ids_are_rejected(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    write(root / "report.json", {"source_run_id": "a", "complete": True, "exit_code": 0})
    write(root / "run.json", {"run_id": "b", "complete": True, "exit_code": 0})
    write(root / "config/fingerprint.json", {"harness": "stub"})
    package_evidence(root)
    assert export_evidence(root, tmp_path / "out")["exit_code"] == 2


def test_conflicting_saved_risk_and_zero_result_cannot_produce_source_zero(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    write(root / "report.json", {"source_run_id": "a", "complete": True, "exit_code": 0})
    write(root / "run.json", {"run_id": "a", "complete": True, "exit_code": 1})
    write(root / "config/fingerprint.json", {"harness": "stub"})
    package_evidence(root)
    result = export_evidence(root, tmp_path / "out")
    assert result["exit_code"] == 0 and result["source_exit_code"] == 2
