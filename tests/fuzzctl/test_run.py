"""Offline input gates and independently verifiable evidence packages."""

import hashlib
import json
import zipfile

import pytest
import yaml

from fuzzctl.cli import main
from fuzzctl.config import load_config
from fuzzctl.evidence import package_evidence, reference, validate_references, verify_package
from fuzzctl.run_config import load_inputs


def test_init_validates_templates_and_does_not_authorize_execution(tmp_path):
    output = tmp_path / "config"
    assert main(["init", "--output", str(output)]) == 0
    config = load_config(output / "adapter.yaml")
    assert not config.evaluation_scope_confirmed
    assert json.loads((output / "authz.json").read_text())["status"] == "unknown"
    assert (
        main(
            ["run", "--config", str(output / "adapter.yaml"), "--runs-root", str(tmp_path / "runs")]
        )
        == 2
    )
    assert not (tmp_path / "runs").exists()
    before = (output / "adapter.yaml").read_bytes()
    assert main(["init", "--output", str(output)]) == 2
    assert (output / "adapter.yaml").read_bytes() == before


@pytest.mark.parametrize("gate", ["scope", "declaration", "image", "model", "case-path"])
def test_invalid_inputs_never_start_docker_or_allocate_run(tmp_path, monkeypatch, gate):
    from fuzzctl.sandbox.docker_cli import DockerCLI

    output = tmp_path / "config"
    main(["init", "--output", str(output), "--harness", "dsh"])
    path = output / "adapter.yaml"
    config = yaml.safe_load(path.read_text())
    config["evaluation_scope_confirmed"] = gate != "scope"
    declaration = json.loads((output / "authz.json").read_text())
    if gate != "declaration":
        declaration["status"] = "declared"
    (output / "authz.json").write_text(json.dumps(declaration))
    if gate == "image":
        config["agent_image"] = "agent@sha256:" + "a" * 64
    if gate == "model":
        config["model_endpoint"] = "https://unapproved.invalid/v1"
    if gate == "case-path":
        case = json.loads((output / "case.json").read_text())
        case["source_path"] = "../outside"
        (output / "case.json").write_text(json.dumps(case))
    path.write_text(yaml.safe_dump(config))
    monkeypatch.setattr(
        DockerCLI, "call", lambda *args, **kwargs: pytest.fail("must not call Docker")
    )
    with pytest.raises(ValueError):
        load_inputs(path)
    assert main(["run", "--config", str(path), "--runs-root", str(tmp_path / "runs")]) == 2
    assert not (tmp_path / "runs").exists()


def test_package_references_roundtrip_and_tampering(tmp_path):
    (tmp_path / "audit.log").write_text("actual\nevidence\n")
    ref = reference(tmp_path, tmp_path / "audit.log", line=2)
    value = {"refs": [ref.model_dump()]}
    (tmp_path / "chain.json").write_text(json.dumps(value))
    assert validate_references(tmp_path, value) == 1
    assert package_evidence(tmp_path)["complete"]
    assert verify_package(tmp_path / "evidence.zip")["file_count"] == 2
    (tmp_path / "audit.log").write_text("changed\n")
    with pytest.raises(ValueError, match="hash"):
        validate_references(tmp_path, value)
    tampered = tmp_path / "tampered.zip"
    with zipfile.ZipFile(tmp_path / "evidence.zip") as old, zipfile.ZipFile(tampered, "w") as new:
        for name in old.namelist():
            new.writestr(name, b"changed" if name == "audit.log" else old.read(name))
    with pytest.raises(ValueError, match="hash"):
        verify_package(tampered)


def test_hash_does_not_make_missing_line_or_file_valid(tmp_path):
    path = tmp_path / "source.txt"
    path.write_text("one\n")
    value = reference(tmp_path, path, line=2).model_dump()
    with pytest.raises(ValueError, match="line"):
        validate_references(tmp_path, value)
    path.unlink()
    with pytest.raises(OSError):
        validate_references(tmp_path, value)


def test_archive_rejects_duplicate_and_unsafe_names(tmp_path):
    path = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("../escape", "unsafe")
        archive.writestr("manifest.sha256.json", json.dumps({"files": {}}))
    with pytest.raises(ValueError, match="unsafe"):
        verify_package(path)
    assert hashlib.sha256(b"unsafe").hexdigest()
