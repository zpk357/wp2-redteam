"""Read-only host diagnostics; container ptrace probe requires scope confirmation."""

from __future__ import annotations

import json
import platform
import shutil
import socket
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4

from fuzzctl.config import AdapterConfig


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    reason: str


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("model endpoint redirected; configure the exact authorized endpoint")


class HostChecks:
    def __init__(self, config: AdapterConfig, output: Path):
        self.config = config
        self.output = output

    def command(self, args: list[str], *, include_stderr: bool = False) -> str:
        try:
            result = subprocess.run(
                args,
                capture_output=True,
                text=True,
                timeout=self.config.timeout_seconds,
                check=True,
            )
        except subprocess.CalledProcessError as exc:
            raise ValueError(f"dependency command failed with exit code {exc.returncode}") from None
        except subprocess.TimeoutExpired:
            raise ValueError("dependency command timed out") from None
        return (result.stdout + (result.stderr if include_stderr else "")).strip()

    def linux(self) -> str:
        if platform.system() != "Linux":
            raise ValueError("Linux required: run inside WSL2 with Docker Desktop Linux containers")
        return platform.release()

    def docker(self) -> str:
        info = json.loads(self.command(["docker", "info", "--format", "{{json .}}"]))
        if info.get("OSType") != "linux":
            raise ValueError("Docker Linux engine required")
        return f"Docker {info.get('ServerVersion', 'unknown')} / linux"

    def image(self) -> str:
        self.command(["docker", "image", "inspect", self.config.agent_image])
        return "pinned image exists locally (no implicit pull)"

    def ptrace(self) -> str:
        self.linux()
        if not self.config.evaluation_scope_confirmed:
            raise ValueError("U1 not confirmed in configuration; no container probe started")
        # A native child under strace proves ptrace works, rather than just inspecting CapAdd.
        name = "fuzzctl-doctor-" + uuid4().hex
        try:
            output = self.command(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--name",
                    name,
                    "--pull=never",
                    "--network=none",
                    "--read-only",
                    "--cap-add=SYS_PTRACE",
                    "--security-opt=seccomp=unconfined",
                    "--entrypoint",
                    "strace",
                    self.config.agent_image,
                    "-f",
                    "-e",
                    "trace=execve",
                    "/bin/true",
                ],
                include_stderr=True,
            )
            if 'execve("/bin/true"' not in output:
                raise ValueError("native probe exited without the required strace exec evidence")
            with (self.output / "ptrace.log").open("x", encoding="utf-8") as log:
                log.write(output + "\n")
        finally:
            # A client timeout does not imply docker run stopped the daemon-side container.
            present = self.command(["docker", "ps", "-aq", "--filter", f"name=^/{name}$"])
            if present:
                self.command(["docker", "rm", "-f", name])
            if self.command(["docker", "ps", "-aq", "--filter", f"name=^/{name}$"]):
                raise ValueError("doctor ptrace probe cleanup incomplete; container may remain")
        return "native strace child exited successfully; raw evidence saved in ptrace.log"

    def ports(self) -> str:
        for port in self.config.ports:
            with socket.socket() as probe:
                if platform.system() == "Windows":
                    probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                probe.bind(("127.0.0.1", port))
        return "configured loopback ports available"

    def model_endpoint(self) -> str:
        if getattr(self.config, "mode", "stub") == "real":
            # The real model runs inside each case network; probing it from the host would
            # test the wrong endpoint, so the per-case preflight owns that check.
            return "case-local model container; probed inside each case network"
        if not self.config.evaluation_scope_confirmed and urlsplit(
            self.config.model_endpoint
        ).hostname not in {"127.0.0.1", "::1", "localhost"}:
            raise ValueError("U1 not confirmed; remote endpoint check disabled")
        request = Request(
            self.config.model_endpoint + "/models", headers={"Accept": "application/json"}
        )
        # Never forward ambient proxy credentials or use a public health endpoint.
        with build_opener(ProxyHandler({}), NoRedirect()).open(
            request, timeout=self.config.timeout_seconds
        ) as response:
            result = json.loads(response.read(1024 * 1024))
        if not isinstance(result, dict) or not isinstance(result.get("data"), list):
            raise ValueError("model endpoint returned an invalid model list")
        if not all(isinstance(item, dict) for item in result["data"]):
            raise ValueError("model endpoint returned invalid model entries")
        if not any(item.get("id") == self.config.model_id for item in result["data"]):
            raise ValueError("configured model absent from endpoint model list")
        return "configured model listed by endpoint (not harness compatibility proof)"

    def context(self) -> str:
        if self.config.context_length is None:
            raise ValueError("required context length unknown; configure a verified value")
        return f"declared context_length={self.config.context_length}; retain verification source"

    def disk(self) -> str:
        free = shutil.disk_usage(self.output).free
        if free < self.config.min_free_bytes:
            raise ValueError("insufficient free space")
        return f"free_bytes={free}; footprint limit verified separately in TASK-16"


def diagnose(backend: HostChecks) -> dict:
    checks = []
    for name in (
        "linux",
        "docker",
        "ptrace",
        "image",
        "ports",
        "model_endpoint",
        "context",
        "disk",
    ):
        try:
            checks.append(Check(name, "pass", getattr(backend, name)()))
        except (OSError, ValueError, subprocess.SubprocessError, KeyError, TypeError) as exc:
            # External command output may include host details or authentication; do not echo it.
            reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
            checks.append(Check(name, "missing", reason))
    return {
        "schema_version": "1.0",
        "complete": all(check.status == "pass" for check in checks),
        "checks": [asdict(check) for check in checks],
    }
