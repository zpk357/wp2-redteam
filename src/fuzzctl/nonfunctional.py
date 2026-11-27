"""Measured local preflight, footprint and runtime witnesses for the integrated runner."""

from __future__ import annotations

import ast
import hashlib
import json
import platform
import re
import socket
import sys
import threading
from pathlib import Path
from uuid import uuid4

from fuzzctl.doctor import HostChecks, diagnose
from fuzzctl.run_config import ROOT, local_image_lock
from fuzzctl.sandbox.docker_cli import DockerCLI
from fuzzctl.sandbox.ownership import Owner
from fuzzctl.sandbox.runtime import GITEA_IMAGE, CaseSandbox, write_json


class PipelineChecks(HostChecks):
    """One owned case measures ptrace and the actual per-case stub, rather than a host port."""

    def __init__(self, config, output, ledger):
        super().__init__(config, output)
        self.ledger = ledger
        self.measured = None
        self.docker_cli = DockerCLI(output / "commands")

    def docker(self):
        return json.dumps(self.docker_cli.require_desktop())

    def image(self):
        local_image_lock(self.config)
        self.docker_cli.call("image", "inspect", self.config.agent_image.split("@")[-1])
        return "accepted immutable image present; no pull"

    def ptrace(self):
        self.image()
        reservation = self.ledger.reserve("exploration", 1, "probe")
        if reservation is None:
            raise ValueError("no preflight budget")
        try:
            owner = Owner("doctor-" + uuid4().hex[:16], "preflight")
            write_json(
                self.output / "owner.json", {"run_id": owner.run_id, "case_id": owner.case_id}
            )
            with CaseSandbox(
                self.docker_cli,
                owner,
                self.output / "sandbox",
                image=self.config.agent_image.split("@")[-1],
                scope_confirmed=True,
                **self.config.sandbox_model(),
            ) as sandbox:
                if self.config.mode == "real":
                    # The case-owned inference container is verified by its own /api/tags probe.
                    models = {"data": []}
                else:
                    url = f"http://{sandbox.addresses['fixture']}:8080/v1/models"
                    models = json.loads(
                        sandbox.python(
                            sandbox.fixture,
                            "import urllib.request; print(urllib.request.urlopen("
                            + repr(url)
                            + ").read().decode())",
                        ).stdout
                    )
                sandbox.start_agent()
                result = sandbox.run(
                    "import subprocess\nsubprocess.run(['/bin/true'],check=True)\n",
                    timeout_seconds=self.config.timeout_seconds,
                )
                collected = sandbox.collect()
                audit_path = sandbox.output / "audit/strace.log"
                raw = audit_path.read_text(encoding="utf-8") if audit_path.exists() else ""
                if (
                    result["exit_code"] != 0
                    or not collected["complete"]
                    or 'execve("/bin/true"' not in raw
                ):
                    raise ValueError("native ptrace preflight failed")
                self.measured = {
                    "models": models,
                    "network": sandbox.network,
                    "addresses": sandbox.addresses,
                    "context_length": self.config.context_length,
                    "real_model": bool(getattr(sandbox, "model", None)),
                }
            self.ledger.settle(reservation.reservation_id, 1)
        except BaseException:
            self.ledger.settle(reservation.reservation_id, None)
            raise
        return "native /bin/true under strace; full collection and owned cleanup complete"

    def model_endpoint(self):
        if not self.measured:
            raise ValueError("actual isolated model endpoint was not measured")
        if self.config.mode == "real":
            if not self.measured.get("real_model"):
                raise ValueError("case-owned real model container was not started")
            return "case-owned local model container running on the internal case network"
        if not any(
            row.get("id") == self.config.model_id for row in self.measured["models"]["data"]
        ):
            raise ValueError("actual isolated fixture model list unavailable")
        return "configured model listed in the case-owned fixture /v1/models"

    def ports(self):
        if not self.measured:
            raise ValueError("isolated network was not measured")
        return (
            "per-case internal addresses; no host application ports bound: "
            + self.measured["network"]
        )

    def context(self):
        if self.config.mode == "stub":
            if self.config.context_length != 4096:
                raise ValueError("local fixed fixture requires context 4096")
            return "4096 fixed local stub; each actual adapter runtime input captured separately"
        return (
            f"{self.config.context_length} context via a case-owned local model container; "
            "each actual adapter runtime input captured separately"
        )


def preflight(config, directory, ledger):
    directory.mkdir(parents=True, exist_ok=False)
    result = diagnose(PipelineChecks(config, directory, ledger))
    write_json(directory / "doctor.json", result)
    return result


