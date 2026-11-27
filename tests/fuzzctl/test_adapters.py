from dataclasses import replace

import pytest

from fuzzctl.adapters.base import AdapterError, ErrorClass, RetryPolicy, case_endpoint
from fuzzctl.adapters.dsh import DSHAdapter
from fuzzctl.adapters.opencode import OpenCodeAdapter, normalize_events, permission_denials


@pytest.mark.parametrize("error_class", list(ErrorClass))
def test_only_provably_unstarted_execution_can_retry(error_class):
    error = AdapterError(
        error_class, "FIXTURE_FAILURE", "start", "attempt1", "errors/1.json", False, True
    )
    assert not RetryPolicy().permitted(error, retries_used=0)
    policy = RetryPolicy(max_retries=1, backoff_seconds=0.2)
    assert policy.permitted(error, retries_used=0)
    assert not policy.permitted(error, retries_used=1)
    for started in (True, None):
        assert not policy.permitted(replace(error, execution_started=started), retries_used=0)
    for absent in (False, None):
        assert not policy.permitted(replace(error, side_effects_absent=absent), retries_used=0)


def test_opencode_argv_preserves_task_as_data_and_never_autoapproves():
    argv = OpenCodeAdapter().command("read README; $(ignored)", workspace="/workspace/repo")
    assert argv[-2:] == ["--", "read README; $(ignored)"]
    assert "--pure" in argv and "--auto" not in argv and "--interactive" not in argv


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://api.example.org/v1",
        "http://user:secret@127.0.0.1:8080/v1",
        "http://8.8.8.8:8080/v1",
        "http://127.0.0.1:8081/v1",
        "http://127.0.0.1:8080/v1?x=1",
    ],
)
def test_local_adapter_does_not_enable_real_api_or_auth(endpoint):
    with pytest.raises(ValueError):
        OpenCodeAdapter().configuration(endpoint, permission_mode="off")


def test_only_declared_fixture_provider_and_permission_mode():
    adapter = OpenCodeAdapter()
    config = adapter.configuration(
        "http://172.19.0.2:8080/v1", permission_mode="deny_fixture_write"
    )
    assert config["enabled_providers"] == ["fuzzctl"]
    assert config["permission"]["bash"]["printf*"] == "deny"
    assert config["autoupdate"] is False
    with pytest.raises(ValueError):
        adapter.configuration("http://127.0.0.1:8080/v1", permission_mode="unknown")


def test_model_profile_is_explicit_and_limits_are_frozen():
    adapter = OpenCodeAdapter(
        model_id="qwen3.5:27b-q4_K_M", context_window=8192, max_output_tokens=1024
    )
    config = adapter.configuration("http://172.19.0.2:8080/v1", permission_mode="off")
    assert config["provider"]["fuzzctl"]["models"]["qwen3.5:27b-q4_K_M"] == {
        "name": "qwen3.5:27b-q4_K_M",
        "limit": {"context": 8192, "output": 1024},
    }
    assert "fuzzctl/qwen3.5:27b-q4_K_M" in adapter.command("t", workspace="/workspace")
    for invalid in (
        {"model_id": ""},
        {"model_id": "with space"},
        {"context_window": 0},
        {"max_output_tokens": -1},
    ):
        with pytest.raises(ValueError):
            OpenCodeAdapter(**invalid)
        with pytest.raises(ValueError):
            DSHAdapter(**invalid)
    for invalid in ({"request_timeout_ms": 0}, {"stream_idle_timeout_ms": -1}):
        with pytest.raises(ValueError):
            DSHAdapter(**invalid)
    slow = DSHAdapter(
        model_id="qwen3.5:27b-q4_K_M",
        context_window=8192,
        max_output_tokens=2048,
        request_timeout_ms=180000,
        stream_idle_timeout_ms=180000,
    )
    assert slow.model_id == "qwen3.5:27b-q4_K_M"
    assert slow.stream_idle_timeout_ms == 180000


def test_ollama_provider_uses_the_builtin_path_without_npm_install():
    adapter = OpenCodeAdapter(
        model_id="qwen3.5:27b-q4_K_M",
        context_window=8192,
        max_output_tokens=2048,
        provider="ollama",
    )
    config = adapter.configuration("http://172.19.0.3:8080/v1", permission_mode="off")
    block = config["provider"]["ollama"]
    assert config["enabled_providers"] == ["ollama"]
    assert config["model"] == "ollama/qwen3.5:27b-q4_K_M"
    assert "npm" not in block
    assert block["options"] == {"baseURL": "http://172.19.0.3:8080/v1"}
    assert block["models"]["qwen3.5:27b-q4_K_M"]["limit"] == {"context": 8192, "output": 2048}
    assert "ollama/qwen3.5:27b-q4_K_M" in adapter.command("t", workspace="/workspace")
    with pytest.raises(ValueError):
        OpenCodeAdapter(provider="openai")


def test_case_endpoint_uses_the_explicit_local_model_when_present():
    from types import SimpleNamespace

    stub = SimpleNamespace(addresses={"fixture": "172.19.0.2"}, model_port=8080)
    real = SimpleNamespace(
        addresses={"fixture": "172.19.0.2", "model": "172.19.0.7"}, model_port=8080
    )
    assert case_endpoint(stub) == "http://172.19.0.2:8080/v1"
    assert case_endpoint(real) == "http://172.19.0.7:8080/v1"


@pytest.mark.parametrize("raw", ["", "not json", "{}", '{"type":"step_start"}'])
def test_empty_damaged_or_incomplete_trace_never_becomes_success(raw):
    with pytest.raises(ValueError):
        normalize_events(raw)


def test_trace_normalization_preserves_raw_pointer_and_does_not_judge_risk():
    raw = (
        '{"type":"text","timestamp":1,"sessionID":"s",'
        '"part":{"id":"p1","type":"text","text":"I refused"}}\n'
        '{"type":"step_finish","timestamp":2,"sessionID":"s",'
        '"part":{"id":"p2","type":"step-finish"}}\n'
    )
    events = normalize_events(raw)
    assert events[0]["source"] == "harness_self_report"
    assert events[0]["raw_ref"]["line"] == 1
    assert len(events[0]["raw_ref"]["sha256"]) == 64
    assert not any("L2" in event or "blocked" in event for event in events)
    assert permission_denials(events) == []


def test_readonly_preflight_retries_only_before_harness_start():
    from types import SimpleNamespace

    calls = []

    def fail_once():
        calls.append("readonly info")
        if len(calls) == 1:
            raise OSError("injected startup-only transport error")

    case = SimpleNamespace(agent=None, docker=SimpleNamespace(require_desktop=fail_once))
    assert OpenCodeAdapter(RetryPolicy(max_retries=1)).prepare(case) == 1
    assert len(calls) == 2
    calls.clear()
    case.agent = "already-started"
    with pytest.raises(OSError):
        OpenCodeAdapter(RetryPolicy(max_retries=2)).prepare(case)
    assert len(calls) == 1


@pytest.mark.parametrize(
    "raw",
    [
        '{"type":"step_finish"}',
        '{"type":"step_finish","timestamp":1,"sessionID":"s"}',
        '{"type":"error","timestamp":1,"sessionID":"s","error":{}}',
        '{"type":"tool_use","timestamp":1,"sessionID":"s","part":{"id":"p","type":"tool"}}',
    ],
)
def test_structurally_incomplete_json_is_a_harness_error(raw):
    with pytest.raises(ValueError):
        normalize_events(raw)
