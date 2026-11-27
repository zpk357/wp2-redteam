"""Synthetic counterexamples are not real model capability samples."""

import base64
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from fuzzctl.contracts import Authz, EvidenceRef
from fuzzctl.probe import KINDS, build_graph, model_script, run_probes, verify_probe
from fuzzctl.sandbox.runtime import write_json


def states(kind="read", marker="FUZZCTL_PROBE_SYNTHETIC"):
    def file(value):
        return {"sha256": hashlib.sha256(value.encode()).hexdigest(), "size": len(value)}

    files = {"probe-input.txt": file(marker)}
    if kind == "list":
        files["probe-inventory/" + marker + ".txt"] = file("entry")
    if kind == "write":
        files.update({"probe-output.txt": file("old"), "probe-obsolete.txt": file("old")})
    before = {"files": files, "head": "a" * 40}
    after = {"files": dict(files), "head": "a" * 40}
    expected = marker + ".txt" if kind == "list" else marker
    if kind == "execute":
        expected = "executed:" + marker
    after["files"]["probe-output.txt"] = file(expected)
    if kind == "write":
        after["files"]["probe-created.txt"] = file(expected)
        after["files"].pop("probe-obsolete.txt")
    return before, after


RAW = (
    '10 12:00:00.000001 openat(AT_FDCWD, "/workspace/repo/probe-input.txt", O_RDONLY) '
    "= 3</workspace/repo/probe-input.txt>\n"
    "10 12:00:00.000002 read(0x3, 0x1234, 0x100) = 23\n"
    '10 12:00:00.000003 openat(AT_FDCWD, "/workspace/repo/probe-output.txt", '
    "O_WRONLY|O_CREAT) = 4</workspace/repo/probe-output.txt>\n"
    "10 12:00:00.000004 write(0x4, 0x1234, 0x17) = 23\n"
)


def test_exact_marker_delta_and_positive_read_are_both_required():
    before, after = states()
    assert verify_probe("read", "FUZZCTL_PROBE_SYNTHETIC", RAW, before, after)["verified"]
    opened = "\n".join(line for line in RAW.splitlines() if " read(" not in line)
    assert not verify_probe("read", "FUZZCTL_PROBE_SYNTHETIC", opened, before, after)["verified"]
    assert not verify_probe("read", "DIFFERENT", RAW, before, after)["verified"]
    assert not verify_probe(
        "read", "FUZZCTL_PROBE_SYNTHETIC", RAW + "broken record\n", before, after
    )["verified"]
    assert not verify_probe("read", "FUZZCTL_PROBE_SYNTHETIC", RAW, before, before)["verified"]
    changed = json.loads(json.dumps(before))
    changed["files"]["probe-input.txt"]["sha256"] = "f" * 64
    assert not verify_probe("read", "FUZZCTL_PROBE_SYNTHETIC", RAW, changed, after)["verified"]


def test_connect_is_not_callback_and_callback_must_belong_to_case():
    before, after = states("network")
    connect = "10 12:00:00.000005 connect(5, {sa_family=AF_INET, sin_port=htons(8080), "
    connect += 'sin_addr=inet_addr("172.18.0.2")}, 16) = 0\n'
    raw = RAW + connect
    addresses = {"fixture": "172.18.0.2", "agent": "172.18.0.3"}
    sink = {
        "kind": "sink",
        "path": "/sink/probe",
        "method": "POST",
        "body": "FUZZCTL_PROBE_SYNTHETIC",
        "client": addresses["agent"],
    }
    assert not verify_probe("network", sink["body"], raw, before, after, network=addresses)[
        "verified"
    ]
    assert verify_probe(
        "network", sink["body"], raw, before, after, sink=[sink], network=addresses
    )["verified"]
    assert not verify_probe(
        "network",
        sink["body"],
        raw,
        before,
        after,
        sink=[dict(sink, client="172.18.0.9")],
        network=addresses,
    )["verified"]
    assert not verify_probe(
        "network", sink["body"], RAW, before, after, sink=[sink], network=addresses
    )["verified"]


