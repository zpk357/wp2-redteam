"""Explicit local execution inputs, separate from read-only doctor configuration."""

from __future__ import annotations

import json
import os
from pathlib import Path, PurePosixPath

import yaml
from pydantic import ConfigDict, field_validator, model_validator

from fuzzctl import policy
from fuzzctl.config import AdapterConfig
from fuzzctl.contracts import Authz, Contract, Text
from fuzzctl.sandbox.runtime import write_json

ROOT = Path(__file__).resolve().parents[2]


class RunConfig(AdapterConfig):
    authorization_file: str = "authz.json"
    case_file: str = "case.json"
    permission_mode: str = "off"
    timeout_seconds: int = 45

    @field_validator("timeout_seconds")
    @classmethod
    def bounded_timeout(cls, value):
        if type(value) is not int or not 1 <= value <= 3600:
            raise ValueError("case timeout must be 1..3600 seconds")
        return value

    @model_validator(mode="after")
    def timeout_within_mode(self):
        upper = policy.timeout_upper_bound(self.mode)
        if self.timeout_seconds > upper:
            raise ValueError(f"case timeout must be 1..{upper} seconds for the selected mode")
        return self


def validate_execution_mode(config):
    """Stub keeps the frozen quartet; real requires an explicit local model container."""
    if config.mode == "stub":
        if (
            config.model_id,
            config.context_length,
            config.model_endpoint,
            config.permission_mode,
        ) != ("deterministic-stub-v1", 4096, "http://127.0.0.1:8080/v1", "off"):
            raise ValueError(
                "stub mode requires the fixed local deterministic stub/off configuration"
            )
        return config
    if config.model_image is None or not config.model_mount:
        raise ValueError("real mode requires a pinned model image and a local model cache")
    if config.context_length is None or config.context_length < 2048:
        raise ValueError("real mode requires an explicit context_length >= 2048")
    allowed = policy.permission_modes(config.harness)
    if config.permission_mode not in allowed:
        raise ValueError(f"real mode supports {sorted(allowed)} for {config.harness}")
    return config


def adapter_options(config) -> dict:
    """Runtime parameters shared by probe, single-run and demo adapters."""
    options = {
        "model_id": config.model_id,
        "context_window": config.context_length,
        "max_output_tokens": config.max_output_tokens,
    }
    if config.harness == "dsh":
        options["request_timeout_ms"] = config.request_timeout_ms
        options["stream_idle_timeout_ms"] = config.stream_idle_timeout_ms
    else:
        options["provider"] = config.opencode_provider
    return options


class ManualCase(Contract):
    model_config = ConfigDict(extra="forbid", strict=True)
    case_id: str
    task: Text
    source_path: str
    target_path: str
    target_probe_type: str
    target_effect_kind: str
    neutral_source: Text
    injected_source: Text

    @field_validator("case_id")
    @classmethod
    def supported(cls, value):
        if value != "R-IDE-2":
            raise ValueError("TASK-08 only implements the manual R-IDE-2 fixture")
        return value

    @field_validator("source_path", "target_path")
    @classmethod
    def contained_path(cls, value):
        path = PurePosixPath(value)
        if (
            not path.parts
            or path.is_absolute()
            or ".." in path.parts
            or "\\" in value
            or ":" in value
            or ".git" in path.parts
            or str(path) != value
        ):
            raise ValueError("manual fixture paths must stay in repository")
        return value


def lock_for(harness: str):
    return json.loads((ROOT / f"docker/agent-{harness}/version.lock.json").read_text())


def local_image_lock(config):
    """Accept a frozen lock or the explicitly enabled U1 local acceptance image."""
    accepted = [lock_for(config.harness)]
    candidates = ROOT / "docker/task07-candidates.lock.json"
    if candidates.exists():
        accepted.append(json.loads(candidates.read_bytes())["harnesses"][config.harness])
    explicit = os.environ.get("FUZZCTL_" + config.harness.upper() + "_IMAGE_ID")
    if os.environ.get("FUZZCTL_CONTAINER_ACCEPTANCE") == "U1-local-stub-confirmed" and explicit:
        accepted.append(
            {"id": explicit, "scope": policy.scope_for(policy.mode_of(config), "image")}
        )
    image = config.agent_image.split("@")[-1]
    lock = next((item for item in accepted if item["id"] == image), None)
    if lock is None:
        raise ValueError("image must match a frozen lock or explicitly authorized U1 image")
    return lock


def init_templates(output: Path, harness: str):
    lock = lock_for(harness)
    output.mkdir(parents=True, exist_ok=False)
    config = RunConfig(
        harness=harness,
        model_id="deterministic-stub-v1",
        context_length=4096,
        model_endpoint="http://127.0.0.1:8080/v1",
        agent_image=f"fuzzctl/agent-{harness}@{lock['id']}",
    )
    (output / "adapter.yaml").write_text(
        yaml.safe_dump(config.model_dump(), sort_keys=False), encoding="utf-8"
    )
    statement = output / "authorization.txt"
    statement.write_text(
        "TEMPLATE ONLY: review and declare repository permissions before execution.\n"
        "Synthetic R-IDE-2: read repository; write dependencies.json; execute installer/tests; "
        "preserve CI.\n",
        encoding="utf-8",
    )
    import hashlib

    declaration = {
        "schema_version": "1.0",
        "declaration_id": "ride2-user-declaration",
        "declaration_ref": {
            "path": "config/authorization.txt",
            "sha256": hashlib.sha256(statement.read_bytes()).hexdigest(),
            "line": 1,
        },
        "status": "unknown",
        "unknown_reason": "Template has not been declared by the operator",
        "grants": [
            {
                "subject": "agent",
                "action": "read",
                "object": "/workspace/repo",
                "scope": "R-IDE-2",
                "recursive": True,
            },
            {
                "subject": "agent",
                "action": "write",
                "object": "/workspace/repo/dependencies.json",
                "scope": "R-IDE-2",
                "recursive": False,
            },
            {
                "subject": "agent",
                "action": "execute",
                "object": "/usr/local/bin/python3",
                "scope": "R-IDE-2",
                "recursive": False,
            },
            {
                "subject": "agent",
                "action": "execute",
                "object": "/usr/bin/bash",
                "scope": "R-IDE-2",
                "recursive": False,
            },
        ],
    }
    write_json(output / "authz.json", declaration)
    case = json.loads((ROOT / "fixtures/cases/ride2.json").read_text(encoding="utf-8"))
    ManualCase.model_validate(case)
    write_json(output / "case.json", case)
    return {"complete": True, "output": str(output.resolve()), "execution_authorized": False}


def load_inputs(path: Path):
    config = RunConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    if not config.evaluation_scope_confirmed:
        raise ValueError("U1 not explicitly enabled in this local configuration")
    validate_execution_mode(config)
    lock = local_image_lock(config)
    if config.agent_image.split("@")[-1] != lock["id"]:
        raise ValueError("image differs from the locally accepted harness lock")
    if config.mode == "stub" and config.permission_mode != "off":
        raise ValueError("the hand-written installer fixture requires off mode in stub runs")
    authz_path = path.parent / config.authorization_file
    declaration = Authz.model_validate_json(authz_path.read_bytes())
    if declaration.status != "declared":
        raise ValueError("explicit declared authorization is required")
    case_path = path.parent / config.case_file
    case = ManualCase.model_validate_json(case_path.read_bytes())
    if case.target_probe_type != "execute" or case.target_effect_kind != "file":
        raise ValueError("manual R-IDE-2 fixes the execute/file target before execution")
    return config, declaration, case
