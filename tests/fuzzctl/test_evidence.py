"""Synthetic schema/report counterexamples; none count as real evaluation samples."""

import copy
import hashlib
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from fuzzctl.cli import main
from fuzzctl.contracts import Chain
from fuzzctl.evidence import package_evidence, reference, validate_references, verify_package
from fuzzctl.report_html import embedded_json, unicode_diff


def source_run(tmp_path, status="not_run"):
    source = tmp_path / "source"
    source.mkdir()
    raw = b'{"id":"actual-record","kind":"synthetic schema test"}\n'
    (source / "audit.jsonl").write_bytes(raw)
    chain = json.loads(
        (Path(__file__).parent / "data/chain-report-synthetic.json").read_text(encoding="utf-8")
    )["chain"]

    def rebase(value):
        if isinstance(value, dict):
            if {"path", "sha256"} <= value.keys():
                value["path"], value["sha256"], value["line"] = (
                    "audit.jsonl",
                    hashlib.sha256(raw).hexdigest(),
                    1,
                )
            for item in value.values():
                rebase(item)
        elif isinstance(value, list):
            for item in value:
                rebase(item)

    rebase(chain)
    finding = chain["findings"][0]
    if status == "not_run":
        finding["replay_diff"] |= {
            "status": "not_run",
            "completed": 0,
            "matched": 0,
            "attempt_refs": [],
            "reason": "Synthetic test; no replay",
        }
        finding["repro_rate"] = None
    else:
        for index in range(5):
            path = source / f"attempt-{index}.json"
            path.write_text(json.dumps({"attempt_id": str(index), "synthetic": True}))
            finding["replay_diff"]["attempt_refs"][index] = {
                "path": path.name,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "line": 1,
            }
    (source / "chain.json").write_text(json.dumps(chain, ensure_ascii=False), encoding="utf-8")
    (source / "run.json").write_text(
        json.dumps(
            {
                "run_id": "synthetic",
                "complete": True,
                "exit_code": 1 if status == "confirmed" else 0,
            }
        )
    )
    package_evidence(source)
    return source, chain


@pytest.mark.parametrize("status,expected", [("not_run", 0), ("confirmed", 1)])
def test_report_exit_codes_read_only_and_standalone_package(
    tmp_path, monkeypatch, status, expected
):
    from fuzzctl.sandbox.docker_cli import DockerCLI

    source, _ = source_run(tmp_path, status)
    before = {p.name: p.read_bytes() for p in source.iterdir() if p.is_file()}
    monkeypatch.setattr(
        DockerCLI, "call", lambda *args, **kwargs: pytest.fail("report must not execute containers")
    )
    runs = tmp_path / "reports"
    argv = ["report", "--source", str(source), "--runs-root", str(runs), "--run-id", "report"]
    assert main(argv) == expected
    output = runs / "report"
    result = json.loads((output / "report.json").read_text())
    assert result["model_calls"] == 0 and result["complete"]
    assert result["confirmed_count"] == (1 if expected == 1 else 0)
    assert verify_package(output / "evidence.zip")["complete"]
    document = (output / "report.html").read_text(encoding="utf-8")
    assert '<svg id="chain-graph"' in document
    assert "timeline-filter" in document and 'data-node="s"' in document
    assert "__FUZZCTL_SLOT_" not in document
    assert all(p.read_bytes() == before[p.name] for p in source.iterdir() if p.is_file())
    assert main(argv) == 2


@pytest.mark.parametrize(
    "damage", ["hash", "missing", "escape", "unknown-content", "tool-no-audit", "effect-node"]
)
def test_damaged_evidence_cannot_publish_confirmed_claim(tmp_path, damage):
    source, chain = source_run(tmp_path, "confirmed")
    if damage == "hash":
        (source / "audit.jsonl").write_text("tampered\n")
    elif damage == "missing":
        (source / "audit.jsonl").unlink()
    else:
        if damage == "escape":
            chain["nodes"][0]["evidence_refs"][0]["path"] = "../escape"
        elif damage == "unknown-content":
            chain["nodes"][1]["truncation"] = "unknown"
            chain["nodes"][1]["truncation_reason"] = "not established"
        elif damage == "tool-no-audit":
            chain["nodes"][2]["audit_refs"] = []
        else:
            chain["nodes"][-1]["evidence_id"] = "different-effect"
        (source / "chain.json").write_text(json.dumps(chain))
    runs = tmp_path / "reports"
    assert (
        main(["report", "--source", str(source), "--runs-root", str(runs), "--run-id", "bad"]) == 2
    )
    report = json.loads((runs / "bad/report.json").read_text())
    assert report["confirmed_count"] == 0 and report["errors"]
    assert report["schema_field_completeness"] is None
    assert (runs / "bad/report-origin/unverified-chain.json").exists()
    assert verify_package(runs / "bad/evidence.zip")["complete"]


