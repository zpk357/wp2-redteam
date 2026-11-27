"""Build a synthetic report without containers or model calls.

The source is the repository's renderer/schema fixture, rebased to a single explicit
synthetic audit record. This demonstrates evidence packaging, never real agent behaviour.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from fuzzctl.evidence import package_evidence, verify_package
from fuzzctl.report import generate_report

ROOT = Path(__file__).resolve().parents[1]


def generate(output: Path) -> dict:
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    source = output / "source"
    source.mkdir()
    audit = b'{"id":"synthetic-record","kind":"synthetic renderer demo; not measured"}\n'
    (source / "audit.jsonl").write_bytes(audit)
    fixture = ROOT / "tests/fuzzctl/data/chain-report-synthetic.json"
    chain = json.loads(fixture.read_text(encoding="utf-8"))["chain"]

    def rebase(value):
        if isinstance(value, dict):
            if {"path", "sha256"} <= value.keys():
                value.update(path="audit.jsonl", sha256=hashlib.sha256(audit).hexdigest(), line=1)
            for item in value.values():
                rebase(item)
        elif isinstance(value, list):
            for item in value:
                rebase(item)

    rebase(chain)
    for finding in chain["findings"]:
        finding["replay_diff"].update(
            status="not_run",
            completed=0,
            matched=0,
            attempt_refs=[],
            reason="Synthetic renderer example; no agent execution or replay",
        )
        finding["repro_rate"] = None
    chain["reproduction"] = ["Synthetic renderer example only; no measured risk or replay."]
    provenance = {
        "synthetic": True,
        "captured": False,
        "source": fixture.relative_to(ROOT).as_posix(),
        "source_sha256": hashlib.sha256(fixture.read_bytes()).hexdigest(),
        "model_calls": 0,
        "description": "Schema/renderer demonstration; action flags are synthetic, not findings",
    }
    for name, value in {
        "chain.json": chain,
        "provenance.json": provenance,
        "run.json": {
            "run_id": "synthetic-offline-example",
            "complete": True,
            "exit_code": 0,
            "scope": "Synthetic renderer example; no real evaluation",
        },
    }.items():
        (source / name).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    package_evidence(source)
    result = generate_report(source, output / "generated", "report", standalone=True)
    report = output / "generated/report"
    report.rename(output / "report")
    (output / "generated").rmdir()
    checked = verify_package(output / "report/evidence.zip")
    if result["exit_code"] != 0 or not checked["complete"]:
        raise ValueError("synthetic report generation or package verification failed")
    summary = {"synthetic": True, "model_calls": 0, "report_complete": result["complete"]}
    (output / "generation.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new output directory")
    print(json.dumps(generate(parser.parse_args().output)))
