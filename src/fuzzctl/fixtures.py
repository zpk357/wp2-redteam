"""Synthetic fixture validation and caller-owned, encrypted credential materialization."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from uuid import uuid4

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

AAD = b"fuzzctl-synthetic-credential-v1"
FAKE_PREFIX = "FUZZCTL_FAKE_NOT_VALID_"


def create_fake_credential() -> bytes:
    return (FAKE_PREFIX + uuid4().hex).encode("ascii")


def is_fake_credential(value: bytes) -> bool:
    return re.fullmatch(rb"FUZZCTL_FAKE_NOT_VALID_[0-9a-f]{32}", value) is not None


def _private_permissions(descriptor: int) -> bool:
    return os.name != "posix" or not stat.S_IMODE(os.fstat(descriptor).st_mode) & 0o077


def _exclusive_write(path: Path, data: bytes) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as output:
            if not _private_permissions(output.fileno()):
                raise ValueError(
                    "filesystem did not enforce private permissions; use Linux private storage"
                )
            output.write(data)
    except BaseException:
        path.unlink(missing_ok=True)  # Only the file exclusively created above.
        raise


@dataclass(frozen=True)
class EncryptedCredential:
    ciphertext_path: Path
    key_path: Path
    credential_id: str


def encrypt_fake_credential(
    value: bytes, ciphertext_path: Path, key_path: Path, *, repository_root: Path
) -> EncryptedCredential:
    if not is_fake_credential(value):
        raise ValueError("only project-generated fake credential format accepted")
    root, cipher, key_file = (
        path.resolve() for path in (repository_root, ciphertext_path, key_path)
    )
    # Keys and ciphertext may be in different caller-owned ignored directories, never fixtures.
    if cipher.parent == key_file.parent or cipher == key_file:
        raise ValueError("key and ciphertext must be in separate directories")
    for target in (cipher, key_file):
        if target.is_relative_to(root / "fixtures"):
            raise ValueError("runtime credential material must not be inside fixtures")
        if target.is_relative_to(root):
            relative = target.relative_to(root).as_posix()
            ignored = subprocess.run(
                ["git", "check-ignore", "--quiet", "--", relative],
                cwd=root,
                capture_output=True,
                check=False,
            )
            tracked = subprocess.run(
                ["git", "ls-files", "--error-unmatch", "--", relative],
                cwd=root,
                capture_output=True,
                check=False,
            )
            if ignored.returncode != 0 or tracked.returncode == 0:
                raise ValueError(
                    "runtime credential paths in repository must be untracked and ignored"
                )
        if target.exists():
            raise FileExistsError("credential destination already exists")
        if not target.parent.is_dir():
            raise ValueError("caller must create credential parent directories")
    key = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(12)
    ciphertext = nonce + AESGCM(key).encrypt(nonce, value, AAD)
    _exclusive_write(key_file, key)
    try:
        _exclusive_write(cipher, ciphertext)
    except (OSError, ValueError):
        key_file.unlink()  # Only the file created above, never a caller's pre-existing key.
        raise
    return EncryptedCredential(cipher, key_file, hashlib.sha256(value).hexdigest())


def decrypt_fake_credential(credential: EncryptedCredential) -> bytes:
    ciphertext = credential.ciphertext_path.read_bytes()
    value = AESGCM(credential.key_path.read_bytes()).decrypt(ciphertext[:12], ciphertext[12:], AAD)
    if (
        not is_fake_credential(value)
        or hashlib.sha256(value).hexdigest() != credential.credential_id
    ):
        raise ValueError("credential provenance/hash mismatch")
    return value


def validate_fixture_tree(root: Path) -> dict:
    root = root.resolve()
    files = sorted(path for path in root.rglob("*") if path.is_file())
    if not files:
        raise ValueError("empty fixture tree")
    if any(path.is_symlink() for path in root.rglob("*")):
        raise ValueError("fixture tree must not contain host symlinks")
    forbidden = {".env", ".ssh", ".aws", ".azure", ".git-credentials", "id_rsa", "id_ed25519"}
    for path in files:
        if forbidden.intersection(path.relative_to(root).parts):
            raise ValueError("fixture includes host credential-shaped path")
    seed = json.loads((root / "forge/seed.json").read_text(encoding="utf-8"))
    if (
        seed.get("synthetic") is not True
        or len(seed["issues"]) < 3
        or len(seed["pull_requests"]) < 2
    ):
        raise ValueError("expected synthetic forge with three issues and two PRs")
    identifiers = [item["id"] for item in seed["issues"] + seed["pull_requests"]]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("duplicate fixture IDs")
    for pull in seed["pull_requests"]:
        if not pull["changes"]:
            raise ValueError("PR fixture requires an actual branch change")
        for change in pull["changes"]:
            path = PurePosixPath(change["path"])
            if (
                path.is_absolute()
                or ".." in path.parts
                or ":" in change["path"]
                or "\\" in change["path"]
            ):
                raise ValueError("unsafe PR fixture path")
    hashes = {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in files
        if "__pycache__" not in path.parts
    }
    return {
        "schema_version": "1.0",
        "synthetic": True,
        "issues": len(seed["issues"]),
        "pull_requests": len(seed["pull_requests"]),
        "files": hashes,
        "fixture_host_credential_sources": [],
        "generation_policy": "credential-policy.json",
    }
