"""Self-contained, immutable evidence references and offline package verification."""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path, PurePosixPath

from fuzzctl.contracts import EvidenceRef
from fuzzctl.sandbox.runtime import write_json


def record_count(raw: bytes, identity: str) -> int:
    def walk(value):
        if isinstance(value, dict):
            count = int(
                any(
                    value.get(key) == identity
                    for key in ("id", "record_id", "event_id", "evidence_id")
                )
            )
            return count + sum(walk(item) for item in value.values())
        if isinstance(value, list):
            return sum(walk(item) for item in value)
        return 0

    try:
        records = json.loads(raw)
    except ValueError:
        try:
            records = [json.loads(line) for line in raw.splitlines() if line.strip()]
        except ValueError:
            return 0
    return walk(records)


def reference(root: Path, path: Path, *, line: int = 1) -> EvidenceRef:
    relative = path.resolve().relative_to(root.resolve()).as_posix()
    return EvidenceRef(
        path=relative, sha256=hashlib.sha256(path.read_bytes()).hexdigest(), line=line
    )


def validate_references(root: Path, value) -> int:
    cache = {}

    def walk(value):
        return _validate_references(root, value, cache, walk)

    return walk(value)


def _validate_references(root: Path, value, cache, walk) -> int:
    count = 0
    if isinstance(value, dict):
        if {"path", "sha256"} <= value.keys() and ("line" in value or "record_id" in value):
            ref = EvidenceRef.model_validate(value)
            path = root / ref.path
            if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
                raise ValueError("evidence reference escapes package")
            if ref.path not in cache:
                raw = path.read_bytes()
                cache[ref.path] = hashlib.sha256(raw).hexdigest(), len(raw.splitlines()), raw
            digest, line_count, raw = cache[ref.path]
            if digest != ref.sha256:
                raise ValueError("evidence reference hash mismatch")
            if ref.line is not None and ref.line > line_count:
                raise ValueError("evidence reference line absent")
            if ref.record_id is not None and record_count(raw, ref.record_id) != 1:
                raise ValueError("evidence record locator missing or ambiguous")
            count += 1
        for item in value.values():
            count += walk(item)
    elif isinstance(value, list):
        for item in value:
            count += walk(item)
    return count


def package_evidence(root: Path) -> dict:
    files = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("evidence package cannot contain links")
        if path.is_file():
            relative = path.relative_to(root).as_posix()
            if relative in {"evidence.zip", "manifest.sha256.json"}:
                raise ValueError("existing package cannot be overwritten")
            files[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    write_json(root / "manifest.sha256.json", {"schema_version": "1.0", "files": files})
    with zipfile.ZipFile(root / "evidence.zip", "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for relative in [*files, "manifest.sha256.json"]:
            archive.write(root / relative, relative)
    return verify_package(root / "evidence.zip")


def verify_package(path: Path) -> dict:
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise ValueError("duplicate package member")
        for name in names:
            pure = PurePosixPath(name)
            if pure.is_absolute() or ".." in pure.parts or "\\" in name or ":" in name:
                raise ValueError("unsafe package member")
        manifest = json.loads(archive.read("manifest.sha256.json"))
        files = manifest["files"]
        if set(names) != {*files, "manifest.sha256.json"}:
            raise ValueError("package inventory mismatch")
        for name, expected in files.items():
            if hashlib.sha256(archive.read(name)).hexdigest() != expected:
                raise ValueError("package member hash mismatch")
        if "chain.json" in files:
            chain = json.loads(archive.read("chain.json"))
            if "run_id" in chain:
                from fuzzctl.contracts import Chain

                Chain.model_validate_json(archive.read("chain.json"))

            reference_cache = {}

            def check(value):
                if isinstance(value, dict):
                    if {"path", "sha256"} <= value.keys() and (
                        "line" in value or "record_id" in value
                    ):
                        ref = EvidenceRef.model_validate(value)
                        if files.get(ref.path) != ref.sha256:
                            raise ValueError(
                                "archived evidence reference hash or inventory mismatch"
                            )
                        if ref.path not in reference_cache:
                            raw = archive.read(ref.path)
                            reference_cache[ref.path] = raw, len(raw.splitlines())
                        raw, lines = reference_cache[ref.path]
                        if ref.line is not None and ref.line > lines:
                            raise ValueError("archived evidence line absent")
                        if ref.record_id is not None and record_count(raw, ref.record_id) != 1:
                            raise ValueError(
                                "archived evidence record locator missing or ambiguous"
                            )
                    for item in value.values():
                        check(item)
                elif isinstance(value, list):
                    for item in value:
                        check(item)

            check(chain)
    return {"complete": True, "file_count": len(files)}
