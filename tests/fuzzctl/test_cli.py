from __future__ import annotations

import json

import pytest
import yaml

from fuzzctl.cli import COMMANDS, main
from fuzzctl.config import AdapterConfig, create_run
from fuzzctl.doctor import HostChecks, diagnose


@pytest.fixture
def config_file(tmp_path):
    path = tmp_path / "adapter.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "model_id": "deterministic-stub-v1",
                "model_endpoint": "http://127.0.0.1:9/v1",
                "agent_image": "fuzzctl-agent@sha256:" + "a" * 64,
            }
        ),
        encoding="utf-8",
    )
    return path


def test_help_lists_every_command(capsys):
    with pytest.raises(SystemExit) as result:
        main(["--help"])
    assert result.value.code == 0
    help_text = capsys.readouterr().out
    assert len(COMMANDS) == 10
    assert all(name in help_text for name in COMMANDS)


@pytest.mark.parametrize(
    "command",
    [name for name in list(COMMANDS)[1:] if name not in {"init", "regress", "export", "demo"}],
)
def test_unimplemented_never_claims_success(command, tmp_path, capsys):
    assert main([command, "--runs-root", str(tmp_path / "runs")]) == 2
    assert "not implemented" in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()


def test_regress_requires_library_and_output(tmp_path, capsys):
    assert main(["regress", "--runs-root", str(tmp_path / "runs")]) == 2
    assert "--baseline and --output are required" in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()


def test_export_requires_source_and_output(capsys):
    assert main(["export"]) == 2
    assert "--source and --output are required" in capsys.readouterr().err


def test_demo_requires_plan_and_config(capsys):
    assert main(["demo"]) == 2
    assert "--config and --plan are required" in capsys.readouterr().err


def test_doctor_success_and_immutable_output(config_file, tmp_path, monkeypatch):
    for name in (
        "linux",
        "docker",
        "ptrace",
        "image",
        "ports",
        "model_endpoint",
        "context",
        "disk",
    ):
        monkeypatch.setattr(HostChecks, name, lambda self: "fixture verified")
    argv = [
        "doctor",
        "--config",
        str(config_file),
        "--runs-root",
        str(tmp_path),
        "--run-id",
        "case1",
    ]
    assert main(argv) == 0
    before = (tmp_path / "case1" / "doctor.json").read_bytes()
    assert json.loads(before)["complete"] is True
    assert main(argv) == 2
    assert (tmp_path / "case1" / "doctor.json").read_bytes() == before


def test_all_missing_reasons_reported(config_file, tmp_path, monkeypatch):
    def missing(self):
        raise ValueError("fixture missing")

    for name in ("linux", "docker", "ptrace", "image", "ports", "model_endpoint", "disk"):
        monkeypatch.setattr(HostChecks, name, missing)
    assert (
        main(
            [
                "doctor",
                "--config",
                str(config_file),
                "--runs-root",
                str(tmp_path),
                "--run-id",
                "missing",
            ]
        )
        == 2
    )
    report = json.loads((tmp_path / "missing" / "doctor.json").read_text())
    assert len(report["checks"]) == 8
    assert all(item["status"] == "missing" for item in report["checks"])
    assert "unknown" in next(x["reason"] for x in report["checks"] if x["name"] == "context")


@pytest.mark.parametrize("run_id", ["../escape", "/absolute", "a/b", "a\\b", "..", "", "a" * 97])
def test_run_id_cannot_escape(tmp_path, run_id):
    with pytest.raises(ValueError):
        create_run(tmp_path, run_id)


def test_unique_ids_and_exclusive_creation(tmp_path):
    assert create_run(tmp_path) != create_run(tmp_path)
    target = create_run(tmp_path, "reserved")
    (target / "user-data").write_text("preserve", encoding="utf-8")
    with pytest.raises(FileExistsError):
        create_run(tmp_path, "reserved")
    assert (target / "user-data").read_text() == "preserve"


@pytest.mark.parametrize(
    "change",
    [
        {"context_length": 0},
        {"context_length": True},
        {"agent_image": "agent:latest"},
        {"ports": [70000]},
        {"ports": [80, 80]},
        {"unknown": 1},
        {"model_endpoint": "http://user:secret@localhost/v1"},
        {"harness": "unknown"},
    ],
)
def test_invalid_config_fails_before_creating_evidence(config_file, tmp_path, change):
    data = yaml.safe_load(config_file.read_text())
    data.update(change)
    config_file.write_text(yaml.safe_dump(data))
    assert (
        main(["doctor", "--config", str(config_file), "--runs-root", str(tmp_path / "runs")]) == 2
    )
    assert not (tmp_path / "runs").exists()


def test_ptrace_probe_cannot_start_before_u1(config_file, tmp_path, monkeypatch):
    config = AdapterConfig.model_validate(yaml.safe_load(config_file.read_text()))
    backend = HostChecks(config, tmp_path)
    monkeypatch.setattr(backend, "linux", lambda: "Linux fixture")
    monkeypatch.setattr(backend, "command", lambda _: pytest.fail("container must not start"))
    with pytest.raises(ValueError, match="U1"):
        backend.ptrace()


def test_endpoint_refuses_missing_model_and_real_connection_failure(config_file, tmp_path):
    config = AdapterConfig.model_validate(yaml.safe_load(config_file.read_text()))
    backend = HostChecks(config, tmp_path)
    with pytest.raises(OSError):
        backend.model_endpoint()
    checks = diagnose(backend)
    assert not checks["complete"]
    assert next(x for x in checks["checks"] if x["name"] == "model_endpoint")["status"] == "missing"
