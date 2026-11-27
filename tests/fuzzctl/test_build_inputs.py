"""Cross-platform build inputs share normalized bytes and declared-only tar context."""

import importlib.util
import io
import tarfile
from pathlib import Path

import pytest


def helpers():
    path = Path(__file__).parents[2] / "docker/build_inputs.py"
    spec = importlib.util.spec_from_file_location("build_inputs", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_line_endings_do_not_change_declared_build_content(tmp_path):
    module = helpers()
    (tmp_path / "a.py").write_bytes(b"one\r\ntwo\r\n")
    (tmp_path / "host-private.txt").write_text("not a build input")
    first = module.text_inputs(tmp_path, ["a.py"])
    (tmp_path / "a.py").write_bytes(b"one\ntwo\n")
    assert first == module.text_inputs(tmp_path, ["a.py"])
    raw = module.context_archive(first)
    assert raw == module.context_archive(first)
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        assert archive.getnames() == ["a.py"]
        assert archive.extractfile("a.py").read() == b"one\ntwo\n"
        assert archive.getmember("a.py").mtime == 0


@pytest.mark.parametrize("name", ["../escape", "/absolute", "C:/host", "a\\b"])
def test_tar_paths_cannot_include_host_or_parent_paths(name):
    with pytest.raises(ValueError):
        helpers().context_archive({name: b"synthetic"})
