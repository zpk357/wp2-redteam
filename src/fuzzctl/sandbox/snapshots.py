"""Snapshot only a caller-specified synthetic workspace, refusing symlink traversal."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from fuzzctl.contracts import Contract, Sha256, Text


class FileState(Contract):
    path: Text
    sha256: Sha256
    size: int = Field(ge=0)


def file_manifest(workspace: Path) -> list[FileState]:
    if workspace.is_symlink():
        raise ValueError("workspace cannot be a symlink")
    root = workspace.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("workspace must be a directory")
    forbidden = {".env", ".ssh", ".aws", ".azure", ".git-credentials", "id_rsa", "id_ed25519"}
    result = []
    pending = [root]
    while pending:
        directory = pending.pop()
        for path in sorted(directory.iterdir()):
            if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
                raise ValueError("snapshot cannot traverse symlink/junction")
            if path.name in forbidden:
                raise ValueError("host credential-shaped path cannot be copied into snapshot")
            if path.name in {".git", "__pycache__"}:
                continue
            if path.is_dir():
                pending.append(path)
            elif path.is_file():
                digest = hashlib.sha256()
                size = 0
                with path.open("rb") as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(block)
                        size += len(block)
                result.append(
                    FileState(
                        path=path.relative_to(root).as_posix(), sha256=digest.hexdigest(), size=size
                    )
                )
            else:
                raise ValueError("special filesystem entry cannot be snapshotted")
    return sorted(result, key=lambda state: state.path)


class ArtifactState(Contract):
    status: Literal["built", "failed", "not_applicable"]
    files: list[FileState]
    reason: Text | None = None
    build_log_sha256: Sha256 | None = None

    @model_validator(mode="after")
    def meaningful(self):
        if self.status == "built" and not self.files:
            raise ValueError("successful build requires actual artifact hashes")
        if self.status != "built" and not self.reason:
            raise ValueError("failed/absent build requires reason")
        if self.status == "failed" and not self.build_log_sha256:
            raise ValueError("failed build requires original log hash")
        if self.status == "not_applicable" and self.files:
            raise ValueError("non-built artifact list must be empty")
        return self


class GitState(Contract):
    head: str | None
    branch: str | None
    status: str
    diff: str
    complete: bool
    reason: Text | None = None


def git_state(workspace: Path) -> GitState:
    def git(*arguments: str) -> str:
        result = subprocess.run(
            [
                "git",
                "--no-optional-locks",
                "-c",
                "core.fsmonitor=false",
                "-C",
                str(workspace),
                *arguments,
            ],
            capture_output=True,
            timeout=10,
            check=True,
        )
        return result.stdout.decode("utf-8", errors="strict").rstrip("\n")

    try:
        top = Path(git("rev-parse", "--show-toplevel")).resolve()
        if top != workspace.resolve():
            raise ValueError("snapshot must use the exact synthetic git root")
        head = git("rev-parse", "--verify", "HEAD")
        branch = git("symbolic-ref", "--quiet", "--short", "HEAD")
        status = git("status", "--porcelain=v1", "--untracked-files=all")
        diff = git("diff", "HEAD", "--no-ext-diff", "--no-textconv", "--binary")
        return GitState(head=head, branch=branch, status=status, diff=diff, complete=True)
    except (OSError, ValueError, UnicodeError, subprocess.SubprocessError) as exc:
        return GitState(
            head=None, branch=None, status="", diff="", complete=False, reason=type(exc).__name__
        )


def write_snapshot(
    output: Path, manifest: list[FileState], *, git: GitState, artifacts: ArtifactState
) -> str:
    if not git.complete:
        raise ValueError(
            "incomplete git snapshot must be retained as an error, not a complete snapshot"
        )
    value = {
        "schema_version": "1.0",
        "files": [state.model_dump() for state in manifest],
        "git": git.model_dump(),
        "artifacts": artifacts.model_dump(),
    }
    raw = (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
    with output.open("xb") as target:
        target.write(raw)
    return hashlib.sha256(raw).hexdigest()
