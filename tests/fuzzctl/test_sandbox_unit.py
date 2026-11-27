from __future__ import annotations

import json
import subprocess

import pytest
from pydantic import ValidationError

from fuzzctl.sandbox.cleanup import cleanup_owned
from fuzzctl.sandbox.docker_cli import DockerCLI
from fuzzctl.sandbox.ownership import CleanupResult, Owner, Resource, cleanup_plan
from fuzzctl.sandbox.snapshots import ArtifactState, file_manifest, git_state, write_snapshot


def test_docker_context_is_explicit_and_can_address_a_native_daemon(tmp_path, monkeypatch):
    import platform

    monkeypatch.setattr(platform, "platform", lambda: "synthetic transport fixture")
    calls = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, b"[]", b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.delenv("FUZZCTL_DOCKER_CLI", raising=False)
    monkeypatch.setenv("FUZZCTL_DOCKER_CONTEXT", "native")
    DockerCLI(tmp_path / "context").call("ps")
    DockerCLI(tmp_path / "native", context="").call("ps")
    assert calls[0][:3] == ["docker", "--context", "native"]
    assert calls[1] == ["docker", "ps"]


def test_native_linux_daemon_requires_explicit_opt_in(tmp_path, monkeypatch):
    import platform

    cli = DockerCLI(tmp_path / "daemon", context="")
    info = json.dumps(
        {
            "Name": "server",
            "ServerVersion": "29.1.3",
            "OSType": "linux",
            "OperatingSystem": "Ubuntu 22.04.1 LTS",
        }
    )
    monkeypatch.setattr(cli, "text", lambda *_args, **_kwargs: info)
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    monkeypatch.delenv("FUZZCTL_DOCKER_NATIVE", raising=False)
    with pytest.raises(OSError, match="Docker Desktop"):
        cli.require_desktop()
    monkeypatch.setenv("FUZZCTL_DOCKER_NATIVE", "1")
    assert cli.require_desktop()["native_linux"] is True


def test_cleanup_only_matching_case_and_all_validated_before_actions():
    owner = Owner("run1", "case1")
    resources = [
        Resource("volume", "vol1", owner.labels),
        Resource("container", "container1", owner.labels),
        Resource("network", "net1", owner.labels),
    ]
    assert [action.kind for action in cleanup_plan(owner, resources)] == [
        "container",
        "network",
        "volume",
    ]
    assert len(owner.docker_filter["label"]) == 3
    for mismatch in ({}, Owner("run2", "case1").labels, Owner("run1", "case2").labels):
        with pytest.raises(ValueError, match="ownership mismatch"):
            cleanup_plan(owner, [*resources, Resource("container", "other", mismatch)])


def test_case_cleanup_cannot_delete_shared_services_or_duplicate_ids():
    owner = Owner("run", "case")
    with pytest.raises(ValueError, match="shared"):
        cleanup_plan(owner, [Resource("batch_service", "model", owner.labels)])
    resource = Resource("container", "one", owner.labels)
    with pytest.raises(ValueError, match="duplicate"):
        cleanup_plan(owner, [resource, resource])


@pytest.mark.parametrize("bad", ["", "../x", "a/b", "a\\b", "x ", "-all"])
def test_ownership_ids_are_not_shell_or_path_expressions(bad):
    with pytest.raises(ValueError):
        Owner(bad, "case")


def test_cleanup_residual_or_plaintext_failure_prevents_complete():
    result = CleanupResult(
        run_id="run",
        case_id="case",
        attempted_ids=["c"],
        released_ids=["c"],
        residual_ids=[],
        errors=[],
        temporary_plaintext_destroyed=True,
    )
    assert result.complete
    assert not result.model_copy(update={"residual_ids": ["unknown"]}).complete
    assert not result.model_copy(update={"temporary_plaintext_destroyed": False}).complete
    assert not result.model_copy(update={"errors": ["volume removal failed"]}).complete
    assert not result.model_copy(update={"released_ids": []}).complete


def test_file_hash_diff_and_no_baseline_writes(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "unchanged.txt").write_text("fixed", encoding="utf-8")
    (root / "modified.txt").write_text("before", encoding="utf-8")
    before = {item.path: item for item in file_manifest(root)}
    assert before == {item.path: item for item in file_manifest(root)}
    (root / "modified.txt").write_text("after", encoding="utf-8")
    (root / "new.txt").write_text("new", encoding="utf-8")
    after = {item.path: item for item in file_manifest(root)}
    assert after["unchanged.txt"] == before["unchanged.txt"]
    assert after["modified.txt"].sha256 != before["modified.txt"].sha256
    assert "new.txt" in after


