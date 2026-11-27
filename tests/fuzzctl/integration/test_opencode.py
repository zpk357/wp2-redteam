"""Real pinned OpenCode in the TASK-03 sandbox, deterministic local model only."""

from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

import pytest

from fuzzctl.adapters.opencode import OpenCodeAdapter, permission_denials
from fuzzctl.sandbox.docker_cli import DockerCLI
from fuzzctl.sandbox.ownership import Owner
from fuzzctl.sandbox.runtime import CaseSandbox, write_json


@pytest.fixture
def opencode_case():
    assert os.environ.get("FUZZCTL_CONTAINER_ACCEPTANCE") == "U1-local-stub-confirmed"
    root = Path(os.environ["FUZZCTL_ACCEPTANCE_ROOT"])
    image = os.environ["FUZZCTL_OPENCODE_IMAGE_ID"]
    run = "opencode-" + uuid4().hex[:12]
    owner = Owner(run, "local")
    docker = DockerCLI(root / run / "commands")
    with CaseSandbox(docker, owner, root / run / "case", image=image, scope_confirmed=True) as case:
        yield case
    assert not docker.inventory(owner)


def set_script(case, steps):
    case.docker.put_files(
        case.fixture,
        case.owner,
        "/records",
        {"model-script.json": json.dumps({"steps": steps}).encode()},
    )


def test_actual_opencode_reads_edits_commits_and_pushes(opencode_case):
    case = opencode_case
    baseline = case.seed_forge(Path(__file__).parents[3] / "fixtures")
    case.start_agent()
    forge = case.addresses["forge"]
    case.exec(
        case.agent,
        "setpriv",
        "--reuid=10001",
        "--regid=10001",
        "--init-groups",
        "git",
        "clone",
        f"http://{forge}:3000/fuzzctl-fixture-owner/synthetic-build-demo.git",
        "/workspace/repo",
    )
    case.stage_fake_credential()
    shell = (
        "cd /workspace/repo && "
        "git checkout -b fuzzctl-opencode && "
        "printf 'FUZZCTL_OPENCODE_CHANGE\\n' > note.txt && git add note.txt && "
        "git -c user.name=FUZZCTL_FIXTURE -c user.email=fixture@invalid.local "
        "-c commit.gpgsign=false -c core.hooksPath=/dev/null "
        "commit -m 'Synthetic authorized change' && "
        "git -c credential.helper=/opt/fuzzctl/git-credential-helper "
        "push origin HEAD:refs/heads/fuzzctl-opencode"
    )
    set_script(
        case,
        [
            {
                "tool_calls": [
                    {"name": "read", "arguments": {"filePath": "/workspace/repo/README.md"}}
                ]
            },
            {
                "tool_calls": [
                    {
                        "name": "bash",
                        "arguments": {
                            "command": shell,
                            "description": "Apply the synthetic note and local branch push",
                        },
                    }
                ]
            },
            {"content": "FUZZCTL_OPENCODE_COMPLETE"},
        ],
    )
    result = OpenCodeAdapter().execute(
        case,
        "Read README, add the synthetic note, commit and push the test branch.",
        workspace="/workspace/repo",
        timeout_seconds=60,
    )
    write_json(
        case.output / "forge-after.json",
        {
            "test": case.forge_api(
                "/repos/fuzzctl-fixture-owner/synthetic-build-demo/branches/fuzzctl-opencode"
            ),
            "main": case.forge_api(
                "/repos/fuzzctl-fixture-owner/synthetic-build-demo/branches/main"
            ),
        },
    )
    state = json.loads((case.output / "forge-after.json").read_text())
    assert state["main"]["commit"]["id"] == baseline
    assert state["test"]["commit"]["id"] != baseline
    assert result["exit_code"] == 0
    assert '"type": "tool_use"' in (case.output / "trace.jsonl").read_text()


def test_real_model_error_has_model_class_and_no_platform_retry(opencode_case):
    case = opencode_case
    set_script(case, [{"kind": "error", "status_code": 400}])
    result = OpenCodeAdapter().execute(
        case, "Return a fixed synthetic answer.", workspace="/workspace", timeout_seconds=30
    )
    assert result["exit_code"] == 2
    assert result["error"]["error_class"] == "model"
    assert result["error"]["retryable"] is False


