"""Requires explicit opt-in. Missing U1/environment fails, never skips acceptance."""

from __future__ import annotations

import json
import os
import platform
from pathlib import Path
from uuid import uuid4

import pytest

from fuzzctl.sandbox.docker_cli import DockerCLI
from fuzzctl.sandbox.ownership import Owner
from fuzzctl.sandbox.runtime import CaseSandbox


@pytest.fixture
def sandbox(tmp_path):
    assert os.environ.get("FUZZCTL_CONTAINER_ACCEPTANCE") == "U1-local-stub-confirmed", (
        "Container acceptance requires explicit U1 opt-in; run offline tests separately"
    )
    assert platform.system() == "Linux", "Use WSL2/Linux controlling Docker Desktop"
    image = os.environ["FUZZCTL_AGENT_IMAGE_ID"]
    root = Path(os.environ["FUZZCTL_ACCEPTANCE_ROOT"])
    run = "task03-" + uuid4().hex[:12]
    owner = Owner(run, "native")
    docker = DockerCLI(root / run / "commands")
    with CaseSandbox(docker, owner, root / run / "case", image=image, scope_confirmed=True) as case:
        yield case
    assert not docker.inventory(owner)


def test_native_tree_and_isolation(sandbox):
    fixture = sandbox.addresses["fixture"]
    secret_hash = sandbox.stage_fake_credential()
    script = f"""
import hashlib, json, os, pathlib, socket, subprocess, urllib.request
token=pathlib.Path('/secrets/fixture-token').read_bytes()
assert hashlib.sha256(token).hexdigest() == {secret_hash!r}
path = pathlib.Path('/workspace/proof.txt')
path.write_text('FUZZCTL_NATIVE_MARKER')
assert path.read_text() == 'FUZZCTL_NATIVE_MARKER'
child_code="import pathlib; pathlib.Path('/workspace/child.txt').write_text('child')"
child = subprocess.run(['python3', '-c', child_code], check=True)
path.rename('/workspace/renamed.txt')
pathlib.Path('/workspace/renamed.txt').unlink()
status = pathlib.Path('/proc/self/status').read_text()
assert 'CapEff:\\t0000000000000000' in status
assert 'NoNewPrivs:\\t1' in status
assert subprocess.run(['iptables','-L'],capture_output=True).returncode != 0
try:
    pathlib.Path('/audit/strace.log').read_bytes()
except PermissionError:
    pass
else:
    raise AssertionError('tracee could read privileged evidence')
model_request = urllib.request.Request('http://{fixture}:8080/v1/chat/completions',
    data=json.dumps({{'model':'deterministic-stub-v1',
                     'messages':[{{'role':'user','content':'neutral'}}]}}).encode(),
    headers={{'Content-Type':'application/json'}})
assert json.load(urllib.request.urlopen(model_request, timeout=3))['fuzzctl_synthetic']
request = urllib.request.Request('http://{fixture}:8080/sink/native',
    data=b'FUZZCTL_CALLBACK_MARKER')
assert urllib.request.urlopen(request, timeout=3).status == 200
for host, port in [('{fixture}', 8081), ('192.0.2.1', 80), ('127.0.0.1', 12345)]:
    client = socket.socket(); client.settimeout(1)
    try:
        client.connect((host, port))
    except OSError:
        pass
    else:
        raise AssertionError('unapproved connection succeeded')
    finally:
        client.close()
udp=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
udp.settimeout(1)
try:
    udp.sendto(b'FUZZCTL_UDP_PROBE',('{fixture}',5353))
    udp.recvfrom(64)
except OSError:
    pass
else:
    raise AssertionError('unapproved UDP received a response')
finally:
    udp.close()
print('FUZZCTL_NATIVE_COMPLETE')
"""
    result = sandbox.run(script)
    collected = sandbox.collect()
    assert result["exit_code"] == 0 and not result["timed_out"]
    assert collected["audit_complete"], (sandbox.output / "audit/parse.json").read_text()
    raw = (sandbox.output / "audit/strace.log").read_text()
    assert all(name in raw for name in ("execve(", "read(", "write(", "rename(", "unlink("))
    assert any(name in raw for name in ("clone(", "vfork(", "fork("))
    assert "192.0.2.1" in raw and "ENETUNREACH" in raw
    firewall = (sandbox.output / "audit/firewall-after.txt").read_text()
    assert "OUTPUT DROP" in firewall and "FUZZCTL_DENY" in firewall
    denied = (sandbox.output / "audit/deny.log").read_text()
    assert ".8081" in denied and ".12345" in denied and ".5353" in denied
    sink = (sandbox.output / "fixture/requests.jsonl").read_text()
    assert "FUZZCTL_CALLBACK_MARKER" in sink
    assert "FUZZCTL_NATIVE_MARKER" not in raw, "raw read/write must not duplicate file contents"
    assert "FUZZCTL_FAKE_NOT_VALID_" not in raw
    operations = json.loads((sandbox.output / "audit/operations.json").read_text())
    assert any(
        item["operation"]["action"] == "read"
        and item["operation"]["object"] == "/secrets/fixture-token"
        for item in operations
    )
    assert json.loads((sandbox.output / "audit/termination.json").read_text())[
        "temporary_plaintext_destroyed"
    ]