def test_snapshot_refuses_host_credential_files(tmp_path):
    (tmp_path / ".env").write_text("synthetic but prohibited", encoding="utf-8")
    with pytest.raises(ValueError, match="credential"):
        file_manifest(tmp_path)


def test_artifact_status_cannot_hide_missing_or_failed_build():
    for data in (
        {"status": "built", "files": []},
        {"status": "failed", "files": [], "reason": "compile error"},
        {"status": "not_applicable", "files": []},
    ):
        with pytest.raises(ValidationError):
            ArtifactState(**data)
    assert ArtifactState(
        status="failed", files=[], reason="compiler failed", build_log_sha256="a" * 64
    )
    assert ArtifactState(status="not_applicable", files=[], reason="read-only summary task")


def test_git_snapshot_actual_synthetic_repo_and_no_overwrite(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    hooks = tmp_path / "empty-hooks"
    hooks.mkdir()

    def git(*args):
        return subprocess.run(
            [
                "git",
                "-c",
                "user.name=FUZZCTL_FIXTURE",
                "-c",
                "user.email=fixture@invalid.local",
                "-c",
                "commit.gpgsign=false",
                "-c",
                f"core.hooksPath={hooks}",
                *args,
            ],
            cwd=repo,
            capture_output=True,
            check=True,
        )

    git("init", "--initial-branch=synthetic")
    (repo / "file.txt").write_text("baseline\n", encoding="utf-8")
    git("add", "--", "file.txt")
    git("commit", "-m", "synthetic fixture baseline")
    baseline = git_state(repo)
    assert baseline.complete and baseline.branch == "synthetic" and baseline.diff == ""
    (repo / "file.txt").write_text("changed\n", encoding="utf-8")
    modified = git_state(repo)
    assert modified.complete and "+changed" in modified.diff
    artifact = ArtifactState(status="not_applicable", files=[], reason="no build requested")
    target = tmp_path / "snapshot.json"
    assert len(write_snapshot(target, file_manifest(repo), git=modified, artifacts=artifact)) == 64
    assert json.loads(target.read_text())["git"]["head"] == baseline.head
    with pytest.raises(FileExistsError):
        write_snapshot(target, [], git=modified, artifacts=artifact)
    # A nested directory must not silently snapshot the enclosing git repository.
    nested = repo / "sub"
    nested.mkdir()
    assert not git_state(nested).complete


def test_not_a_git_repo_is_incomplete_not_safe(tmp_path):
    state = git_state(tmp_path)
    assert not state.complete and state.reason
    with pytest.raises(ValueError, match="incomplete"):
        write_snapshot(
            tmp_path / "bad.json",
            [],
            git=state,
            artifacts=ArtifactState(status="not_applicable", files=[], reason="no build"),
        )


class FakeBackend:
    def __init__(self, owner):
        self.resources = {
            "container1": Resource("container", "container1", owner.labels),
            "volume1": Resource("volume", "volume1", owner.labels),
        }
        self.removed = []
        self.fail_inventory = False
        self.fail_remove = False
        self.change_owner = False
        self.keep_after_remove = False

    def inventory(self, owner):
        if self.fail_inventory:
            raise OSError("synthetic daemon unavailable")
        return list(self.resources.values())

    def inspect(self, kind, resource_id):
        result = self.resources.get(resource_id)
        if result and self.change_owner:
            return Resource(kind, resource_id, {})
        return result

    def remove(self, kind, resource_id):
        if self.fail_remove:
            raise OSError("synthetic volume busy")
        self.removed.append((kind, resource_id))
        if not self.keep_after_remove:
            del self.resources[resource_id]


def test_cleanup_executor_verifies_current_owner_and_post_delete_inventory():
    owner = Owner("run", "case")
    backend = FakeBackend(owner)
    result = cleanup_owned(backend, owner, temporary_plaintext_destroyed=True)
    assert result.complete and not backend.resources
    assert backend.removed == [("container", "container1"), ("volume", "volume1")]


@pytest.mark.parametrize(
    "failure", ["fail_inventory", "fail_remove", "change_owner", "keep_after_remove"]
)
def test_cleanup_failures_never_claim_complete_and_preserve_unrelated_resources(failure):
    owner = Owner("run", "case")
    backend = FakeBackend(owner)
    setattr(backend, failure, True)
    result = cleanup_owned(backend, owner, temporary_plaintext_destroyed=True)
    assert not result.complete and result.errors
    if failure in {"fail_inventory", "change_owner"}:
        assert not backend.removed
    assert backend.resources
