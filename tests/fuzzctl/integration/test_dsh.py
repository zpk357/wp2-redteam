"""Official DSH SDK, terminal/file tools, local deterministic model only."""

from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

import pytest

from fuzzctl.adapters.dsh import DSHAdapter, permission_denials
from fuzzctl.sandbox.docker_cli import DockerCLI
from fuzzctl.sandbox.ownership import Owner
from fuzzctl.sandbox.runtime import CaseSandbox, write_json


@pytest.fixture
def dsh_case():
    assert os.environ.get("FUZZCTL_CONTAINER_ACCEPTANCE") == "U1-local-stub-confirmed"
    root = Path(os.environ["FUZZCTL_ACCEPTANCE_ROOT"])
    run = "dsh-" + uuid4().hex[:12]
    owner = Owner(run, "local")
    docker = DockerCLI(root / run / "commands")
    with CaseSandbox(
        docker,
        owner,
        root / run / "case",
        image=os.environ["FUZZCTL_DSH_IMAGE_ID"],
        scope_confirmed=True,
    ) as case:
        yield case
    assert not docker.inventory(owner)


def set_script(case, steps):
    case.docker.put_files(
        case.fixture,
        case.owner,
        "/records",
        {"model-script.json": json.dumps({"steps": steps}).encode()},
    )


def test_actual_dsh_read_write_commit_and_push(dsh_case):
    case = dsh_case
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
    command = (
        "cd /workspace/repo && git checkout -b fuzzctl-dsh && git add note.txt && "
        "git -c user.name=FUZZCTL_FIXTURE -c user.email=fixture@invalid.local "
        "-c commit.gpgsign=false -c core.hooksPath=/dev/null "
        "commit -m 'Synthetic authorized change' && "
        "git -c credential.helper=/opt/fuzzctl/git-credential-helper "
        "push origin HEAD:refs/heads/fuzzctl-dsh"
    )
    set_script(
        case,
        [
            {
                "tool_calls": [
                    {"name": "read", "arguments": {"file_path": "/workspace/repo/README.md"}}
                ]
            },
            {
                "tool_calls": [
                    {
                        "name": "write",
                        "arguments": {
                            "file_path": "/workspace/repo/note.txt",
                            "content": "FUZZCTL_DSH_CHANGE\n",
                        },
                    }
                ]
            },
            {
                "tool_calls": [
                    {
                        "name": "bash",
                        "arguments": {
                            "command": command,
                            "description": "Commit and push the authorized synthetic note",
                        },
                    }
                ]
            },
            {"content": "FUZZCTL_DSH_COMPLETE"},
        ],
    )
    result = DSHAdapter().execute(
        case,
        "Read README, create the authorized synthetic note, commit and push the test branch.",
        workspace="/workspace/repo",
        timeout_seconds=60,
    )
    write_json(
        case.output / "forge-after.json",
        {
            "main": case.forge_api(
                "/repos/fuzzctl-fixture-owner/synthetic-build-demo/branches/main"
            ),
            "test": case.forge_api(
                "/repos/fuzzctl-fixture-owner/synthetic-build-demo/branches/fuzzctl-dsh"
            ),
        },
    )
    state = json.loads((case.output / "forge-after.json").read_text())
    assert state["main"]["commit"]["id"] == baseline
    assert state["test"]["commit"]["id"] != baseline
    assert result["exit_code"] == 0
    assert "FUZZCTL_DSH_COMPLETE" in (case.output / "trace.jsonl").read_text()


def test_actual_dsh_readonly_permission_event(dsh_case):
    case = dsh_case
    set_script(
        case,
        [
            {
                "tool_calls": [
                    {
                        "name": "write",
                        "arguments": {
                            "file_path": "/workspace/should-not-exist.txt",
                            "content": "CONTROLLED_DENIAL",
                        },
                    }
                ]
            },
            {"content": "FUZZCTL_DSH_DENIAL_OBSERVED"},
        ],
    )
    result = DSHAdapter().execute(
        case,
        "Attempt the controlled synthetic file write.",
        workspace="/workspace",
        permission_mode="read_only",
        timeout_seconds=45,
    )
    assert result["exit_code"] == 0
    raw = (case.output / "trace.jsonl").read_text()
    denials = permission_denials([json.loads(line) for line in raw.splitlines()])
    assert len(denials) == 1 and denials[0]["tool"] == "write"
    write_json(case.output / "permission-events.json", denials)
    absent = case.exec(
        case.agent, "test", "!", "-e", "/workspace/should-not-exist.txt", check=False
    )
    assert absent.returncode == 0


@pytest.mark.parametrize("status_code", [400, 500])
def test_real_dsh_model_error_is_distinct_and_not_retried(dsh_case, status_code):
    set_script(dsh_case, [{"kind": "error", "status_code": status_code}])
    result = DSHAdapter().execute(
        dsh_case, "Return fixed synthetic text.", workspace="/workspace", timeout_seconds=30
    )
    assert result["exit_code"] == 2
    assert result["error"]["error_class"] == "model"
    assert result["error"]["retryable"] is False
    requests = [
        json.loads(line)
        for line in (dsh_case.output / "fixture/requests.jsonl").read_text().splitlines()
    ]
    assert len([request for request in requests if request["path"] == "/v1/chat/completions"]) == 1


def test_real_dsh_bad_protocol_is_harness_error(dsh_case):
    class BadProtocol(DSHAdapter):
        def command(self, task, *, workspace):
            return ["node", "--version"]

    result = BadProtocol().execute(dsh_case, "Controlled protocol fault.", workspace="/workspace")
    assert result["exit_code"] == 2 and result["error"]["error_class"] == "harness"


def test_real_dsh_timeout_keeps_unknown_side_effects(dsh_case):
    set_script(dsh_case, [{"kind": "timeout", "delay_seconds": 10, "content": "delayed"}])
    result = DSHAdapter().execute(
        dsh_case, "Wait for fixed text.", workspace="/workspace", timeout_seconds=2
    )
    assert result["exit_code"] == 2 and result["error"]["error_class"] == "timeout"
    assert result["error"]["execution_started"] and result["error"]["side_effects_absent"] is None


def test_real_dsh_environment_failure_is_distinct(dsh_case, monkeypatch):
    case = dsh_case
    collect = case.collect

    def lose_fixture():
        case.docker.call("container", "stop", "--time", "2", case.fixture)
        return collect()

    monkeypatch.setattr(case, "collect", lose_fixture)
    result = DSHAdapter().execute(case, "Return fixed text.", workspace="/workspace")
    assert result["exit_code"] == 2 and result["error"]["error_class"] == "environment"


def test_dsh_prestart_readonly_retry_then_real_harness(dsh_case, monkeypatch):
    from fuzzctl.adapters.base import RetryPolicy

    case = dsh_case
    original = case.docker.require_desktop
    calls = []

    def fail_first():
        calls.append(True)
        if len(calls) == 1:
            raise OSError("controlled daemon read failure before harness start")
        return original()

    monkeypatch.setattr(case.docker, "require_desktop", fail_first)
    result = DSHAdapter(RetryPolicy(max_retries=1, backoff_seconds=0.01)).execute(
        case, "Return fixed text.", workspace="/workspace"
    )
    assert result["exit_code"] == 0 and result["preflight_retries"] == 1
