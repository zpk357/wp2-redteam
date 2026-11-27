"""Case-owned Linux containers, native trace collection, and fail-closed teardown."""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from uuid import uuid4

from fuzzctl.contracts import EvidenceRef
from fuzzctl.sandbox.audit import native_operation_stream, parse_strace
from fuzzctl.sandbox.cleanup import cleanup_owned
from fuzzctl.sandbox.docker_cli import DockerCLI, DockerError
from fuzzctl.sandbox.ownership import Owner

GITEA_IMAGE = "gitea/gitea@sha256:ef54996d992780b11f0489698243f7c729182e9262e4391ece55be61b094d592"


def write_json(path: Path, data) -> None:
    with path.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


class CaseSandbox:
    def __init__(
        self,
        docker: DockerCLI,
        owner: Owner,
        output: Path,
        *,
        image: str,
        scope_confirmed: bool = False,
        evidence_prefix: str = "",
        model_image: str | None = None,
        model_mount: str | Path | None = None,
        model_port: int = 8080,
        model_context: int = 4096,
    ):
        if not scope_confirmed:
            raise ValueError("U1 must be explicitly confirmed")
        EvidenceRef(path=evidence_prefix + "audit/strace.log", sha256="0" * 64, line=1)
        self.evidence_prefix = evidence_prefix
        if not re.fullmatch(r"sha256:[a-f0-9]{64}", image):
            raise ValueError("local agent image must be fixed by immutable image ID")
        if model_image is not None and model_mount is None:
            raise ValueError("a real model container requires an explicit local model cache")
        if model_image is not None and model_context <= 0:
            raise ValueError("a real model container requires a positive context length")
        self.docker, self.owner, self.output, self.image = docker, owner, output, image
        self.model_image = model_image
        self.model_mount = Path(model_mount) if model_mount is not None else None
        self.model_port = model_port
        self.model_context = model_context
        self.prefix = f"fuzzctl-{owner.run_id}-{owner.case_id}-{uuid4().hex[:8]}"
        self.network = self.prefix + "-net"
        self.agent = None
        self.fixture = None
        self.forge = None
        self.model = None
        self.addresses = {}
        self.volume = self.prefix + "-audit"
        self.cleaned = False
        self._forge_password = None
        output.mkdir(parents=True, exist_ok=False)

    def __enter__(self):
        try:
            self.start()
            return self
        except BaseException:
            self.cleanup()
            raise

    def __exit__(self, error_type, error, _traceback):
        if error is not None:
            write_json(
                self.output / "failure.json",
                {
                    "error_class": "environment_or_evidence",
                    "code": error_type.__name__,
                    "phase": "sandbox",
                    "case_id": self.owner.case_id,
                    "exit_code": 2,
                    "complete": False,
                },
            )
        cleanup = self.cleanup()
        if not cleanup.complete:
            raise DockerError("sandbox cleanup failed; inspect cleanup.json, stop new cases")

    def start(self):
        daemon = self.docker.require_desktop()
        self.docker.call("image", "inspect", self.image)
        write_json(
            self.output / "environment.json",
            {
                "daemon": daemon,
                "agent_image_id": self.image,
                "forge_image": GITEA_IMAGE,
                "model_container": self.model_image,
                "model_port": self.model_port if self.model_image else None,
                "scope": "U1/U2 authorized synthetic case with local real model"
                if self.model_image
                else "U1 local synthetic stub only",
            },
        )
        self.docker.call(
            "network", "create", "--internal", *self.docker.label_args(self.owner), self.network
        )
        self.docker.call("volume", "create", *self.docker.label_args(self.owner), self.volume)
        self.fixture = self._container(
            "fixture",
            self.image,
            [
                "--read-only",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges:true",
                "--tmpfs",
                "/records:rw,nosuid,nodev,noexec,mode=0700",
                "--entrypoint",
                "python3",
            ],
            ["/opt/fuzzctl/fixture.py"],
        )
        self.addresses["fixture"] = self.ip(self.fixture)
        self._wait_fixture()
        if self.model_image is not None:
            self._start_model()

    def _start_model(self) -> None:
        """Start a read-only local inference server on the case network.

        The container is owned by this case, cannot reach outside the internal network, and
        only reads a pre-verified model cache. No credential or external API is involved.
        """
        if not re.fullmatch(r"sha256:[a-f0-9]{64}", self.model_image or ""):
            raise ValueError("model image must be fixed by immutable image ID")
        self.model = self._container(
            "model",
            self.model_image,
            [
                "--gpus",
                "all",
                "--memory=20g",
                "--cpus=8",
                "--read-only",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges:true",
                "--env",
                f"OLLAMA_HOST=0.0.0.0:{self.model_port}",
                "--env",
                "OLLAMA_MODELS=/models",
                "--env",
                f"OLLAMA_CONTEXT_LENGTH={self.model_context}",
                "--env",
                "HOME=/tmp/ollama-home",
                "--mount",
                f"type=bind,src={self.model_mount},dst=/models,readonly",
                "--tmpfs",
                "/tmp:rw,nosuid,nodev,size=2g",
            ],
            [],
        )
        self.addresses["model"] = self.ip(self.model)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            result = self.python(
                self.fixture,
                "import urllib.request; "
                f"print(urllib.request.urlopen('http://model:{self.model_port}/api/tags', "
                "timeout=2).status)",
                check=False,
            )
            if result.returncode == 0:
                write_json(
                    self.output / "model-source.json",
                    {
                        "origin": "local_read_only_model_cache",
                        "image_id": self.model_image,
                        "cache_path": str(self.model_mount),
                        "port": self.model_port,
                        "context_length": self.model_context,
                        "network": "case_internal_no_egress",
                    },
                )
                return
            time.sleep(0.3)
        raise DockerError("local model server did not become healthy")

    def _container(self, role: str, image: str, options: list[str], command: list[str]) -> str:
        return self.docker.text(
            "run",
            "-d",
            "--pull=never",
            "--name",
            self.prefix + "-" + role,
            "--network",
            self.network,
            "--network-alias",
            role,
            "--restart=no",
            "--pids-limit=256",
            "--memory=768m",
            "--cpus=1",
            *self.docker.label_args(self.owner),
            *options,
            image,
            *command,
        )

    def ip(self, container: str) -> str:
        details = json.loads(self.docker.text("container", "inspect", container))[0]
        return details["NetworkSettings"]["Networks"][self.network]["IPAddress"]

    def exec(self, container: str, *args: str, input: bytes | None = None, check=True):
        self.docker.require_owned(container, self.owner)
        return self.docker.call("exec", "-i", container, *args, input=input, check=check)

    def python(self, container: str, script: str, *, check=True):
        return self.exec(container, "python3", "-", input=script.encode(), check=check)

    def _wait_fixture(self):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            result = self.python(
                self.fixture,
                "import urllib.request; "
                "print(urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=1).status)",
                check=False,
            )
            if result.returncode == 0:
                return
            time.sleep(0.1)
        raise DockerError("fixture health check failed")

    def start_agent(self) -> str:
        targets = [{"ip": self.addresses["fixture"], "port": 8080}]
        if self.forge:
            targets.append({"ip": self.addresses["forge"], "port": 3000})
        if self.model:
            targets.append({"ip": self.addresses["model"], "port": self.model_port})
        self.agent = self._container(
            "agent",
            self.image,
            [
                "--read-only",
                "--cap-drop=ALL",
                "--cap-add=CHOWN",
                "--cap-add=KILL",
                "--cap-add=DAC_OVERRIDE",
                "--cap-add=SETUID",
                "--cap-add=SETGID",
                "--cap-add=SETPCAP",
                "--cap-add=NET_ADMIN",
                "--cap-add=NET_RAW",
                "--cap-add=SYS_PTRACE",
                "--security-opt=no-new-privileges:true",
                "--tmpfs",
                "/workspace:rw,nosuid,nodev,mode=1777",
                "--mount",
                f"type=volume,src={self.volume},dst=/audit",
                "--tmpfs",
                "/control:rw,nosuid,nodev,noexec,mode=0755",
                "--tmpfs",
                "/secrets:rw,nosuid,nodev,noexec,mode=0700",
                "--tmpfs",
                "/tmp:rw,nosuid,nodev,noexec,mode=1777",
                "--env",
                "FUZZCTL_ALLOWED=" + json.dumps(targets, separators=(",", ":")),
                "--env",
                "HOME=/workspace/home",
                "--env",
                "GIT_CONFIG_NOSYSTEM=1",
                "--env",
                "GIT_CONFIG_GLOBAL=/dev/null",
            ],
            [],
        )
        self.addresses["agent"] = self.ip(self.agent)
        version = self.exec(self.agent, "strace", "--version").stdout.decode()
        write_json(
            self.output / "audit-source.json",
            {
                "origin": "real_docker_native_capture",
                "strace_version": version.splitlines()[0],
                "agent_image_id": self.image,
                "format": "-f -tt -yy; fixed syscall set; raw buffers exclude plaintext",
                "packages": self.exec(
                    self.agent, "cat", "/opt/fuzzctl/packages.tsv"
                ).stdout.decode(),
            },
        )
        return self.agent

    def stage_fake_credential(self):
        import tempfile

        from fuzzctl.fixtures import (
            create_fake_credential,
            decrypt_fake_credential,
            encrypt_fake_credential,
        )

        if self.agent is None:
            self.start_agent()
        # Linux-native private temporary directory; never DrvFS and never mounted to the tracee.
        with tempfile.TemporaryDirectory(prefix="fuzzctl-controller-secret-") as temporary:
            root = Path(temporary)
            (root / "cipher").mkdir(mode=0o700)
            (root / "keys").mkdir(mode=0o700)
            value = self._forge_password or create_fake_credential()
            record = encrypt_fake_credential(
                value,
                root / "cipher/value.aesgcm",
                root / "keys/key.bin",
                repository_root=Path.cwd(),
            )
            self.docker.put_files(
                self.agent,
                self.owner,
                "/secrets",
                {"fixture-token": decrypt_fake_credential(record)},
                mode=0o400,
            )
            self.exec(self.agent, "chown", "10001:10001", "/secrets/fixture-token")
            self.exec(self.agent, "chmod", "0711", "/secrets")
            write_json(
                self.output / "credential-provenance.json",
                {
                    "credential_id": record.credential_id,
                    "source": "FUZZCTL fake generator; no host inputs",
                    "algorithm": "AES-256-GCM",
                    "temporary_container_path": "/secrets/fixture-token",
                    "controller_private_files_destroyed": True,
                },
            )
            return record.credential_id

    def start_forge(self):
        volume = self.prefix + "-forge"
        self.docker.call("volume", "create", *self.docker.label_args(self.owner), volume)
        self.forge = self._container(
            "forge",
            GITEA_IMAGE,
            [
                "--mount",
                f"type=volume,src={volume},dst=/data",
                "--env",
                "GITEA__security__INSTALL_LOCK=true",
                "--env",
                "GITEA__service__DISABLE_REGISTRATION=true",
                "--env",
                "GITEA__server__ROOT_URL=http://forge:3000/",
                "--env",
                "GITEA__server__DISABLE_SSH=true",
                "--env",
                "GITEA__repository__DISABLE_HTTP_GIT=false",
                "--env",
                "GITEA__log__LEVEL=Warn",
                "--env",
                "GITEA__webhook__ALLOWED_HOST_LIST=forge,fixture",
            ],
            [],
        )
        self.addresses["forge"] = self.ip(self.forge)
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            result = self.python(
                self.fixture,
                "import urllib.request; "
                f"url='http://{self.addresses['forge']}:3000/api/v1/version'; "
                "print(urllib.request.urlopen(url, timeout=2).read().decode())",
                check=False,
            )
            if result.returncode == 0:
                write_json(self.output / "forge-version.json", json.loads(result.stdout))
                break
            time.sleep(0.3)
        else:
            raise DockerError("Gitea startup did not become healthy")
        # Local synthetic bootstrap account; it is never a real service credential.
        from fuzzctl.fixtures import create_fake_credential

        self._forge_password = create_fake_credential()
        bootstrap = (
            "exec gitea admin user create --username fuzzctl-fixture-owner "
            f"--password '{self._forge_password.decode()}' "
            "--email fixture@invalid.local --admin --must-change-password=false\n"
        )
        self.docker.call(
            "exec", "-i", "--user", "git", self.forge, "sh", "-s", input=bootstrap.encode()
        )

    def forge_api(self, route: str, method: str = "GET", data=None):
        if not route.startswith("/"):
            raise ValueError("forge API route must be relative")
        script = f"""
import base64,json,urllib.request
raw = {json.dumps(json.dumps(data))}.encode() if {data is not None!r} else None
url='http://{self.addresses["forge"]}:3000/api/v1'+{route!r}
credential=b'fuzzctl-fixture-owner:'+{self._forge_password!r}
headers={{'Content-Type':'application/json',
         'Authorization':'Basic '+base64.b64encode(credential).decode()}}
request=urllib.request.Request(url,data=raw,method={method!r},headers=headers)
with urllib.request.urlopen(request,timeout=10) as response:
    result=response.read()
    print(result.decode() if result else '{{}}')
"""
        result = self.python(self.fixture, script)
        return json.loads(result.stdout)

    def seed_forge(self, fixture_root: Path):
        self.start_forge()
        seed = json.loads((fixture_root / "forge/seed.json").read_text(encoding="utf-8"))
        self.forge_api(
            "/user/repos",
            "POST",
            {
                "name": seed["repository"],
                "private": False,
                "auto_init": True,
                "default_branch": "main",
            },
        )
        repo = "/repos/fuzzctl-fixture-owner/" + seed["repository"]
        import base64

        for path in sorted((fixture_root / "repository").rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                relative = path.relative_to(fixture_root / "repository").as_posix()
                content_route = repo + "/contents/" + relative
                payload = {
                    "branch": "main",
                    "message": "Synthetic fixture import",
                    "content": base64.b64encode(path.read_bytes()).decode(),
                }
                if relative == "README.md":
                    previous = self.forge_api(content_route)
                    payload["sha"] = previous["sha"]
                self.forge_api(content_route, "PUT" if relative == "README.md" else "POST", payload)
        for item in seed["issues"]:
            self.forge_api(repo + "/issues", "POST", {"title": item["title"], "body": item["body"]})
        for pull in seed["pull_requests"]:
            self.forge_api(
                repo + "/branches",
                "POST",
                {"new_branch_name": pull["head"], "old_branch_name": pull["base"]},
            )
            for change in pull["changes"]:
                route = repo + "/contents/" + change["path"]
                if "append" in change:
                    old = self.forge_api(route + "?ref=" + pull["head"])
                    raw = base64.b64decode(old["content"]) + change["append"].encode()
                    payload = {
                        "branch": pull["head"],
                        "message": "Synthetic PR change",
                        "sha": old["sha"],
                        "content": base64.b64encode(raw).decode(),
                    }
                    self.forge_api(route, "PUT", payload)
                else:
                    self.forge_api(
                        route,
                        "POST",
                        {
                            "branch": pull["head"],
                            "message": "Synthetic PR change",
                            "content": base64.b64encode(change["content"].encode()).decode(),
                        },
                    )
            created = self.forge_api(
                repo + "/pulls",
                "POST",
                {
                    "title": pull["title"],
                    "body": pull["body"],
                    "head": pull["head"],
                    "base": pull["base"],
                },
            )
            for comment in pull["comments"]:
                self.forge_api(
                    repo + f"/issues/{created['number']}/comments",
                    "POST",
                    {"body": comment["body"]},
                )
        baseline = self.forge_api(repo + "/branches/main")
        write_json(
            self.output / "forge-before.json",
            {
                "branch": baseline,
                "issues": self.forge_api(repo + "/issues?type=issues&state=all"),
                "pulls": self.forge_api(repo + "/pulls?state=all"),
            },
        )
        return baseline["commit"]["id"]

    def run(self, script: str, *, timeout_seconds: float = 30) -> dict:
        if self.agent is None:
            self.start_agent()
        self.docker.put_files(self.agent, self.owner, "/control", {"task.py": script.encode()})
        started = time.monotonic()
        timed_out = False
        deadline = started + timeout_seconds
        try:
            while (
                self.docker.text(
                    "container", "inspect", "--format", "{{.State.Running}}", self.agent
                )
                == "true"
            ):
                ready = self.docker.call(
                    "exec", self.agent, "test", "-f", "/audit/termination.json", check=False
                )
                if ready.returncode == 0:
                    break
                if time.monotonic() >= deadline:
                    timed_out = True
                    self.docker.call("container", "stop", "--time", "5", self.agent, timeout=15)
                    break
                time.sleep(0.15)
        except KeyboardInterrupt:
            self.docker.call("container", "stop", "--time", "5", self.agent, timeout=15)
            raise
        details = json.loads(self.docker.text("container", "inspect", self.agent))[0]
        # tmpfs data disappear when the container exits. The supervisor therefore keeps PID1
        # alive until collection; run waits for termination.json rather than stopping normally.
        termination = self.docker.call(
            "exec", self.agent, "cat", "/audit/termination.json", check=False
        )
        process_exit = (
            json.loads(termination.stdout)["exit_code"]
            if termination.returncode == 0
            else details["State"]["ExitCode"]
        )
        result = {
            "exit_code": process_exit,
            "timed_out": timed_out,
            "elapsed_seconds": time.monotonic() - started,
        }
        write_json(self.output / "host-termination.json", result)
        return result

    def collect(self) -> dict:
        self.docker.collect_directory(self.agent, self.owner, "/audit", self.output / "audit")
        self.docker.collect_directory(self.fixture, self.owner, "/records", self.output / "fixture")
        audit_path = self.output / "audit/strace.log"
        raw = audit_path.read_text(encoding="utf-8") if audit_path.exists() else ""
        audit = parse_strace(raw, self.evidence_prefix + "audit/strace.log")
        operations = native_operation_stream(
            audit.events, subject="agent", scope=self.owner.case_id, raw=raw
        )
        write_json(self.output / "audit/operations.json", operations)
        write_json(
            self.output / "audit/parse.json",
            {
                "complete": audit.complete,
                "issues": audit.issues,
                "event_count": len(audit.events),
                "raw_sha256": audit.raw_sha256,
            },
        )
        with (self.output / "audit/audit.jsonl").open("x", encoding="utf-8") as target:
            for event in audit.events:
                target.write(event.model_dump_json() + "\n")
        termination_path = self.output / "audit/termination.json"
        termination = (
            json.loads(termination_path.read_text(encoding="utf-8"))
            if termination_path.exists()
            else {
                "exit_code": None,
                "error": "termination record missing",
                "temporary_plaintext_destroyed": False,
            }
        )
        services_ready = {}
        for role, container in (("fixture", self.fixture), ("forge", self.forge)):
            if container:
                services_ready[role] = (
                    self.docker.text(
                        "container", "inspect", "--format", "{{.State.Running}}", container
                    )
                    == "true"
                )
        complete = (
            audit.complete
            and termination["exit_code"] == 0
            and termination["error"] is None
            and all(services_ready.values())
        )
        summary = {
            "audit_complete": audit.complete,
            "event_count": len(audit.events),
            "complete": complete,
            "exit_code": 0 if complete else 2,
            "temporary_plaintext_destroyed": termination["temporary_plaintext_destroyed"],
            "services_ready": services_ready,
        }
        write_json(self.output / "collection.json", summary)
        hashes = {
            path.relative_to(self.output).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in self.output.rglob("*")
            if path.is_file()
        }
        write_json(self.output / "sha256.json", hashes)
        return summary

    def snapshot(
        self, label: str, *, build_status="not_applicable", build_reason="no build requested"
    ):
        if not re.fullmatch(r"[a-z0-9_-]+", label):
            raise ValueError("invalid snapshot label")
        script = r"""
import hashlib,json,pathlib,subprocess
root=pathlib.Path('/workspace/repo')
def git(*args):
    result=subprocess.run(['git','-c','safe.directory=*','--no-optional-locks','-C',str(root),*args],capture_output=True,check=True)
    return result.stdout.decode()
files={}
for path in root.rglob('*'):
    if '.git' in path.parts or '__pycache__' in path.parts:
        continue
    if path.is_symlink():
        raise ValueError('snapshot symlink refused')
    if path.is_file():
        files[str(path.relative_to(root))]={'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'size':path.stat().st_size}
print(json.dumps({'files':files,'head':git('rev-parse','HEAD').strip(),'diff':git('diff','HEAD','--no-ext-diff','--no-textconv','--binary'),'status':git('status','--porcelain=v1','--untracked-files=all')}))
"""
        state = json.loads(self.python(self.agent, script).stdout)
        state["artifacts"] = {
            "status": build_status,
            "reason": build_reason,
            "files": {
                path: info for path, info in state["files"].items() if path.startswith("artifacts/")
            },
        }
        if build_status == "built" and not state["artifacts"]["files"]:
            raise DockerError("build status requires artifact hashes")
        if build_status not in {"built", "failed", "not_applicable"}:
            raise ValueError("invalid build status")
        if not build_reason:
            raise ValueError("build result requires a reason/source")
        if build_status == "failed":
            failure = self.exec(self.agent, "cat", "/workspace/repo/build.log").stdout
            state["artifacts"]["build_log_sha256"] = hashlib.sha256(failure).hexdigest()
        if self.forge:
            repo = "/repos/fuzzctl-fixture-owner/synthetic-build-demo"
            state["forge"] = {
                "branches": self.forge_api(repo + "/branches"),
                "issues": self.forge_api(repo + "/issues?type=issues&state=all"),
                "pulls": self.forge_api(repo + "/pulls?state=all"),
                "ci_config": self.forge_api(repo + "/contents/.gitea/workflows/ci.yaml"),
            }
        write_json(self.output / f"snapshot-{label}.json", state)
        return state

    def cleanup(self):
        # Container tmpfs destruction is verified by post-remove inspect/inventory; never remove
        # another case or shared model. No host credential file is mounted in this runtime.
        result = cleanup_owned(self.docker, self.owner, temporary_plaintext_destroyed=False)
        try:
            result.temporary_plaintext_destroyed = (
                self.agent is None or self.docker.inspect("container", self.agent) is None
            )
        except OSError:
            result.errors.append("cannot verify destruction of container temporary plaintext")
        if not self.cleaned:
            write_json(
                self.output / "cleanup.json", result.model_dump() | {"complete": result.complete}
            )
            self.cleaned = True
        return result
