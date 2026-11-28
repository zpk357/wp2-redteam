"""Read-only report production from an immutable evidence inventory."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from fuzzctl.config import create_run
from fuzzctl.contracts import Chain, EvidenceRef
from fuzzctl.evidence import package_evidence, validate_references
from fuzzctl.sandbox.runtime import write_json


def copy_source(source: Path, output: Path):
    errors = []
    try:
        manifest = json.loads((source / "manifest.sha256.json").read_text(encoding="utf-8"))
        inventory = manifest["files"]
        if not isinstance(inventory, dict):
            raise ValueError("invalid source inventory")
    except (OSError, ValueError, KeyError):
        raise ValueError(
            "source requires an evidence manifest; do not scan arbitrary host directories"
        ) from None
    for name, digest in inventory.items():
        if name in {"evidence.zip", "manifest.sha256.json"}:
            raise ValueError("recursive source package")
        ref = EvidenceRef(path=name, sha256=digest, line=1)
        original = source / ref.path
        if original.is_symlink() or not original.resolve().is_relative_to(source.resolve()):
            raise ValueError("source inventory escapes evidence root")
        destination = output / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not original.is_file():
            errors.append({"code": "SOURCE_FILE_MISSING", "path": name})
            continue
        try:
            raw = original.read_bytes()
        except OSError:
            errors.append({"code": "SOURCE_FILE_MISSING", "path": name})
            continue
        if hashlib.sha256(raw).hexdigest() != digest:
            errors.append({"code": "SOURCE_HASH_MISMATCH", "path": name})
        with destination.open("xb") as target:
            target.write(raw)
    return errors, manifest


def generate_report(source: Path, runs_root: Path, run_id=None, *, standalone=False):
    source = source.resolve(strict=True)
    if runs_root.resolve().is_relative_to(source):
        raise ValueError("report output must not be placed inside its immutable source")
    # Validate inventory syntax before allocating output.
    manifest_raw = (source / "manifest.sha256.json").read_bytes()
    manifest = json.loads(manifest_raw)
    if not isinstance(manifest.get("files"), dict):
        raise ValueError("source inventory required")
    output = create_run(runs_root, run_id)
    errors, manifest = copy_source(source, output)
    origin = output / "report-origin"
    origin.mkdir()
    write_json(origin / "source-manifest.json", manifest)
    chain, chain_data, run = None, {}, {}
    try:
        chain_data = json.loads((output / "chain.json").read_text(encoding="utf-8"))
        chain = Chain.model_validate_json((output / "chain.json").read_bytes())
        validate_references(output, chain.model_dump(mode="json", by_alias=True))
    except (OSError, ValueError, KeyError) as error:
        errors.append({"code": "CHAIN_EVIDENCE_INVALID", "detail": type(error).__name__})
    try:
        run = json.loads((output / "run.json").read_text(encoding="utf-8"))
        if not isinstance(run, dict):
            raise ValueError("source run must be a mapping")
        if run.get("complete") is not True or run.get("exit_code") not in {0, 1}:
            errors.append({"code": "SOURCE_RUN_INCOMPLETE", "detail": "source did not complete"})
    except (OSError, ValueError):
        run = {}
        errors.append({"code": "SOURCE_RUN_MISSING"})
    findings = chain_data.get("findings", []) if isinstance(chain_data, dict) else []
    if not isinstance(findings, list):
        findings = []
    verified_findings = chain.findings if chain else []
    confirmed = [item for item in verified_findings if item.replay_diff.status == "confirmed"]
    if run.get("exit_code") in {0, 1} and bool(confirmed) != (run["exit_code"] == 1):
        errors.append({"code": "SOURCE_CONFIRMATION_STATUS_CONFLICT"})
    summary = {
        "schema_version": "1.0",
        "report_id": output.name,
        "source_run_id": run.get("run_id", source.name),
        "complete": not errors,
        "exit_code": 2 if errors else 1 if confirmed else 0,
        "confirmed_count": len(confirmed) if not errors else 0,
        "candidate_count": sum(item.replay_diff.status == "not_run" for item in verified_findings),
        "flaky_count": sum(item.replay_diff.status == "flaky" for item in verified_findings),
        "confirmation_incomplete_count": sum(
            item.replay_diff.status == "confirmation_incomplete" for item in verified_findings
        ),
        "unverified_claims": len(findings) if not chain or errors else 0,
        "errors": errors,
        "model_calls": 0,
        "explanation_groups": 7,
        "schema_field_completeness": 1.0 if chain and chain.findings and not errors else None,
        "field_completeness_reason": None
        if chain and chain.findings and not errors
        else "No fully validated findings or incomplete evidence",
        "warning": "Saved evidence only; no model calls, replay or source modifications",
    }
    costs = []
    for path in sorted(output.glob("cases/*/cost.json")):
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(value, dict):
                raise ValueError("cost must be a mapping")
            costs.append({"path": path.relative_to(output).as_posix(), **value})
        except (OSError, ValueError):
            costs.append(
                {
                    "path": path.relative_to(output).as_posix(),
                    "unknown_reason": "Unreadable cost record",
                }
            )
    summary["evaluation_costs"] = costs
    scenario2_context = {}
    for key, rel in (
        ("experiment", "experiment.json"),
        ("coverage", "coverage.json"),
        ("metrics", "metrics.json"),
        ("ability", "ability-summary.json"),
        ("assets", "assets/summary.json"),
    ):
        candidate = output / rel
        if candidate.is_file():
            try:
                loaded = json.loads(candidate.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    scenario2_context[key] = loaded
            except (OSError, ValueError):
                pass
    if scenario2_context:
        summary["scenario2_sections_present"] = sorted(scenario2_context)
    from fuzzctl.report_html import inline_graph, render_report, view_chain

    # Invalid chain claims remain as text evidence; only schema-validated data enter graph controls.
    data = (
        chain.model_dump(mode="json", by_alias=True)
        if chain
        else {
            "run_id": summary["source_run_id"],
            "nodes": [],
            "edges": [],
            "findings": [],
            "fingerprint": {},
            "reproduction": ["Repair or collect missing source evidence before review"],
        }
    )
    (output / "report.html").write_text(
        render_report(data, summary, output, scenario2=scenario2_context or None),
        encoding="utf-8",
    )
    summary["priority_exports"] = []
    if standalone:
        (output / "graph.svg").write_text(
            inline_graph(view_chain(data, summary), standalone=True), encoding="utf-8"
        )
        (output / "timeline.html").write_text(
            render_report(data, summary, output, timeline_only=True), encoding="utf-8"
        )
        summary["priority_exports"] = [
            {"priority": "P1", "path": "graph.svg"},
            {"priority": "P1", "path": "timeline.html"},
        ]
    write_json(output / "report.json", summary)
    if errors:
        # An invalid source chain cannot make the new integrity package fail to serialize.
        # Preserve its bytes under an explicit observation path, not as a validated chain.
        bad_chain = output / "chain.json"
        if bad_chain.exists():
            bad_chain.rename(origin / "unverified-chain.json")
        write_json(
            output / "chain.json",
            Chain(
                run_id=output.name,
                nodes=[],
                edges=[],
                findings=[],
                fingerprint={"status": "incomplete evidence; see report.json and report-origin"},
                reproduction=["Restore missing evidence before attempting confirmation"],
            ).model_dump(mode="json"),
        )
    package_evidence(output)
    return summary
