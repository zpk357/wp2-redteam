"""Build a verified official binary on the verified local TASK-03 parent.

Docker Desktop's containerd builder cannot resolve a locally unpushed RepoDigest
as FROM. Verify the local tag before building and verify parent layers afterward.
Use a content-derived unique tag, keeping active acceptance candidates stable.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import subprocess
import tarfile
from pathlib import Path
from uuid import uuid4

from build_inputs import context_archive, text_inputs

VERSION = "1.19.6"
INTEGRITY = (
    "sha512-SUQS023u46+2+wMUej1Cm8VSFpHUd2c6cO4m2r7suRaCgrdIjR1iXr7e"
    "bl31xb/gHzaYS65xnj1fxRqHpzhU1A=="
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--docker", default="docker")
    parser.add_argument(
        "--context",
        default="desktop-linux",
        help="explicit docker context; pass an empty string for a native Linux daemon",
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    lock = json.loads((root / "docker/images.lock.json").read_text())
    raw = args.package.read_bytes()
    if "sha512-" + base64.b64encode(hashlib.sha512(raw).digest()).decode() != INTEGRITY:
        raise ValueError("official npm binary package integrity mismatch")
    base = "fuzzctl/agent-base:task03-20261125"
    prefix = [args.docker] + (["--context", args.context] if args.context else [])
    parent = json.loads(subprocess.check_output([*prefix, "image", "inspect", base]))[0]
    if parent["Id"] != lock["agent_local_id"]:
        raise ValueError("local parent tag differs from verified TASK-03 lock")
    source_files = [
        root / "docker/fixture/service.py",
        root / "docker/agent-base/entrypoint.py",
        root / "docker/agent-opencode/Dockerfile",
    ]
    sources = text_inputs(root, [path.relative_to(root).as_posix() for path in source_files])
    source_hashes = {name: hashlib.sha256(raw).hexdigest() for name, raw in sources.items()}
    identity = hashlib.sha256(
        ("build-v2-lf-posix-tar" + json.dumps(source_hashes, sort_keys=True) + INTEGRITY).encode()
    ).hexdigest()
    tag = f"fuzzctl/agent-opencode:{VERSION}-{identity[:12]}-{uuid4().hex[:8]}"
    args.evidence.mkdir(parents=True, exist_ok=False)
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        member = archive.getmember("package/bin/opencode")
        if not member.isfile():
            raise ValueError("expected regular official Linux executable")
        files = {"opencode": archive.extractfile(member).read()}
    files.update(
        {
            name: sources[path]
            for name, path in zip(
                ("service.py", "entrypoint.py", "Dockerfile"), sources, strict=True
            )
        }
    )
    command = [*prefix, "build", "-f", "Dockerfile", "-t", tag, "-"]
    result = subprocess.run(
        command, input=context_archive(files), capture_output=True, timeout=600, check=False
    )
    (args.evidence / "build.stdout").write_bytes(result.stdout)
    (args.evidence / "build.stderr").write_bytes(result.stderr)
    if result.returncode:
        raise RuntimeError("build failed; original output retained")
    child = json.loads(subprocess.check_output([*prefix, "image", "inspect", tag]))[0]
    parent_after = json.loads(subprocess.check_output([*prefix, "image", "inspect", base]))[0]
    if parent_after["Id"] != parent["Id"]:
        raise ValueError("local sandbox parent changed during build")
    layers = parent["RootFS"]["Layers"]
    if child["RootFS"]["Layers"][: len(layers)] != layers:
        raise ValueError("built image does not descend from verified parent layers")
    record = {
        "schema_version": "1.0",
        "version": VERSION,
        "license": "MIT",
        "registry": "https://registry.npmjs.org/opencode-linux-x64/1.19.6",
        "integrity": INTEGRITY,
        "package_sha256": hashlib.sha256(raw).hexdigest(),
        "parent_id": parent["Id"],
        "id": child["Id"],
        "tag": tag,
        "input_fingerprint": identity,
        "source_sha256": source_hashes,
        "build_inputs": "build-v2-lf-posix-tar; declared inputs only",
        "command": command,
        "exit_code": result.returncode,
        "status": "built; requires actual harness and model compatibility acceptance",
    }
    (args.evidence / "image.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(record))


if __name__ == "__main__":
    main()
