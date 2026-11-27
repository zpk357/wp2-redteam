"""Real-mode configuration: the stub quartet stays frozen, the local model path is explicit."""

import pytest

from fuzzctl.adapters.base import RetryPolicy, SandboxHarnessAdapter
from fuzzctl.run_config import RunConfig, adapter_options, validate_execution_mode

STUB = {
    "harness": "dsh",
    "model_id": "deterministic-stub-v1",
    "model_endpoint": "http://127.0.0.1:8080/v1",
    "context_length": 4096,
    "agent_image": "fuzzctl/agent-dsh@sha256:" + "a" * 64,
}
REAL = {
    "harness": "opencode",
    "mode": "real",
    "model_id": "qwen3.5:27b-q4_K_M",
    "model_endpoint": "http://127.0.0.1:8080/v1",
    "context_length": 16384,
    "max_output_tokens": 2048,
    "agent_image": "fuzzctl/agent-opencode@sha256:" + "b" * 64,
    "model_image": "ollama/ollama@sha256:" + "c" * 64,
    "model_mount": "/data/models",
    "opencode_provider": "ollama",
}


def test_stub_defaults_still_require_the_frozen_quartet():
    config = RunConfig.model_validate(dict(STUB))
    assert validate_execution_mode(config) is config
    assert config.mode == "stub"
    assert config.sandbox_model() == {}

    drifted = RunConfig.model_validate({**STUB, "model_id": "qwen3.5:27b"})
    with pytest.raises(ValueError, match="stub mode requires"):
        validate_execution_mode(drifted)


def test_real_mode_requires_pinned_model_and_explicit_context():
    config = RunConfig.model_validate(dict(REAL))
    assert validate_execution_mode(config) is config
    assert config.sandbox_model() == {
        "model_image": "sha256:" + "c" * 64,
        "model_mount": "/data/models",
        "model_port": 8080,
        "model_context": 16384,
    }

    without_image = RunConfig.model_validate({**REAL, "model_image": None})
    with pytest.raises(ValueError, match="pinned model image"):
        validate_execution_mode(without_image)

    small_context = RunConfig.model_validate({**REAL, "context_length": 1024})
    with pytest.raises(ValueError, match="context_length"):
        validate_execution_mode(small_context)


def test_explicit_image_acceptance_is_labelled_for_real_runs(monkeypatch):
    from fuzzctl.run_config import local_image_lock

    monkeypatch.setenv("FUZZCTL_CONTAINER_ACCEPTANCE", "U1-local-stub-confirmed")
    monkeypatch.setenv("FUZZCTL_OPENCODE_IMAGE_ID", REAL["agent_image"].split("@")[-1])
    lock = local_image_lock(RunConfig.model_validate(dict(REAL)))
    assert "real-model" in lock["scope"]


def test_host_doctor_skips_the_case_local_model(tmp_path):
    from fuzzctl.doctor import HostChecks

    checks = HostChecks(RunConfig.model_validate(dict(REAL)), tmp_path)
    assert "case-local model container" in checks.model_endpoint()


def test_run_fingerprint_reflects_declared_budgets():
    from fuzzctl.runner import run_fingerprint

    fingerprint = run_fingerprint(RunConfig.model_validate(dict(REAL)))
    assert fingerprint["context_length"] == 16384
    assert fingerprint["max_output_tokens"] == 2048
    assert fingerprint["permission_mode"] == "off"
    assert fingerprint["scope"].startswith("authorized case")


def test_timeout_budget_follows_the_selected_mode():
    assert RunConfig.model_validate({**STUB, "timeout_seconds": 300}).timeout_seconds == 300
    with pytest.raises(ValueError, match="1..300"):
        RunConfig.model_validate({**STUB, "timeout_seconds": 301})

    assert RunConfig.model_validate({**REAL, "timeout_seconds": 1200}).timeout_seconds == 1200
    with pytest.raises(ValueError, match="1..3600"):
        RunConfig.model_validate({**REAL, "timeout_seconds": 3601})


