"""Read-only machine exports; conversion success never replaces the source result."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

from fuzzctl.contracts import Chain
from fuzzctl.evidence import package_evidence, validate_references
from fuzzctl.replay import inventory
from fuzzctl.sandbox.runtime import write_json

RESULTS = ("report.json", "minimize_diff.json", "replay_diff.json", "diff.json", "run.json")
METRICS = ("metrics.json", "coverage.json", "ledger.json")
CSV_FIELDS = ("schema_version", "run_id_json", "source_exit_code", "pointer", "type", "value_json")


def _read(path):
    value = json.loads(path.read_text(encoding="utf-8"))
    # Reject NaN/Infinity rather than emitting nonstandard machine JSON.
    json.dumps(value, allow_nan=False)
    return value


def _leaves(value, pointer=""):
    if isinstance(value, dict) and value:
        for key, item in value.items():
            escaped = key.replace("~", "~0").replace("/", "~1")
            yield from _leaves(item, pointer + "/" + escaped)
    elif isinstance(value, list) and value:
        for index, item in enumerate(value):
            yield from _leaves(item, pointer + "/" + str(index))
    else:
        kind = (
            "null"
            if value is None
            else "boolean"
            if isinstance(value, bool)
            else "object"
            if isinstance(value, dict)
            else "array"
            if isinstance(value, list)
            else "string"
            if isinstance(value, str)
            else "number"
        )
        yield pointer, kind, json.dumps(value, ensure_ascii=False, allow_nan=False)


def _source_data(source, files):
    selected = [name for name in RESULTS if name in files]
    if not selected:
        raise ValueError("no supported root result in source manifest")
    results = {name: _read(source / name) for name in selected}
    if any(not isinstance(value, dict) for value in results.values()):
        raise ValueError("root results must be JSON objects")
    primary = selected[0]
    result = results[primary]
    run_id = result.get("source_run_id") if primary == "report.json" else result.get("run_id")
    if not isinstance(run_id, str) or not run_id:
        raise ValueError("source run_id required")
    for name, value in results.items():
        code = value.get("exit_code")
        if type(code) is not int or code not in {0, 1, 2}:
            raise ValueError("source exit_code must be 0, 1 or 2: " + name)
        if name == "diff.json":
            expected = {"pass": 0, "fail": 1, "inconclusive": 2}.get(value.get("conclusion"))
            if expected != code:
                raise ValueError("regression conclusion/exit_code conflict")
        if name == "replay_diff.json":
            expected = {
                "confirmed": 1,
                "flaky": 0,
                "diagnostic": 2,
                "confirmation_incomplete": 2,
            }.get(value.get("status"))
            if expected != code:
                raise ValueError("replay status/exit_code conflict")
        validate_references(source, value)
    if "chain.json" in files:
        chain = Chain.model_validate_json((source / "chain.json").read_bytes())
        validate_references(source, chain.model_dump(mode="json", by_alias=True))
    else:
        chain = None
    metrics = {name: _read(source / name) for name in METRICS if name in files}
    for value in metrics.values():
        validate_references(source, value)
    fingerprints = {}
    if "config/fingerprint.json" in files:
        fingerprints["config/fingerprint.json"] = _read(source / "config/fingerprint.json")
    if chain:
        fingerprints["chain.json#/fingerprint"] = chain.fingerprint
    for name in (
        "protocol.json",
        "original/protocol.json",
        "origin/config/fingerprint.json",
        "original/origin/config/fingerprint.json",
    ):
        if name not in files:
            continue
        saved = _read(source / name)
        fingerprint = saved.get("fingerprint") if name.endswith("protocol.json") else saved
        if fingerprint:
            fingerprints[name] = fingerprint
    if primary == "diff.json":
        for index, entry in enumerate(result.get("entries", [])):
            for version in ("before", "after"):
                fingerprint = entry.get(version, {}).get("fingerprint")
                if fingerprint is not None:
                    fingerprints[f"diff.json#/entries/{index}/{version}/fingerprint"] = fingerprint
    code = result["exit_code"]
    warnings = []
    if any(value.get("complete") is False or value["exit_code"] == 2 for value in results.values()):
        code = 2
        warnings.append("source incomplete/failed; saved risk contents remain available")
    complete_record = result if "complete" in result else results.get("run.json", {})
    if complete_record.get("complete") is not True:
        code = 2
        warnings.append("explicit source completion unavailable")
    if any(value["exit_code"] == 1 for value in results.values()) and result["exit_code"] == 0:
        code = 2
        warnings.append("conflicting source outcomes; inspect saved results")
    fingerprints_valid = bool(fingerprints) and all(
        isinstance(value, dict) and value for value in fingerprints.values()
    )
    if not fingerprints_valid:
        warnings.append("source fingerprint unavailable")
        code = 2
    for value in results.values():
        saved_id = value.get("source_run_id", value.get("run_id"))
        if saved_id != run_id:
            raise ValueError("root results refer to different source run IDs")
    if chain and chain.run_id != run_id and primary != "report.json":
        raise ValueError("chain and root result refer to different run IDs")
    return {
        "schema_version": "1.0",
        "run_id": run_id,
        "source_kind": primary,
        "source_exit_code": code,
        "source_reported_exit_code": result["exit_code"],
        "source_status": result.get("conclusion", result.get("status", result.get("confirmation"))),
        "source_complete": code != 2,
        "fingerprints": fingerprints or None,
        "fingerprint_na_reason": None
        if fingerprints_valid
        else "missing or invalid saved fingerprint",
        "results": results,
        "metrics": metrics or None,
        "metrics_na_reason": None if metrics else "no saved metrics; not measured by export",
        "scope": result.get("scope"),
        "warnings": warnings,
        "verification": "manifest hashes, root chain and result references; no replay",
    }


def export_evidence(source: Path, output: Path, *, format="both"):
    if format not in {"both", "json", "csv"}:
        raise ValueError("unsupported export format")
    source, output = source.resolve(strict=True), output.resolve()
    if not source.is_dir() or output.is_relative_to(source) or source.is_relative_to(output):
        raise ValueError("export output must be separate from immutable source")
    output.mkdir(parents=True, exist_ok=False)
    receipt = {
        "schema_version": "1.0",
        "export_complete": False,
        "exit_code": 2,
        "source_exit_code": None,
        "source_run_id": None,
        "format": format,
        "model_calls": 0,
        "errors": [],
        "files": [],
    }
    try:
        files = inventory(source)
        data = _source_data(source, files)
        data["source_manifest_sha256"] = hashlib.sha256(
            (source / "manifest.sha256.json").read_bytes()
        ).hexdigest()
        # Check again before publishing so concurrent source changes fail closed.
        if inventory(source) != files:
            raise ValueError("source manifest changed during export")
        if format in {"both", "json"}:
            write_json(output / "export.json", data)
            receipt["files"].append("export.json")
        if format in {"both", "csv"}:
            with (output / "export.csv").open("x", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS, lineterminator="\n")
                writer.writeheader()
                for pointer, kind, value in _leaves(data):
                    writer.writerow(
                        {
                            "schema_version": "1.0",
                            "run_id_json": json.dumps(data["run_id"], ensure_ascii=False),
                            "source_exit_code": data["source_exit_code"],
                            "pointer": pointer,
                            "type": kind,
                            "value_json": value,
                        }
                    )
            receipt["files"].append("export.csv")
        receipt.update(
            export_complete=True,
            exit_code=0,
            source_exit_code=data["source_exit_code"],
            source_run_id=data["run_id"],
            source_kind=data["source_kind"],
            source_complete=data["source_complete"],
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        receipt["errors"].append({"type": type(error).__name__, "message": str(error)})
    write_json(output / "export-result.json", receipt)
    package_evidence(output)
    return receipt