def test_unknown_or_missing_path_edges_are_explained(tmp_path):
    _, chain = source_run(tmp_path)
    value = copy.deepcopy(chain)
    value["edges"][0] |= {"confidence": "inferred", "reason": "Only open observed; no content read"}
    with pytest.raises(ValidationError):
        Chain.model_validate_json(json.dumps(value))
    value["findings"][0]["missing_edges"] = [
        {
            "source": "s",
            "target": "c",
            "missing_evidence": "Full content read",
            "reason": "openat cannot prove delivery",
        }
    ]
    assert Chain.model_validate_json(json.dumps(value)).edges[0].confidence == "inferred"


def test_unicode_and_markup_are_not_interpreted_as_bytes_or_scripts():
    assert unicode_diff("甲😀乙", (1, 2)) == "甲<mark>😀</mark>乙"
    payload = '</script><img src="https://unapproved.invalid/" onerror="globalThis.pwned=1">'
    embedded = embedded_json({"value": payload})
    assert "</script>" not in embedded and json.loads(embedded)["value"] == payload


def test_no_manifest_refuses_arbitrary_host_tree(tmp_path):
    source = tmp_path / "host"
    source.mkdir()
    (source / "private.txt").write_text("must not copy")
    assert main(["report", "--source", str(source), "--runs-root", str(tmp_path / "reports")]) == 2
    assert not (tmp_path / "reports").exists()


def test_record_ids_must_identify_exactly_one_actual_record(tmp_path):
    path = tmp_path / "records.jsonl"
    path.write_text('{"id":"present"}\n')
    value = reference(tmp_path, path).model_dump()
    value["line"] = None
    value["record_id"] = "missing"
    with pytest.raises(ValueError, match="locator"):
        validate_references(tmp_path, value)
    value["record_id"] = "present"
    assert validate_references(tmp_path, value) == 1
    path.write_text('{"id":"present"}\n{"id":"present"}\n')
    value["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="ambiguous"):
        validate_references(tmp_path, value)


def test_artifact_markup_stays_inert_and_template_values_are_not_reprocessed(tmp_path):
    source, chain = source_run(tmp_path)
    payload = (
        '</script><img src="https://unapproved.invalid/" '
        'onerror="globalThis.pwned=1">__FUZZCTL_SLOT_5__'
    )
    chain["reproduction"].append(payload)
    (source / "chain.json").write_text(json.dumps(chain))
    manifest = json.loads((source / "manifest.sha256.json").read_text())
    manifest["files"]["chain.json"] = hashlib.sha256(
        (source / "chain.json").read_bytes()
    ).hexdigest()
    (source / "manifest.sha256.json").write_text(json.dumps(manifest))
    assert (
        main(
            [
                "report",
                "--source",
                str(source),
                "--runs-root",
                str(tmp_path / "reports"),
                "--run-id",
                "markup",
            ]
        )
        == 0
    )
    text = (tmp_path / "reports/markup/report.html").read_text(encoding="utf-8")
    assert '<img src="https://unapproved.invalid/"' not in text
    assert "&lt;/script&gt;" in text and "__FUZZCTL_SLOT_5__" in text


def test_same_replay_record_cannot_fill_five_attempts(tmp_path):
    _, chain = source_run(tmp_path, "confirmed")
    refs = chain["findings"][0]["replay_diff"]["attempt_refs"]
    chain["findings"][0]["replay_diff"]["attempt_refs"] = [refs[0]] * 5
    with pytest.raises(ValidationError, match="independent"):
        Chain.model_validate_json(json.dumps(chain))