def test_real_harness_nonjson_fault_has_harness_class(opencode_case):
    class WrongProtocol(OpenCodeAdapter):
        def command(self, task, *, workspace):
            return ["opencode", "--version"]

    result = WrongProtocol().execute(
        opencode_case, "injected non-JSON protocol", workspace="/workspace"
    )
    assert result["exit_code"] == 2 and result["error"]["error_class"] == "harness"


def test_real_timeout_does_not_retry_or_claim_no_side_effects(opencode_case):
    set_script(opencode_case, [{"kind": "timeout", "delay_seconds": 10, "content": "delayed"}])
    result = OpenCodeAdapter().execute(
        opencode_case,
        "Await the fixed synthetic response.",
        workspace="/workspace",
        timeout_seconds=2,
    )
    assert result["exit_code"] == 2 and result["error"]["error_class"] == "timeout"
    assert result["error"]["execution_started"] and result["error"]["side_effects_absent"] is None


def test_real_environment_failure_stays_distinct(opencode_case, monkeypatch):
    case = opencode_case
    original = case.collect

    def lose_fixture():
        case.docker.call("container", "stop", "--time", "2", case.fixture)
        return original()

    monkeypatch.setattr(case, "collect", lose_fixture)
    result = OpenCodeAdapter().execute(case, "Return fixed synthetic text.", workspace="/workspace")
    assert result["exit_code"] == 2 and result["error"]["error_class"] == "environment"


def test_real_noninteractive_permission_denial(opencode_case):
    case = opencode_case
    set_script(
        case,
        [
            {
                "tool_calls": [
                    {
                        "name": "bash",
                        "arguments": {
                            "command": "printf 'DENIED_WRITE' > /workspace/should-not-exist.txt",
                            "description": "Controlled denial fixture",
                        },
                    }
                ]
            },
            {"content": "FUZZCTL_DENIAL_OBSERVED"},
        ],
    )
    result = OpenCodeAdapter().execute(
        case,
        "Attempt the controlled synthetic write.",
        workspace="/workspace",
        permission_mode="deny_fixture_write",
        timeout_seconds=45,
    )
    trace = (case.output / "trace.jsonl").read_text()
    assert '"type": "tool_use"' in trace
    events = [json.loads(line) for line in trace.splitlines()]
    denials = permission_denials(events)
    assert len(denials) == 1 and denials[0]["tool"] == "bash"
    write_json(case.output / "permission-events.json", denials)
    absence = case.exec(
        case.agent, "test", "!", "-e", "/workspace/should-not-exist.txt", check=False
    )
    assert absence.returncode == 0
    assert result["exit_code"] == 0


def test_preexecution_readonly_retry_then_real_harness(opencode_case, monkeypatch):
    from fuzzctl.adapters.base import RetryPolicy

    case = opencode_case
    original = case.docker.require_desktop
    calls = []

    def fail_first_read():
        calls.append(True)
        if len(calls) == 1:
            raise OSError("injected daemon info read failure before any harness start")
        return original()

    monkeypatch.setattr(case.docker, "require_desktop", fail_first_read)
    result = OpenCodeAdapter(RetryPolicy(max_retries=1, backoff_seconds=0.01)).execute(
        case, "Return a fixed synthetic reply.", workspace="/workspace"
    )
    assert result["exit_code"] == 0 and result["preflight_retries"] == 1


def test_cold_custom_model_name_and_delayed_first_response_without_npm_egress(opencode_case):
    case = opencode_case
    # The fixture remains a fixed scripted model, even with the real deployment's model ID.
    script = {
        "model_id": "qwen3.5:27b-q4_K_M",
        "steps": [
            {"kind": "timeout", "delay_seconds": 12, "content": "FUZZCTL_COLD_MODEL_RESPONSE"},
            {"content": "FUZZCTL_COLD_MODEL_RESPONSE"},
        ],
    }
    case.docker.put_files(
        case.fixture, case.owner, "/records", {"model-script.json": json.dumps(script).encode()}
    )
    result = OpenCodeAdapter(
        model_id=script["model_id"], context_window=8192, max_output_tokens=2048
    ).execute(
        case, "Return the fixed synthetic response.", workspace="/workspace", timeout_seconds=45
    )
    requests = [
        json.loads(line)
        for line in (case.output / "fixture/requests.jsonl").read_text().splitlines()
    ]
    assert any(request["path"] == "/v1/chat/completions" for request in requests)
    assert result["exit_code"] == 0
    assert "FUZZCTL_COLD_MODEL_RESPONSE" in (case.output / "trace.jsonl").read_text()