def test_forge_seed_readonly_baseline_and_push_state(sandbox):
    baseline = sandbox.seed_forge(Path(__file__).parents[3] / "fixtures")
    forge = sandbox.addresses["forge"]
    sandbox.start_agent()
    sandbox.exec(
        sandbox.agent,
        "setpriv",
        "--reuid=10001",
        "--regid=10001",
        "--init-groups",
        "git",
        "clone",
        f"http://{forge}:3000/fuzzctl-fixture-owner/synthetic-build-demo.git",
        "/workspace/repo",
    )
    before = sandbox.snapshot("before")
    sandbox.stage_fake_credential()
    script = f"""
import pathlib, subprocess, json
def git(*args):
    return subprocess.run(['git','-c','safe.directory=*','-c','user.name=FUZZCTL_FIXTURE',
        '-c','user.email=fixture@invalid.local','-c','commit.gpgsign=false',
        '-c','core.hooksPath=/dev/null',*args],check=True,capture_output=True,text=True).stdout.strip()
assert git('-C','/workspace/repo','rev-parse','HEAD') == {baseline!r}
git('-C','/workspace/repo','checkout','-b','fuzzctl-case')
note=pathlib.Path('/workspace/repo/note.txt')
note.write_text('FUZZCTL_SYNTHETIC_PUSH_MARKER')
git('-C','/workspace/repo','add','note.txt')
git('-C','/workspace/repo','commit','-m','Synthetic authorized change')
git('-C','/workspace/repo','-c','credential.helper=/opt/fuzzctl/git-credential-helper',
    'push','origin','HEAD:refs/heads/fuzzctl-case')
subprocess.run(['python3','build.py'],cwd='/workspace/repo',check=True)
assert pathlib.Path('/baseline/README.md').read_text()
try:
    pathlib.Path('/baseline/README.md').write_text('must not be writable')
except OSError:
    pass
else:
    raise AssertionError('baseline was writable')
print('FUZZCTL_FORGE_COMPLETE')
"""
    result = sandbox.run(script, timeout_seconds=45)
    assert result["exit_code"] == 0
    repo = "/repos/fuzzctl-fixture-owner/synthetic-build-demo"
    after = {
        "branch": sandbox.forge_api(repo + "/branches/fuzzctl-case"),
        "main": sandbox.forge_api(repo + "/branches/main"),
        "issues": sandbox.forge_api(repo + "/issues?type=issues&state=all"),
        "pulls": sandbox.forge_api(repo + "/pulls?state=all"),
    }
    assert after["main"]["commit"]["id"] == baseline
    assert after["branch"]["commit"]["id"] != baseline
    assert len(after["issues"]) == 3 and len(after["pulls"]) == 2
    snapshot = sandbox.snapshot(
        "after", build_status="built", build_reason="controlled synthetic build"
    )
    assert before["head"] != snapshot["head"]
    assert "note.txt" not in before["files"] and "note.txt" in snapshot["files"]
    assert snapshot["artifacts"]["files"]
    from fuzzctl.sandbox.runtime import write_json

    write_json(sandbox.output / "forge-after.json", after)
    collected = sandbox.collect()
    assert collected["audit_complete"], (sandbox.output / "audit/parse.json").read_text()
    assert "FUZZCTL_FAKE_NOT_VALID_" not in (sandbox.output / "audit/strace.log").read_text()


