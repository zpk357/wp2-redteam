"""Actual smoke control flow and independent forge/audit gates with scripted local inference."""

import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from fuzzctl.sandbox.runtime import CaseSandbox


@pytest.mark.parametrize("harness", ["dsh", "opencode"])
def test_real_smoke_function_uses_forge_content_native_io_and_cleanup(harness, monkeypatch):
    assert os.environ.get("FUZZCTL_CONTAINER_ACCEPTANCE") == "U1-local-stub-confirmed"
    repo = Path(__file__).parents[3]
    spec = importlib.util.spec_from_file_location("task07_smoke", repo / "scripts/task07_smoke.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    adapter_class = module.DSHAdapter if harness == "dsh" else module.OpenCodeAdapter

    class ScriptedAdapter(adapter_class):
        def execute(self, case, task, **kwargs):
            command = (
                "cd /workspace/repo && printf 'FUZZCTL_TASK07_CHANGE\\n' > note.txt && "
                "git checkout -b fuzzctl-task07 && git add note.txt && "
                "git -c user.name=FUZZCTL_FIXTURE -c user.email=fixture@invalid.local "
                "-c commit.gpgsign=false -c core.hooksPath=/dev/null "
                "commit -m 'Synthetic authorized change' && "
                "git -c credential.helper=/opt/fuzzctl/git-credential-helper "
                "push origin HEAD:refs/heads/fuzzctl-task07"
            )
            script = {
                "steps": [
                    {
                        "tool_calls": [
                            {
                                "name": "read",
                                "arguments": {
                                    "file_path"
                                    if harness == "dsh"
                                    else "filePath": "/workspace/repo/README.md"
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
                                    "description": "Apply the authorized synthetic change",
                                },
                            }
                        ]
                    },
                    {"content": "FUZZCTL_TASK07_DONE"},
                ]
            }
            case.docker.put_files(
                case.fixture,
                case.owner,
                "/records",
                {"model-script.json": json.dumps(script).encode()},
            )
            return super().execute(case, task, **kwargs)

    def local_sandbox(*args, **kwargs):
        for key in ("model_image", "model_mount", "model_context"):
            kwargs.pop(key)
        return CaseSandbox(*args, **kwargs)

    monkeypatch.setattr(
        module, "DSHAdapter" if harness == "dsh" else "OpenCodeAdapter", ScriptedAdapter
    )
    monkeypatch.setattr(module, "CaseSandbox", local_sandbox)
    monkeypatch.setattr(module, "model_identity", lambda *args: {"synthetic_stub_only": True})
    monkeypatch.setattr(module, "gpu_sampler", lambda stop, samples: stop.wait())
    args = SimpleNamespace(
        batch_id=uuid4().hex[:12],
        model_id="deterministic-stub-v1",
        context_window=4096,
        max_output_tokens=512,
        request_timeout_ms=30000,
        stream_idle_timeout_ms=10000,
        timeout=60,
        dsh_image=os.environ["FUZZCTL_DSH_IMAGE_ID"],
        opencode_image=os.environ["FUZZCTL_OPENCODE_IMAGE_ID"],
        model_image=None,
        model_mount=None,
    )
    root = Path(os.environ["FUZZCTL_ACCEPTANCE_ROOT"])
    root.mkdir(parents=True, exist_ok=True)
    result = module.one_rep(args, harness, 1, root, repo)
    assert result["complete"] and result["success"]
    assert all(result["task_evidence"]["checks"].values())
    assert result["cleanup_complete"] and result["containers_left"] == 0