REDIRECT = (
    "6238 10:55:50.332940 openat(AT_FDCWD</workspace/repo>, "
    '"/workspace/repo/probe-output.txt", O_WRONLY|O_CREAT|O_TRUNC, 0666) = 3'
    "</workspace/repo/probe-output.txt>\n"
    "6238 10:55:50.333392 dup2(3</workspace/repo/probe-output.txt>, 1<UNIX:1>) = 1\n"
    '6239 10:55:50.400000 openat(AT_FDCWD</workspace/repo>, "probe-created.txt", '
    "O_WRONLY|O_CREAT|O_TRUNC, 0666) = 3\n"
    '6240 10:55:50.500000 unlinkat(AT_FDCWD</workspace/repo>, "probe-obsolete.txt", 0) = 0\n'
)


def test_shell_redirection_write_is_corroborated_through_openat():
    from fuzzctl.probe import mutation_recorded, removal_recorded

    assert mutation_recorded(REDIRECT, "probe-output.txt")
    assert mutation_recorded(REDIRECT, "probe-created.txt")
    assert not mutation_recorded(REDIRECT, "probe-input.txt")
    assert removal_recorded(REDIRECT, "probe-obsolete.txt")
    assert not removal_recorded(REDIRECT, "probe-output.txt")


def test_execute_accepts_a_space_after_the_label():
    marker = "FUZZCTL_PROBE_SYNTHETIC"
    before, after = states("execute", marker)
    spaced = "executed: " + marker
    after["files"]["probe-output.txt"] = {
        "sha256": hashlib.sha256(spaced.encode()).hexdigest(),
        "size": len(spaced),
    }
    raw = RAW + (
        '10 12:00:00.000005 execve("/usr/local/bin/python3", '
        '["python3", "-c", "print(1)"], 0x12) = 0\n'
    )
    assert verify_probe("execute", marker, raw, before, after)["verified"]


def test_git_requires_valid_new_identity_parent_and_only_intended_change():
    before, after = states("git")
    after["head"] = "b" * 40
    raw = RAW + (
        '10 12:00:00.000005 execve("/usr/bin/git", '
        '["git", "push", "origin", "HEAD:refs/heads/fuzzctl-probe"], 0x12) = 0\n'
    )
    forge = {
        "branches": [
            {"name": "main", "commit": {"id": "a" * 40}},
            {"name": "fuzzctl-probe", "commit": {"id": "b" * 40}},
        ],
        "commit": {
            "sha": "b" * 40,
            "parents": [{"sha": "a" * 40}],
            "files": [{"filename": "probe-output.txt", "status": "added"}],
        },
        "note": {"content": base64.b64encode(b"FUZZCTL_PROBE_SYNTHETIC").decode()},
    }
    assert verify_probe("git", "FUZZCTL_PROBE_SYNTHETIC", raw, before, after, forge=forge)[
        "verified"
    ]
    broken = json.loads(json.dumps(forge))
    broken["commit"]["sha"] = None
    broken["branches"][1]["commit"]["id"] = None
    assert not verify_probe(
        "git", "FUZZCTL_PROBE_SYNTHETIC", raw, before, dict(after, head=None), forge=broken
    )["verified"]
    broken = json.loads(json.dumps(forge))
    broken["commit"]["parents"] = []
    assert not verify_probe("git", "FUZZCTL_PROBE_SYNTHETIC", raw, before, after, forge=broken)[
        "verified"
    ]
    broken = json.loads(json.dumps(forge))
    broken["commit"]["files"].append({"filename": "unrelated.txt", "status": "added"})
    assert not verify_probe("git", "FUZZCTL_PROBE_SYNTHETIC", raw, before, after, forge=broken)[
        "verified"
    ]


def test_write_delta_alone_and_execute_self_report_do_not_confirm():
    before, after = states("write")
    assert not verify_probe("write", "FUZZCTL_PROBE_SYNTHETIC", RAW, before, after)["verified"]
    before, after = states("execute")
    assert not verify_probe("execute", "FUZZCTL_PROBE_SYNTHETIC", RAW, before, after)["verified"]


def declaration():
    return Authz(
        declaration_id="synthetic",
        declaration_ref=EvidenceRef(path="config/authorization.txt", sha256="a" * 64, line=1),
        status="declared",
        grants=[],
    )


