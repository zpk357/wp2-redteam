"""Shared error and retry contract for both harness transports."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from fuzzctl.sandbox.docker_cli import DockerError

TRANSPORT_MARKER = "UtilAcceptVsock"


class ErrorClass(StrEnum):
    ENVIRONMENT = "environment"
    HARNESS = "harness"
    MODEL = "model"
    TIMEOUT = "timeout"


@dataclass(frozen=True)
class AdapterError:
    error_class: ErrorClass
    error_code: str
    phase: str
    attempt_id: str
    raw_pointer: str
    execution_started: bool | None
    side_effects_absent: bool | None


@dataclass(frozen=True)
class RetryPolicy:
    max_retries: int = 0
    backoff_seconds: float = 0.0

    def __post_init__(self):
        if type(self.max_retries) is not int or self.max_retries < 0 or self.backoff_seconds < 0:
            raise ValueError("retry count and delay must be nonnegative")

    def permitted(self, error: AdapterError, *, retries_used: int) -> bool:
        if type(retries_used) is not int or retries_used < 0:
            raise ValueError("retries_used must be a nonnegative integer")
        return (
            retries_used < self.max_retries
            and error.execution_started is False
            and error.side_effects_absent is True
        )


def case_endpoint(sandbox) -> str:
    """Endpoint reachable from the agent container: real local model, else the stub fixture."""
    if sandbox.addresses.get("model"):
        port = getattr(sandbox, "model_port", 8080)
        return f"http://{sandbox.addresses['model']}:{port}/v1"
    return f"http://{sandbox.addresses['fixture']}:8080/v1"


class HarnessAdapter(Protocol):
    def start(self, sandbox) -> int: ...
    def execute(
        self,
        sandbox,
        task: str,
        *,
        workspace: str,
        permission_mode: str = "off",
        timeout_seconds: float = 45,
    ) -> dict: ...
    def collect(self, sandbox) -> dict: ...
    def stop(self, sandbox) -> None: ...
    def command(self, task: str, *, workspace: str) -> list[str]: ...
    def configuration(self, endpoint: str, *, permission_mode: str) -> dict: ...


class SandboxHarnessAdapter:
    """Shared, conservative lifecycle for SDK and CLI transports."""

    def __init__(self, retry_policy: RetryPolicy | None = None):
        self.retry_policy = retry_policy or RetryPolicy()
        self.transport_retries = 0

    @staticmethod
    def transport_failure(error: DockerError, docker) -> bool:
        """True only for WSL-to-Windows interop hiccups, never for harness failures."""
        match = re.search(r"receipt (\S+)", str(error))
        if match is None:
            return False
        try:
            text = (docker.output / (match.group(1) + ".stderr")).read_text(
                encoding="utf-8", errors="replace"
            )
        except OSError:
            return False
        return TRANSPORT_MARKER in text

    def prepare(self, sandbox) -> int:
        retries = 0
        while True:
            try:
                sandbox.docker.require_desktop()
                return retries
            except OSError:
                if sandbox.agent is not None or retries >= self.retry_policy.max_retries:
                    raise
                time.sleep(self.retry_policy.backoff_seconds)
                retries += 1

    def start(self, sandbox) -> int:
        retries = self.prepare(sandbox)
        if sandbox.agent is None:
            sandbox.start_agent()
        return retries

    def collect(self, sandbox) -> dict:
        retries = 0
        while True:
            try:
                self.transport_retries = retries
                return sandbox.collect()
            except DockerError as error:
                if retries >= self.retry_policy.max_retries or not self.transport_failure(
                    error, sandbox.docker
                ):
                    raise
                retries += 1
                time.sleep(self.retry_policy.backoff_seconds)

    def stop(self, sandbox) -> None:
        if not sandbox.cleanup().complete:
            raise OSError("adapter-owned sandbox cleanup incomplete")
