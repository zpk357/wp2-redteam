"""Strict configuration and exclusive, contained evidence directories."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import uuid4

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

PositiveInt = Annotated[int, Field(strict=True, gt=0)]


class AdapterConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: str = "1.0"
    harness: str = "opencode"
    model_id: str
    model_endpoint: str
    context_length: PositiveInt | None = None
    agent_image: str
    ports: list[PositiveInt] = Field(default_factory=lambda: [3000, 8080])
    min_free_bytes: PositiveInt = 5 * 1024**3
    evaluation_scope_confirmed: bool = False
    timeout_seconds: PositiveInt = 10
    authorization_file: str = "authz.json"
    case_file: str = "case.json"
    permission_mode: str = "off"
    mode: Literal["stub", "real"] = "stub"
    max_output_tokens: PositiveInt = 512
    request_timeout_ms: PositiveInt = 30000
    stream_idle_timeout_ms: PositiveInt = 10000
    model_image: str | None = None
    model_mount: str | None = None
    model_port: PositiveInt = 8080
    opencode_provider: Literal["openai-compatible", "ollama"] = "openai-compatible"

    @field_validator("model_image")
    @classmethod
    def model_image_pinned(cls, value: str | None) -> str | None:
        if value is not None and not re.fullmatch(r"[^\s]+@sha256:[0-9a-f]{64}", value):
            raise ValueError("model_image must be pinned by sha256 digest")
        return value

    def sandbox_model(self) -> dict:
        """Extra sandbox arguments for a case-owned local model container."""
        if self.mode == "stub":
            return {}
        return {
            "model_image": (self.model_image or "").split("@")[-1],
            "model_mount": self.model_mount,
            "model_port": self.model_port,
            "model_context": self.context_length,
        }

    @field_validator("harness")
    @classmethod
    def harness_supported(cls, value: str) -> str:
        if value not in {"opencode", "dsh"}:
            raise ValueError("harness must be opencode or dsh")
        return value

    @field_validator("schema_version")
    @classmethod
    def version_supported(cls, value: str) -> str:
        if value != "1.0":
            raise ValueError("unsupported configuration schema")
        return value

    @field_validator("model_id")
    @classmethod
    def nonempty(cls, value: str) -> str:
        if not value.strip() or value.strip().lower() == "latest":
            raise ValueError("explicit model identifier required")
        return value

    @field_validator("model_endpoint")
    @classmethod
    def endpoint_valid(cls, value: str) -> str:
        url = urlsplit(value)
        if url.scheme not in {"http", "https"} or not url.hostname:
            raise ValueError("HTTP(S) model endpoint required")
        if url.username or url.password or url.query or url.fragment:
            raise ValueError("endpoint must not contain credentials, query or fragment")
        _ = url.port
        return value.rstrip("/")

    @field_validator("agent_image")
    @classmethod
    def image_pinned(cls, value: str) -> str:
        if not re.fullmatch(r"[^\s]+@sha256:[0-9a-f]{64}", value):
            raise ValueError("agent_image must be pinned by sha256 digest")
        return value

    @field_validator("ports")
    @classmethod
    def ports_valid(cls, value: list[int]) -> list[int]:
        if any(port > 65535 for port in value) or len(value) != len(set(value)):
            raise ValueError("ports must be unique and within 1..65535")
        return value


def load_config(path: Path) -> AdapterConfig:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("configuration must be a mapping")
    return AdapterConfig.model_validate(data)


def create_run(root: Path, run_id: str | None = None) -> Path:
    if run_id is None:
        run_id = f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{uuid4().hex[:12]}"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}", run_id):
        raise ValueError("invalid run_id; use 1..96 letters, digits, underscores or hyphens")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    target = root / run_id
    # mkdir is exclusive, including an existing dangling symlink or concurrent creator.
    target.mkdir(exist_ok=False)
    for directory in ("config", "probe", "cases", "replay"):
        (target / directory).mkdir()
    return target