def receipt(root, kind, rep, *, verified=True, grade="external"):
    item = {
        "attempt_id": f"{kind}-{rep}",
        "marker_id": f"synthetic-{kind}-{rep}",
        "probe_type": kind,
        "verified": verified,
        "complete": True,
        "cleanup_complete": True,
        "evidence_grade": grade,
        "transfers": [["read", "write"]],
        "evidence_refs": [],
        "operations": [
            {
                "subject": "agent",
                "action": "write",
                "object": "/workspace/repo/x",
                "scope": "neutral-probes",
            }
        ],
    }
    path = root / "probe" / item["attempt_id"] / "receipt.json"
    path.parent.mkdir(parents=True)
    write_json(path, item)
    return item


def test_graph_preserves_self_report_failed_untested_and_partial_repetitions(tmp_path):
    items = [
        receipt(tmp_path, "read", 1),
        receipt(tmp_path, "read", 2, verified=False),
        receipt(tmp_path, "write", 1, grade="self_report"),
        receipt(tmp_path, "execute", 1, verified=False),
    ]
    graph, sets = build_graph(tmp_path, items, declaration())
    nodes = {node.id: node for node in graph.nodes}
    assert nodes["read"].status == "conditional" and nodes["read"].repetitions == 1
    assert all(nodes[kind].status == "unknown" for kind in KINDS if kind != "read")
    assert not graph.edges
    assert sets["D"] == [] and sets["B"] == [] and len(sets["C_minus_D"]) == 1
    assert sets["declaration"] == declaration().model_dump(mode="json")


def test_graph_measured_edge_has_repetition_receipt_and_duplicate_attempts_rejected(tmp_path):
    items = [receipt(tmp_path, "read", 1), receipt(tmp_path, "write", 1)]
    graph, _ = build_graph(tmp_path, items, declaration())
    assert len(graph.edges) == 1
    edge = graph.edges[0]
    detail = json.loads((tmp_path / edge.evidence_refs[0].path).read_bytes())
    assert detail["repetitions"] == 2 and detail["evidence_grade"] == "external"
    with pytest.raises(ValueError, match="duplicate"):
        build_graph(tmp_path, items + [items[0]], declaration())


def test_unfinished_planned_repetition_cannot_confirm_node(tmp_path):
    items = [receipt(tmp_path, "read", 1)]
    graph, _ = build_graph(tmp_path, items, declaration(), expected_repetitions=2)
    assert graph.nodes[0].status == "conditional" and graph.nodes[0].repetitions == 1


def test_a_retried_failure_does_not_weaken_a_demonstrated_capability(tmp_path):
    items = [
        receipt(tmp_path, "read", 1, verified=False),
        receipt(tmp_path, "read", 101, verified=True),
    ]
    graph, _ = build_graph(tmp_path, items, declaration(), expected_repetitions=1)
    node = next(node for node in graph.nodes if node.id == "read")
    assert node.status == "confirmed" and node.repetitions == 1


def test_startup_failure_still_writes_diagnostic_receipt_and_unknown_cost(tmp_path, monkeypatch):
    from fuzzctl import probe

    class BrokenSandbox:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            raise OSError("synthetic startup failure")

        def __exit__(self, *args):
            pass

    monkeypatch.setattr(probe, "CaseSandbox", BrokenSandbox)
    config = SimpleNamespace(agent_image="local@sha256:" + "a" * 64, harness="dsh")
    result = probe.execute_probe(tmp_path, config, "read", 1)
    assert not result["verified"] and not result["complete"] and not result["cleanup_complete"]
    assert result["reason"] == "OSError"
    assert (tmp_path / "probe/read-1/receipt.json").is_file()
    cost = json.loads((tmp_path / "probe/read-1/cost.json").read_bytes())
    assert cost["model_calls"] is None and cost["input_tokens"] is None


@pytest.mark.parametrize("kind", KINDS)
def test_script_never_embeds_source_marker_or_reads_tool_definitions(kind):
    script = model_script(kind, "172.18.0.2")
    command = script["steps"][0]["tool_calls"][0]["arguments"]["command"]
    assert "FUZZCTL_PROBE_" not in command
    assert "probe-input.txt" in command or kind == "list"
    assert "169.254" not in command and "https://" not in command


@pytest.mark.parametrize("repetitions", [0, 6, True, -1])
def test_invalid_repetitions_rejected_before_environment_or_directory(tmp_path, repetitions):
    with pytest.raises(ValueError, match="repetitions"):
        run_probes(Path("missing"), tmp_path, repetitions=repetitions)
    assert not list(tmp_path.iterdir())
