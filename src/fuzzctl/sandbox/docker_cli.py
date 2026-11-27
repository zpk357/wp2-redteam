"""Explicit-context Docker CLI transport; no global prune or implicit image pull."""

from __future__ import annotations

import hashlib
import io
import json
import os
import platform
import subprocess
import tarfile
import tempfile
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from fuzzctl.sandbox.ownership import Owner, Resource, cleanup_plan


class DockerError(OSError):
    pass


@contextmanager
def desktop_transport_lock(executable):
    """Serialize WSL->Windows CLI launches; container workloads remain concurrent."""
    if platform.system() != "Linux" or not str(executable).lower().endswith(".exe"):
        yield
        return
    import fcntl

    lock = Path(tempfile.gettempdir()) / f"fuzzctl-desktop-cli-{os.getuid()}.lock"
    with lock.open("a") as descriptor:
        fcntl.flock(descriptor.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(descriptor.fileno(), fcntl.LOCK_UN)


class DockerCLI:
    def __init__(self, output: Path, *, executable: str | None = None, context: str | None = None):
        self.executable = executable or os.environ.get("FUZZCTL_DOCKER_CLI", "docker")
        # Docker Desktop names its daemon context; a native Linux host has none. The context is
        # always explicit (never the ambient default) and can be cleared for native daemons.
        self.context = (
            os.environ.get("FUZZCTL_DOCKER_CONTEXT", "desktop-linux")
            if context is None
            else context
        )
        self.output = output
        output.mkdir(parents=True, exist_ok=True)
        self.sequence = 0

    def call(
        self, *args: str, input: bytes | None = None, timeout: float = 60, check: bool = True
    ) -> subprocess.CompletedProcess:
        self.sequence += 1
        stem = self.output / f"{self.sequence:04}"
        command = [self.executable]
        if self.context:
            command += ["--context", self.context]
        command += list(args)
        # No model authentication inheritance; stdin (including fake creds) is never logged.
        env = {
            key: value
            for key, value in os.environ.items()
            if key
            in {
                "PATH",
                "SystemRoot",
                "WINDIR",
                "TEMP",
                "TMP",
                "HOME",
                "USERPROFILE",
                "WSL_INTEROP",
                "WSL_DISTRO_NAME",
            }
        }
        env.update(OTEL_SDK_DISABLED="true", DOCKER_CLI_OTEL_SDK_DISABLED="true")
        started = datetime.now(UTC).isoformat()
        try:
            with desktop_transport_lock(self.executable):
                result = subprocess.run(
                    command, input=input, capture_output=True, timeout=timeout, env=env
                )
        except subprocess.TimeoutExpired as exc:
            stem.with_suffix(".json").write_text(
                json.dumps(
                    {
                        "args": args,
                        "started": started,
                        "exit_code": None,
                        "error": "timeout",
                        "timeout": timeout,
                    }
                ),
                encoding="utf-8",
            )
            raise DockerError(
                "Docker command timed out; daemon resources require owned cleanup"
            ) from exc
        stem.with_suffix(".stdout").write_bytes(result.stdout)
        stem.with_suffix(".stderr").write_bytes(result.stderr)
        stem.with_suffix(".json").write_text(
            json.dumps(
                {
                    "args": args,
                    "context": self.context,
                    "started": started,
                    "exit_code": result.returncode,
                    "platform": platform.platform(),
                    "stdin_logged": False,
                    "telemetry_sdk_disabled": True,
                    "stdout_sha256": hashlib.sha256(result.stdout).hexdigest(),
                    "stderr_sha256": hashlib.sha256(result.stderr).hexdigest(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        if check and result.returncode:
            raise DockerError(f"Docker {args[0]} failed ({result.returncode}); receipt {stem.name}")
        return result

    def text(self, *args: str, **kwargs) -> str:
        return self.call(*args, **kwargs).stdout.decode("utf-8").strip()

    def require_desktop(self) -> dict:
        """Require an authorized Linux daemon.

        Docker Desktop remains the local default. A dedicated Linux host is accepted only when
        FUZZCTL_DOCKER_NATIVE=1 is set for that host, so WSL's separate engine is never picked up
        silently and the original local-device guard keeps its meaning.
        """
        if platform.system() != "Linux":
            raise DockerError("container evaluation must be controlled from WSL2/Linux")
        info = json.loads(self.text("info", "--format", "{{json .}}"))
        native = os.environ.get("FUZZCTL_DOCKER_NATIVE") == "1"
        if info.get("OSType") != "linux":
            raise DockerError("expected a Linux container daemon")
        if info.get("OperatingSystem") != "Docker Desktop" and not native:
            raise DockerError(
                "expected Docker Desktop Linux daemon; set FUZZCTL_DOCKER_NATIVE=1 only on an "
                "authorized Linux host"
            )
        return {
            **{key: info[key] for key in ("Name", "ServerVersion", "OSType", "OperatingSystem")},
            "native_linux": info.get("OperatingSystem") != "Docker Desktop",
        }

    def inspect(self, kind: str, resource_id: str) -> Resource | None:
        result = self.call(kind, "inspect", resource_id, check=False)
        if result.returncode:
            # A daemon outage is never equivalent to a resource being absent.
            error = result.stderr.decode("utf-8", errors="replace").lower()
            if "no such" in error or "not found" in error:
                return None
            raise OSError("resource inspection failed")
        data = json.loads(result.stdout)[0]
        labels = data.get("Config", {}).get("Labels") if kind == "container" else data.get("Labels")
        actual_id = data.get("Name") if kind == "volume" else data.get("Id")
        return Resource(kind, actual_id, labels or {})

    def inventory(self, owner: Owner) -> list[Resource]:
        resources = []
        for kind in ("container", "network", "volume"):
            list_args = [kind, "ls", "-q"]
            if kind == "container":
                list_args.append("-a")
            for label in owner.docker_filter["label"]:
                list_args.extend(["--filter", label])
            for item in self.text(*list_args).splitlines():
                resource = self.inspect(kind, item)
                if resource:
                    resources.append(resource)
        return resources

    def remove(self, kind: str, resource_id: str) -> None:
        arguments = [kind, "rm"]
        if kind == "container":
            arguments.append("--force")
        self.call(*arguments, resource_id)

    @staticmethod
    def label_args(owner: Owner) -> list[str]:
        return [
            item for key, value in owner.labels.items() for item in ("--label", f"{key}={value}")
        ]

    def require_owned(self, container: str, owner: Owner) -> Resource:
        resource = self.inspect("container", container)
        if resource is None:
            raise DockerError("owned container absent")
        cleanup_plan(owner, [resource])
        return resource

    def put_files(
        self,
        container: str,
        owner: Owner,
        target: str,
        files: dict[str, bytes],
        *,
        mode: int = 0o444,
    ) -> None:
        self.require_owned(container, owner)
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode="w") as archive:
            for name, raw in files.items():
                path = PurePosixPath(name)
                if path.is_absolute() or ".." in path.parts:
                    raise ValueError("unsafe archive path")
                item = tarfile.TarInfo(name)
                item.size, item.mode = len(raw), mode
                archive.addfile(item, io.BytesIO(raw))
        self.call("exec", "-i", container, "tar", "-xf", "-", "-C", target, input=stream.getvalue())

    def collect_directory(
        self, container: str, owner: Owner, source: str, destination: Path
    ) -> None:
        self.require_owned(container, owner)
        running = self.text("container", "inspect", "--format", "{{.State.Running}}", container)
        if running == "true":
            data = self.call("exec", container, "tar", "-C", source, "-cf", "-", ".").stdout
        else:
            data = self.call("cp", f"{container}:{source}/.", "-").stdout
        destination.mkdir(parents=True, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            for member in archive.getmembers():
                if member.name == "." and member.isdir():
                    continue
                path = PurePosixPath(member.name)
                if path.is_absolute() or ".." in path.parts or member.issym() or member.islnk():
                    raise ValueError("untrusted archive link or path")
                target = destination / member.name
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                elif member.isfile():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open("xb") as output:
                        output.write(archive.extractfile(member).read())
                else:
                    raise ValueError("unsupported archive entry")
