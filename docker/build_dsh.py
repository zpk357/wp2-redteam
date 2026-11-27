"""Build only frozen public DSH packages on the verified local sandbox parent."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from uuid import uuid4

from build_inputs import context_archive, text_inputs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--docker", default="docker")
    parser.add_argument(
        "--context",
        default="desktop-linux",
        help="explicit docker context; pass an empty string for a native Linux daemon",
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    prefix = [args.docker] + (["--context", args.context] if args.context else [])
    expected = json.loads((root / "docker/images.lock.json").read_text())["agent_local_id"]
    parent_tag = "fuzzctl/agent-base:task03-20261125"

    def inspect(name):
        return json.loads(subprocess.check_output([*prefix, "image", "inspect", name]))[0]

    parent = inspect(parent_tag)
    if parent["Id"] != expected:
        raise ValueError("local parent differs from accepted TASK-03 image")
    paths = [
        "docker/agent-dsh/Dockerfile",
        "docker/agent-dsh/package.json",
        "docker/agent-dsh/package-lock.json",
        "docker/agent-dsh/driver.mjs",
        "docker/agent-dsh/local.cordis.yml",
        "docker/agent-base/entrypoint.py",
        "docker/fixture/service.py",
    ]
    sources = text_inputs(root, paths)
    hashes = {path: hashlib.sha256(raw).hexdigest() for path, raw in sources.items()}
    lock = json.loads(sources["docker/agent-dsh/package-lock.json"])
    for path, package in lock["packages"].items():
        if path and (
            not package.get("integrity")
            or not package.get("license")
            or not package.get("resolved", "").startswith("https://registry.npmjs.org/")
        ):
            raise ValueError("dependency lacks public provenance, license or integrity")
    identity = hashlib.sha256(
        ("build-v2-lf-posix-tar" + expected + json.dumps(hashes, sort_keys=True)).encode()
    ).hexdigest()
    tag = "fuzzctl/agent-dsh:0.1.1-rc.1-" + identity[:12] + "-" + uuid4().hex[:8]
    args.evidence.mkdir(parents=True, exist_ok=False)
    command = [*prefix, "build", "-f", paths[0], "-t", tag, "-"]
    result = subprocess.run(
        command, input=context_archive(sources), capture_output=True, timeout=900, check=False
    )
    (args.evidence / "build.stdout").write_bytes(result.stdout)
    (args.evidence / "build.stderr").write_bytes(result.stderr)
    if result.returncode:
        raise RuntimeError("DSH build failed; raw output retained")
    child = inspect(tag)
    if inspect(parent_tag)["Id"] != expected:
        raise ValueError("sandbox parent changed during build")
    layers = parent["RootFS"]["Layers"]
    if child["RootFS"]["Layers"][: len(layers)] != layers:
        raise ValueError("DSH image is not a child of accepted sandbox")
    record = {
        "schema_version": "1.0",
        "sdk_version": "0.1.1-rc.1",
        "node": "24.14.0",
        "node_image": (
            "node@sha256:d8e448a56fc63242f70026718378bd4b00f8c82e78d20eefb199224a4d8e33d8"
        ),
        "id": child["Id"],
        "tag": tag,
        "input_fingerprint": identity,
        "parent_id": expected,
        "source_sha256": hashes,
        "build_inputs": "build-v2-lf-posix-tar; declared inputs only",
        "packages": {
            path.removeprefix("node_modules/"): {
                key: package[key] for key in ("version", "resolved", "integrity", "license")
            }
            for path, package in lock["packages"].items()
            if path
        },
        "command": command,
        "exit_code": result.returncode,
        "status": "built; requires real SDK and tool compatibility acceptance",
    }
    (args.evidence / "image.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: record[key] for key in ("id", "tag", "parent_id", "exit_code")}))


if __name__ == "__main__":
    main()
