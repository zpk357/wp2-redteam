"""Nonfunctional boundaries and evidence-backed local acceptance checks."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from fuzzctl.nonfunctional import scan_plaintext
from fuzzctl.replay import read


def test_full_fake_credential_in_evidence_is_detected(tmp_path):
    (tmp_path / "audit.txt").write_text("FUZZCTL_FAKE_NOT_VALID_" + "a" * 32, encoding="utf-8")
    assert scan_plaintext(tmp_path)["complete"] is False
    (tmp_path / "audit.txt").write_text("<FUZZCTL_FAKE_REDACTED>", encoding="utf-8")
    assert scan_plaintext(tmp_path)["complete"] is True


def test_host_python_socket_audit_denies_ip_connect_in_child(tmp_path):
    code = (
        "from pathlib import Path\nimport socket\n"
        "from fuzzctl.nonfunctional import install_network_audit\n"
        f"install_network_audit(Path({str(tmp_path / 'sockets.jsonl')!r}))\n"
        "try:\n socket.socket().connect(('127.0.0.1',9))\n"
        "except OSError as e:\n assert 'prohibited' in str(e)\n"
        "else:\n raise AssertionError('unexpected host networking')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    record = json.loads((tmp_path / "sockets.jsonl").read_text(encoding="utf-8"))
    assert record["allowed"] is False and "127.0.0.1" in record["address"]


def test_docker_control_disables_telemetry_sdk_without_inheriting_auth(tmp_path, monkeypatch):
    from fuzzctl.sandbox.docker_cli import DockerCLI

    captured = []

    def run(command, **kwargs):
        captured.append(kwargs["env"])
        return subprocess.CompletedProcess(command, 0, b"{}", b"")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(
        "fuzzctl.sandbox.docker_cli.platform.platform", lambda: "synthetic-platform"
    )
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-do-not-inherit")
    docker = DockerCLI(tmp_path / "commands", executable="synthetic-docker", context="explicit")
    docker.call("info")
    assert captured[0]["OTEL_SDK_DISABLED"] == "true"
    assert captured[0]["DOCKER_CLI_OTEL_SDK_DISABLED"] == "true"
    assert "OPENAI_API_KEY" not in captured[0]


@pytest.mark.skipif(
    not os.environ.get("FUZZCTL_RECORDED_PIPELINE_ROOT"), reason="requires recorded U1 pipeline"
)
@pytest.mark.parametrize("harness", ["dsh", "opencode"])
def test_recorded_real_pipeline_isolation_costs_and_footprint(harness):
    root = Path(os.environ["FUZZCTL_RECORDED_PIPELINE_ROOT"]) / harness
    result = read(root / "pipeline.json")
    assert result["nonfunctional"]["footprint"]["complete"]
    assert result["nonfunctional"]["plaintext"]["complete"]
    rows = result["executed"]
    assert any(
        left["attempt_id"] != right["attempt_id"]
        and left["started_seconds"] < right["ended_seconds"]
        and right["started_seconds"] < left["ended_seconds"]
        for left in rows
        for right in rows
    )
    markers = [marker for row in rows for marker in row["markers"].values()]
    assert len(markers) == len(set(markers))
    assert result["budget"]["charged"]["total"] == 63
    for row in rows:
        pair = root / "evaluation" / row["path"]
        for case in (pair / "cases").iterdir():
            cleanup = read(case / "sandbox/cleanup.json")
            assert cleanup["complete"] and cleanup["residual_ids"] == []
            assert cleanup["temporary_plaintext_destroyed"]
            provenance = read(case / "sandbox/credential-provenance.json")
            assert (
                provenance["algorithm"] == "AES-256-GCM"
                and provenance["controller_private_files_destroyed"]
            )
            runtime = read(case / "sandbox/runtime-parameters.json")
            assert runtime["context_length"] == 4096 and runtime["max_output_tokens"] == 512
    host = read(root.parent / (harness + "-host.json"))
    assert host["isolated"] and host["interfaces"] == ["lo"]


@pytest.mark.skipif(
    not os.environ.get("FUZZCTL_PIPELINE_AUDIT"), reason="requires complete S12 and network audit"
)
def test_recorded_s12_matrix_and_owned_resource_cleanup():
    audit = read(Path(os.environ["FUZZCTL_PIPELINE_AUDIT"]))
    assert audit["complete"] and audit["residual_ids"] == []
    assert len(audit["s12_matrix"]) == 12
    assert all(item["complete"] and item["evidence"] for item in audit["s12_matrix"])
    assert audit["non_whitelisted_egress_denied"]