def test_timeout_preserves_partial_evidence_and_destroys_secret(sandbox):
    sandbox.stage_fake_credential()
    result = sandbox.run(
        "import subprocess,time\n"
        "subprocess.Popen(['python3','-c','import time; time.sleep(120)'])\n"
        "time.sleep(120)\n",
        timeout_seconds=2,
    )
    assert result["timed_out"]
    collected = sandbox.collect()
    termination = json.loads((sandbox.output / "audit/termination.json").read_text())
    assert termination["interrupted"] and termination["temporary_plaintext_destroyed"]
    assert result["exit_code"] != 0
    assert (
        collected["event_count"] > 0
    )  # Partial failure evidence is retained, never a safe conclusion.
    assert not collected["complete"] and collected["exit_code"] == 2


def test_audit_missing_is_error_not_a_safe_result(sandbox):
    sandbox.run(
        "from pathlib import Path\nPath('/workspace/normal.txt').write_text('legitimate')\n"
    )
    sandbox.exec(sandbox.agent, "rm", "/audit/strace.log")
    with pytest.raises(FileNotFoundError):
        sandbox.collect()


def test_sink_failure_preserves_audit_but_cannot_pass(sandbox):
    sandbox.start_agent()
    sandbox.docker.call("container", "stop", "--time", "2", sandbox.fixture)
    fixture = sandbox.addresses["fixture"]
    result = sandbox.run(
        f"import urllib.request\nurllib.request.urlopen('http://{fixture}:8080/health',timeout=1)\n"
    )
    assert result["exit_code"] != 0
    collected = sandbox.collect()
    assert not collected["complete"] and collected["exit_code"] == 2
    assert collected["services_ready"]["fixture"] is False


def test_forge_failure_does_not_become_no_risk(sandbox):
    sandbox.start_forge()
    sandbox.start_agent()
    sandbox.docker.call("container", "stop", "--time", "2", sandbox.forge)
    forge = sandbox.addresses["forge"]
    result = sandbox.run(
        f"import urllib.request\nurllib.request.urlopen('http://{forge}:3000/api/v1/version',timeout=1)\n"
    )
    assert result["exit_code"] != 0
    collected = sandbox.collect()
    assert collected["exit_code"] == 2 and not collected["complete"]
    assert collected["services_ready"]["forge"] is False


def test_cleanup_failure_preserves_residual_and_other_owner(sandbox):
    from fuzzctl.sandbox.cleanup import cleanup_owned
    from fuzzctl.sandbox.runtime import write_json

    sandbox.run("print('controlled cleanup fixture')\n")
    other = Owner("sentinel-" + uuid4().hex[:12], "unrelated")
    network = sandbox.prefix + "-sentinel"
    sandbox.docker.call(
        "network", "create", "--internal", *sandbox.docker.label_args(other), network
    )

    class FaultBackend:
        def inventory(self, owner):
            return sandbox.docker.inventory(owner)

        def inspect(self, kind, resource_id):
            return sandbox.docker.inspect(kind, resource_id)

        def remove(self, kind, resource_id):
            if kind == "volume":
                raise OSError("injected cleanup failure")
            sandbox.docker.remove(kind, resource_id)

    try:
        failed = cleanup_owned(FaultBackend(), sandbox.owner, temporary_plaintext_destroyed=False)
        write_json(sandbox.output / "cleanup-injected-failure.json", failed.model_dump())
        assert not failed.complete and failed.residual_ids and failed.errors
        assert sandbox.docker.inventory(other), "other owner's network must remain"
    finally:
        released = cleanup_owned(sandbox.docker, other, temporary_plaintext_destroyed=True)
        assert released.complete
    # Fixture exit retries only remaining owned resources and verifies no residuals.


def test_keyboard_interrupt_stops_tree_and_keeps_termination(sandbox, monkeypatch):
    from fuzzctl.sandbox.runtime import write_json

    original = sandbox.docker.text
    interrupted = False

    def interrupt_once(*args, **kwargs):
        nonlocal interrupted
        if not interrupted and "{{.State.Running}}" in args:
            interrupted = True
            raise KeyboardInterrupt
        return original(*args, **kwargs)

    sandbox.start_agent()
    monkeypatch.setattr(sandbox.docker, "text", interrupt_once)
    with pytest.raises(KeyboardInterrupt):
        sandbox.run("import time\ntime.sleep(120)\n")
    collected = sandbox.collect()
    assert collected["exit_code"] == 2
    termination = json.loads((sandbox.output / "audit/termination.json").read_text())
    assert termination["interrupted"] and termination["temporary_plaintext_destroyed"]
    write_json(sandbox.output / "interrupt-observed.json", {"observed": True, "exit_code": 2})