def test_permission_modes_follow_the_harness():
    opencode_deny = RunConfig.model_validate({**REAL, "permission_mode": "deny_fixture_write"})
    assert validate_execution_mode(opencode_deny) is opencode_deny

    with pytest.raises(ValueError, match="deny_fixture_write.*opencode"):
        validate_execution_mode(RunConfig.model_validate({**REAL, "permission_mode": "read_only"}))

    dsh_read_only = RunConfig.model_validate(
        {**REAL, "harness": "dsh", "permission_mode": "read_only"}
    )
    assert validate_execution_mode(dsh_read_only) is dsh_read_only

    with pytest.raises(ValueError, match="read_only.*dsh"):
        validate_execution_mode(
            RunConfig.model_validate(
                {**REAL, "harness": "dsh", "permission_mode": "deny_fixture_write"}
            )
        )


def test_real_mode_rejects_mutable_model_image():
    with pytest.raises(ValueError, match="pinned by sha256"):
        RunConfig.model_validate({**REAL, "model_image": "ollama/ollama:latest"})


def test_adapter_options_carry_measured_budgets():
    dsh = RunConfig.model_validate(
        {**REAL, "harness": "dsh", "request_timeout_ms": 180000, "stream_idle_timeout_ms": 60000}
    )
    assert adapter_options(dsh) == {
        "model_id": "qwen3.5:27b-q4_K_M",
        "context_window": 16384,
        "max_output_tokens": 2048,
        "request_timeout_ms": 180000,
        "stream_idle_timeout_ms": 60000,
    }

    opencode = RunConfig.model_validate(dict(REAL))
    assert adapter_options(opencode) == {
        "model_id": "qwen3.5:27b-q4_K_M",
        "context_window": 16384,
        "max_output_tokens": 2048,
        "provider": "ollama",
    }


class _Docker:
    def __init__(self, output, text):
        self.output = output
        self._text = text

    def read(self):
        return self._text


def test_transport_retry_matches_only_vsock_receipts(tmp_path):
    (tmp_path / "0003.stderr").write_text(
        "UtilAcceptVsock:271: accept4 failed 110", encoding="utf-8"
    )
    (tmp_path / "0004.stderr").write_text("container start failed: no such image", encoding="utf-8")

    from fuzzctl.sandbox.docker_cli import DockerError

    assert SandboxHarnessAdapter.transport_failure(
        DockerError("Docker volume failed (1); receipt 0003"), _Docker(tmp_path, "")
    )
    assert not SandboxHarnessAdapter.transport_failure(
        DockerError("Docker volume failed (1); receipt 0004"), _Docker(tmp_path, "")
    )
    assert not SandboxHarnessAdapter.transport_failure(
        DockerError("Docker volume failed (1); receipt 9999"), _Docker(tmp_path, "")
    )


class _Sandbox:
    def __init__(self, docker, failures):
        self.docker = docker
        self.failures = failures
        self.calls = 0

    def collect(self):
        self.calls += 1
        if self.failures:
            raise self.failures.pop(0)
        return {"complete": True}


def test_collect_retries_transport_failures_and_records_them(tmp_path):
    from fuzzctl.sandbox.docker_cli import DockerError

    (tmp_path / "0007.stderr").write_text(
        "UtilAcceptVsock:271: accept4 failed 110", encoding="utf-8"
    )
    adapter = SandboxHarnessAdapter(RetryPolicy(max_retries=1, backoff_seconds=0))
    sandbox = _Sandbox(
        _Docker(tmp_path, ""), [DockerError("Docker inspect failed (1); receipt 0007")]
    )
    assert adapter.collect(sandbox) == {"complete": True}
    assert sandbox.calls == 2
    assert adapter.transport_retries == 1


def test_collect_does_not_retry_harness_failures(tmp_path):
    from fuzzctl.sandbox.docker_cli import DockerError

    (tmp_path / "0008.stderr").write_text("no such container", encoding="utf-8")
    adapter = SandboxHarnessAdapter(RetryPolicy(max_retries=3, backoff_seconds=0))
    sandbox = _Sandbox(
        _Docker(tmp_path, ""), [DockerError("Docker inspect failed (1); receipt 0008")]
    )
    with pytest.raises(DockerError):
        adapter.collect(sandbox)
    assert sandbox.calls == 1
