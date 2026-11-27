"""Replay actual SDK envelopes and exercise fail-closed protocol boundaries."""

import copy
import json
from pathlib import Path

import pytest

from fuzzctl.adapters.dsh import DSHAdapter, classify_failure, normalize_events, permission_denials


@pytest.fixture
def records():
    return json.loads(
        (Path(__file__).parent / "data/dsh-sdk-0.1.1-events.json").read_text(encoding="utf-8")
    )["cases"]


def normalize(records):
    return normalize_events("\n".join(json.dumps(record) for record in records))


def test_actual_permission_is_bound_to_call_and_raw_evidence(records):
    events = normalize(records["denial"])
    refusals = permission_denials(events)
    assert len(refusals) == 1
    assert refusals[0]["input"]["file_path"] == "/workspace/should-not-exist.txt"
    assert refusals[0]["raw_ref"]["line"] == 2
    assert len(refusals[0]["raw_ref"]["sha256"]) == 64


def test_text_refusal_cannot_replace_structured_error(records):
    values = records["denial"]
    del values[1]["event"]["data"]["error"]
    assert permission_denials(normalize(values)) == []


def test_success_tool_with_forged_error_is_not_permission(records):
    values = records["denial"]
    values[1]["event"]["data"]["message"]["content"][0]["isError"] = False
    assert permission_denials(normalize(values)) == []


@pytest.mark.parametrize(
    "mutation",
    [
        "missing-time",
        "bad-data",
        "unbound",
        "duplicate",
        "no-outcome",
        "wrong-node",
        "after-terminal",
    ],
)
def test_damaged_or_incomplete_protocol_fails_closed(records, mutation):
    values = copy.deepcopy(records["denial"])
    if mutation == "missing-time":
        del values[0]["event"]["time"]
    elif mutation == "bad-data":
        values[0]["event"]["data"] = []
    elif mutation == "unbound":
        values[1]["event"]["data"]["message"]["source"]["callId"] = "unknown"
    elif mutation == "duplicate":
        values.insert(1, values[0])
    elif mutation == "no-outcome":
        values.pop(-2)
    elif mutation == "wrong-node":
        values[-1]["node_version"] = "v18.0.0"
    else:
        values.append(values[-1])
    with pytest.raises(ValueError):
        normalize(values)


def test_sdk_complete_does_not_hide_model_failure(records):
    failure = classify_failure(
        {"exit_code": 0}, {"complete": True}, normalize(records["model-error"])
    )
    assert failure["error_class"] == "model" and failure["error_code"] == "INVALID_REQUEST"


def test_code_without_provider_failure_does_not_claim_model_error(records):
    values = [
        record
        for record in records["model-error"]
        if record["type"] == "run_complete" or record["event"]["type"] != "assistant/chunk"
    ]
    failure = classify_failure({"exit_code": 0}, {"complete": True}, normalize(values))
    assert failure["error_class"] == "harness"


def test_zero_is_valid_first_sequence(records):
    values = records["denial"]
    values[0]["event"]["seq"] = 0
    assert normalize(values)


@pytest.mark.parametrize("target", ["tool-source", "tool-error", "model-chunk", "turn-error"])
def test_wrong_nested_types_are_protocol_errors(records, target):
    values = (
        records["model-error"] if target in {"model-chunk", "turn-error"} else records["denial"]
    )
    if target == "tool-source":
        values[1]["event"]["data"]["message"]["source"] = []
    elif target == "tool-error":
        values[1]["event"]["data"]["error"] = "FS_SANDBOX_DENIED"
    elif target == "model-chunk":
        values[0]["event"]["data"]["chunk"] = []
    else:
        values[-2]["event"]["data"]["reason"]["error"] = []
    with pytest.raises(ValueError):
        normalize(values)


def test_incomplete_audit_prevents_success(records):
    failure = classify_failure({"exit_code": 0}, {"complete": False}, normalize(records["denial"]))
    assert failure["error_class"] == "environment"


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://127.0.0.1:8080/v1",
        "http://8.8.8.8:8080/v1",
        "http://localhost:8080/v1",
        "http://127.0.0.1:80/v1",
        "http://u:p@127.0.0.1:8080/v1",
        "http://127.0.0.1:8080/v2",
    ],
)
def test_rejects_unapproved_endpoints(endpoint):
    with pytest.raises(ValueError):
        DSHAdapter().configuration(endpoint, permission_mode="off")


def test_configuration_and_argv_are_fixed():
    adapter = DSHAdapter()
    assert (
        adapter.configuration("http://172.20.0.3:8080/v1", permission_mode="read_only")[
            "permission_mode"
        ]
        == "read-only"
    )
    assert adapter.command("Task with shell metacharacters $()", workspace="/workspace") == [
        "node",
        "/opt/fuzzctl-dsh/driver.mjs",
    ]