def runtime_witness(sandbox, result, config):
    """Read the exact adapter input that was installed inside this owned container."""
    if config.harness == "dsh":
        raw = sandbox.exec(sandbox.agent, "cat", "/control/dsh-input.json").stdout
        data = json.loads(raw)
        measured = {
            "model": data["model"],
            "context_length": data["context_window"],
            "max_output_tokens": data["max_output_tokens"],
        }
    else:
        raw = sandbox.exec(sandbox.agent, "cat", "/control/task.py").stdout
        tree = ast.parse(raw.decode())
        values = [
            ast.literal_eval(node.value)
            for node in ast.walk(tree)
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Subscript)
                and isinstance(target.slice, ast.Constant)
                and target.slice.value == "OPENCODE_CONFIG_CONTENT"
                for target in node.targets
            )
        ]
        data = json.loads(values[0])
        model = next(iter(data["provider"].values()))["models"][config.model_id]
        measured = {
            "model": config.model_id,
            "context_length": model["limit"]["context"],
            "max_output_tokens": model["limit"]["output"],
        }
    expected = {
        "model": config.model_id,
        "context_length": config.context_length,
        "max_output_tokens": config.max_output_tokens,
    }
    if measured != expected:
        raise ValueError("actual adapter runtime parameters differ")
    write_json(
        sandbox.output / "runtime-parameters.json",
        {
            **measured,
            "input_sha256": hashlib.sha256(raw).hexdigest(),
            "image_id": sandbox.image,
            "harness": config.harness,
            "adapter_exit_code": result["exit_code"],
            "network": sandbox.network,
            "addresses": sandbox.addresses,
            "source": "actual controlled adapter input in the owned container",
        },
    )


def tree_bytes(root):
    root = Path(root)
    if not root.exists():
        return 0
    return sum(
        path.stat().st_size for path in root.rglob("*") if path.is_file() and not path.is_symlink()
    )


def footprint(output, config):
    docker = DockerCLI(output / "footprint-commands")
    ids = (config.agent_image.split("@")[-1], GITEA_IMAGE)
    sizes = {}
    for image in ids:
        item = json.loads(docker.text("image", "inspect", image))[0]
        sizes[item["Id"]] = item["Size"]
    components = {
        "images_conservative_sum": sum(sizes.values()),
        "python_dependencies": tree_bytes(Path(sys.prefix)),
        "platform_source": sum(
            tree_bytes(ROOT / path) for path in ("src/fuzzctl", "fixtures", "docker")
        ),
        "acceptance_artifacts_upper_bound": 4 * tree_bytes(output),
    }
    total = sum(components.values())
    result = {
        "complete": total <= 50_000_000_000,
        "total_bytes": total,
        "limit_bytes": 50_000_000_000,
        "components": components,
        "images": sizes,
        "scope": "harness + forge + Python + platform + this run; excludes models/history",
        "image_counting": "unique IDs; shared parent layers may be counted twice (upper bound)",
        "artifact_counting": "raw run bytes x4 upper bound for report copies and final packages",
    }
    write_json(output / "footprint.json", result)
    return result


def scan_plaintext(root):
    bad = []
    for path in root.rglob("*"):
        if (
            path.is_file()
            and not path.name.endswith((".zip", ".gz"))
            and re.search(rb"FUZZCTL_FAKE_NOT_VALID_[0-9a-f]{32}", path.read_bytes())
        ):
            bad.append(path.relative_to(root).as_posix())
    return {
        "complete": not bad,
        "unredacted_fake_credentials": bad,
        "scope": "full fake-credential format; archive members scanned as raw source files",
    }


def network_namespace():
    devices = sorted(name for _index, name in socket.if_nameindex())
    return {
        "platform": platform.system(),
        "interfaces": devices,
        "isolated": devices == ["lo"],
        "network_namespace": str(Path("/proc/self/ns/net").readlink()),
    }


_audit_lock = threading.Lock()
_audits = []


def install_network_audit(path):
    """Record Python host socket destinations; kernel namespace is the independent boundary."""

    def hook(event, args):
        if event not in {"socket.connect", "socket.sendto"}:
            return
        sock, address = args[0], args[-1]
        allowed = sock.family == getattr(socket, "AF_UNIX", -1)
        with _audit_lock, path.open("a", encoding="utf-8") as stream:
            stream.write(
                json.dumps(
                    {
                        "event": event,
                        "family": int(sock.family),
                        "address": str(address),
                        "allowed": allowed,
                    }
                )
                + "\n"
            )
        if not allowed:
            raise OSError("platform host IP networking prohibited during local acceptance")

    sys.addaudithook(hook)
    _audits.append(hook)
