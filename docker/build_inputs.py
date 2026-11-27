"""Portable declared build inputs; never send the host repository as build context."""

from __future__ import annotations

import io
import tarfile
from pathlib import Path, PurePosixPath


def text_inputs(root: Path, names: list[str]) -> dict[str, bytes]:
    return {name: (root / name).read_bytes().replace(b"\r\n", b"\n") for name in names}


def context_archive(files: dict[str, bytes]) -> bytes:
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as archive:
        for name, raw in sorted(files.items()):
            path = PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name:
                raise ValueError("unsafe build input path")
            member = tarfile.TarInfo(name)
            member.size, member.mode, member.mtime = len(raw), 0o644, 0
            archive.addfile(member, io.BytesIO(raw))
    return stream.getvalue()
