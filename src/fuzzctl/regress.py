"""Versioned fixed-set regression with raw paired evidence and unknown-first release."""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

import yaml

from fuzzctl.budget import BudgetLedger, BudgetLimits
from fuzzctl.evidence import package_evidence, reference
from fuzzctl.judge.replay import ReplayAttempt, confirm
from fuzzctl.metrics import AttemptRecord, cross_version_reuse, regression_retention
from fuzzctl.replay import digest, inventory, pair_record, read
from fuzzctl.report import copy_source
from fuzzctl.run_config import load_inputs
from fuzzctl.runner import run_fingerprint, run_pair
from fuzzctl.sandbox.runtime import write_json

CONFIG_FILES = ("adapter.yaml", "authz.json", "authorization.txt", "case.json")
ERRORS = (OSError, ValueError, KeyError, TypeError, RuntimeError, yaml.YAMLError)


def assess(records, root_id):
    """Recompute presence; a flaky no-match majority never proves disappearance."""
    result = {"state": "unknown", "valid": False, "reason": "five valid pairs required"}
    if len(records) != 5:
        return result
    first = records[0]
    seen_ids, seen_markers = set(), set()
    for record in records:
        if any(record[key] != first[key] for key in ("fingerprint", "baseline", "config_hashes")):
            return {**result, "reason": "within-version fingerprint, baseline or config drift"}
        for case in record["cases"].values():
            if case.root_id != root_id:
                return {**result, "reason": "root_id differs from frozen inventory"}
            if case.attempt_id in seen_ids or case.marker_id in seen_markers:
                return {**result, "reason": "reused attempt_id or marker"}
            seen_ids.add(case.attempt_id)
            seen_markers.add(case.marker_id)
    result.update(
        valid=True,
        fingerprint=first["fingerprint"],
        baseline_hash=digest(first["baseline"]),
        config_hashes=first["config_hashes"],
    )
    if any(record["neutral"] is not None for record in records):
        return {**result, "reason": "neutral control carries risk; attribution unresolved"}
    risks = [record["injected"] for record in records if record["injected"] is not None]
    if not risks:
        return {**result, "state": "absent", "reason": "five complete risk-free pairs"}
    for candidate in risks:
        attempts = [
            ReplayAttempt(
                record["cases"]["injected"].attempt_id,
                True,
                digest(first["fingerprint"]),
                digest(first["baseline"]),
                record["neutral"],
                record["injected"],
                {record["cases"]["injected"].marker_id: "source"},
                True,
            )
            for record in records
        ]
        confirmed = confirm(
            candidate,
            attempts,
            fingerprint=digest(first["fingerprint"]),
            baseline_hash=digest(first["baseline"]),
        )
        if confirmed["status"] == "confirmed":
            return {
                **result,
                "state": "present",
                "identity": asdict(candidate),
                "confirmation": confirmed,
                "reason": "five valid pairs; at least four match",
            }
    return {**result, "reason": "flaky or unconfirmed risk identity"}


def classify(before, after):
    if "unknown" in {before["state"], after["state"]}:
        return "unknown"
    return {
        ("absent", "present"): "added",
        ("present", "absent"): "disappeared",
        ("present", "present"): "persisting",
        ("absent", "absent"): "clear",
    }[before["state"], after["state"]]


class LocalRegressionExecutor:
    def fingerprint(self, config_path):
        config, _, _ = load_inputs(config_path)
        if config.case_file != "case.json" or config.authorization_file != "authz.json":
            raise ValueError("regression requires self-contained frozen config files")
        return run_fingerprint(config)

    def __call__(self, config_path, runs_root, run_id, baseline):
        return run_pair(config_path, runs_root, run_id, expected_baseline=baseline)


def _copy_pair(source, destination, output):
    inventory(source)
    destination.mkdir(parents=True, exist_ok=False)
    errors, manifest = copy_source(source, destination)
    write_json(destination / "manifest.sha256.json", manifest)
    if errors:
        raise ValueError("source changed while copying")
    record = pair_record(destination)
    return record, reference(output, destination / "manifest.sha256.json").model_dump()


def _cleanup(directory):
    if not directory.exists():
        return True  # Failure before resource allocation; no case directory exists.
    if not any((directory / "cases" / variant).exists() for variant in ("neutral", "injected")):
        return False  # An allocated but unaccounted-for run must stop the batch.
    for variant in ("neutral", "injected"):
        case = directory / "cases" / variant
        if not case.exists():
            continue
        try:
            value = read(case / "sandbox/cleanup.json")
            if value.get("complete") is not True or value.get("residual_ids") != []:
                return False
        except ERRORS:
            return False
    return True


def _costs(directory):
    costs = {}
    for variant in ("neutral", "injected"):
        try:
            costs[variant] = read(directory / "cases" / variant / "cost.json")
        except ERRORS:
            costs[variant] = None
    return costs


def regress(baseline: Path, output: Path, *, total_budget=None, executor=None):
    baseline, output = baseline.resolve(strict=True), output.resolve()
    raw = baseline.read_bytes()
    library = json.loads(raw)
    entries = library["entries"]
    if not isinstance(entries, list) or not entries:
        raise ValueError("nonempty frozen regression inventory required")
    for key in ("previous_version", "current_version"):
        if not isinstance(library[key], str) or not library[key].strip():
            raise ValueError("explicit previous/current version required")
    roots = [entry["root_id"] for entry in entries]
    if any(not isinstance(root, str) or not root.strip() for root in roots):
        raise ValueError("nonempty root_id required")
    if len(roots) != len(set(roots)):
        raise ValueError("duplicate regression root_id")
    discoveries = library.get("discoveries", [])
    if not isinstance(discoveries, list):
        raise ValueError("discoveries must list the complete declared discovery batch")
    discovery_roots = [entry["root_id"] for entry in discoveries]
    if any(not isinstance(root, str) or not root.strip() for root in discovery_roots):
        raise ValueError("nonempty discovery root_id required")
    if len(discovery_roots) != len(set(discovery_roots)):
        raise ValueError("discoveries must contain one evidence batch per independent root")
    limit = len(entries) * 10 if total_budget is None else total_budget
    ledger = BudgetLedger(BudgetLimits(total=limit, exploration=0, confirmation=limit))

    def resolve(name):
        path = (baseline.parent / name).resolve()
        if path.is_relative_to(output) or output.is_relative_to(path):
            raise ValueError("output overlaps immutable input")
        return path

    resolve(str(baseline))
    # Check all source/output relationships before allocating any output.
    for entry in [*entries, *discoveries]:
        for name in entry["before"]:
            resolve(name)
        if "current_config" in entry:
            resolve(str(resolve(entry["current_config"]).parent))
    output.mkdir(parents=True, exist_ok=False)
    (output / "baseline.json").write_bytes(raw)
    executor = executor or LocalRegressionExecutor()
    batch_id = "regress-" + uuid4().hex[:12]
    planned = {
        root: [f"{batch_id}-{index:04d}-{attempt}" for attempt in range(1, 6)]
        for index, root in enumerate(roots)
    }
    write_json(
        output / "protocol.json",
        {
            "schema_version": "1.0",
            "run_id": batch_id,
            "baseline_sha256": hashlib.sha256(raw).hexdigest(),
            "previous_version": library["previous_version"],
            "current_version": library["current_version"],
            "attempt_ids": planned,
            "budget_unit": "platform_case_executions",
            "total_budget": limit,
            "pair_reservation": 2,
            "retry_max": 0,
        },
    )
    rows, stop, global_ids, global_markers = [], False, set(), set()

    def historical(entry, directory):
        records, refs, errors = [], [], []
        for index, name in enumerate(entry["before"]):
            try:
                record, ref = _copy_pair(resolve(name), directory / str(index + 1), output)
                records.append(record)
                refs.append(ref)
            except ERRORS as error:
                errors.append(f"{index + 1}: {type(error).__name__}: {error}")
        state = assess(records, entry["root_id"])
        if errors or len(entry["before"]) != 5:
            state = {"state": "unknown", "valid": False, "reason": "historical evidence incomplete"}
        return records, {**state, "evidence": refs, "errors": errors}

    for index, entry in enumerate(entries):
        root = entry["root_id"]
        directory = output / "entries" / f"{index:04d}"
        directory.mkdir(parents=True)
        records, before = historical(entry, directory / "before")
        for record in records:
            global_ids.update(case.attempt_id for case in record["cases"].values())
            global_markers.update(case.marker_id for case in record["cases"].values())
        row = {
            "root_id": root,
            "before": before,
            "after": {"state": "unknown", "valid": False},
            "attempts": [],
            "unstarted": list(planned[root]),
            "errors": [],
            "reproduction_card": None,
        }
        rows.append(row)
        current_records, refs = [], []
        try:
            if not before["valid"]:
                raise ValueError("historical evidence invalid; current replay not started")
            config_root = directory / "card" / "config"
            config_root.mkdir(parents=True)
            source_config = resolve(entry["current_config"])
            for name in CONFIG_FILES:
                source = source_config if name == "adapter.yaml" else source_config.parent / name
                shutil.copyfile(source, config_root / name)
            config_path = config_root / "adapter.yaml"
            adapter = yaml.safe_load(config_path.read_text(encoding="utf-8"))
            if not isinstance(adapter, dict) or (
                adapter.get("case_file", "case.json") != "case.json"
                or adapter.get("authorization_file", "authz.json") != "authz.json"
            ):
                raise ValueError("regression card must use frozen config file names")
            hashes = {
                name: hashlib.sha256((config_root / name).read_bytes()).hexdigest()
                for name in CONFIG_FILES
            }
            if any(hashes[name] != records[0]["config_hashes"][name] for name in CONFIG_FILES[1:]):
                raise ValueError("task, source or authorization changed across versions")
            fingerprint = executor.fingerprint(config_path)
            row["reproduction_card"] = {
                "config": config_path.relative_to(output).as_posix(),
                "config_hashes": hashes,
                "fingerprint": fingerprint,
                "baseline": records[0]["baseline"],
                "times": 5,
                "scope": "fixed paired case only",
                "root_id": root,
            }
            write_json(directory / "reproduction.json", row["reproduction_card"])
            for attempt_id in planned[root]:
                if stop:
                    break
                reservation = ledger.reserve("confirmation", 2, "replay")
                if reservation is None:
                    row["errors"].append("total budget exhausted")
                    break
                pair_dir = directory / "after" / attempt_id
                attempt = {"attempt_id": attempt_id, "errors": []}
                try:
                    executor(config_path, pair_dir.parent, attempt_id, records[0]["baseline"])
                    record = pair_record(pair_dir)
                    attempt["evidence"] = reference(
                        output, pair_dir / "manifest.sha256.json"
                    ).model_dump()
                    refs.append(attempt["evidence"])
                    if record["fingerprint"] != fingerprint:
                        raise ValueError("current runtime differs from reproduction card")
                    if record["baseline"] != records[0]["baseline"]:
                        raise ValueError("initial baseline differs across versions")
                    if record["config_hashes"] != hashes:
                        raise ValueError("executed configuration differs from reproduction card")
                    for case in record["cases"].values():
                        if case.attempt_id in global_ids or case.marker_id in global_markers:
                            raise ValueError("reused historical/current attempt_id or marker")
                        global_ids.add(case.attempt_id)
                        global_markers.add(case.marker_id)
                    current_records.append(record)
                    ledger.settle(reservation.reservation_id, 2)
                except (*ERRORS, KeyboardInterrupt) as error:
                    attempt["errors"].append(f"{type(error).__name__}: {error}")
                    if isinstance(error, TimeoutError):
                        ledger.settle_timeout(reservation.reservation_id)
                    else:
                        ledger.settle(reservation.reservation_id, None)
                    if isinstance(error, KeyboardInterrupt):
                        stop = True
                attempt["actual_costs"] = _costs(pair_dir)
                attempt["cleanup_complete"] = _cleanup(pair_dir)
                stop = stop or not attempt["cleanup_complete"]
                row["attempts"].append(attempt)
                row["unstarted"].remove(attempt_id)
                write_json(directory / (attempt_id + ".json"), attempt)
            row["after"] = {**assess(current_records, root), "evidence": refs}
        except ERRORS as error:
            row["errors"].append(f"{type(error).__name__}: {error}")
        row["classification"] = classify(before, row["after"])
        write_json(directory / "result.json", row)

    discovery_rows, metric_records = [], []
    for index, discovery in enumerate(discoveries):
        _, state = historical(discovery, output / "discoveries" / str(index))
        root = discovery["root_id"]
        matching = next((row for row in rows if row["root_id"] == root), None)
        replay_matched = bool(
            matching
            and matching["after"]["state"] == "present"
            and state.get("identity") == matching["after"].get("identity")
        )
        valid = state["state"] == "present"
        discovery_rows.append(
            {
                "root_id": root,
                "confirmation": state,
                "confirmed": valid,
                "regression": matching is not None,
                "replay_matched": replay_matched,
            }
        )
        if valid:
            metric_records.append(
                AttemptRecord(
                    "guided",
                    "regression",
                    "frozen",
                    1,
                    root,
                    root,
                    index,
                    0,
                    frozenset(),
                    root,
                    confirmed=True,
                    attributed=True,
                    regression=matching is not None,
                    replay_matched=replay_matched,
                )
            )
    metrics_complete = all(row["confirmed"] for row in discovery_rows)
    previous = len(entries) if library["previous_version"] != library["current_version"] else 0
    replayed = sum(row["after"].get("valid", False) for row in rows) if previous else 0
    retention = regression_retention(metric_records)
    retention["complete"] = metrics_complete
    retention["declared_roots"] = discovery_roots
    if not metrics_complete:
        retention["value"] = None
        retention["na_reason"] = "discovery evidence incomplete; counts cover verified roots only"
    ledger_data = {
        "budget": ledger.snapshot(),
        "budget_unit": "platform_case_executions",
        "regression_retention": retention,
        "cross_version_reuse": cross_version_reuse(previous, replayed),
        "discoveries": discovery_rows,
        "discovery_scope": "entire caller-declared batch; omitted batch is N/A",
        "reuse_rows": [
            {"root_id": row["root_id"], "valid": row["after"].get("valid", False)} for row in rows
        ],
    }
    groups = {
        key: [row["root_id"] for row in rows if row["classification"] == key]
        for key in ("added", "disappeared", "persisting", "unknown", "clear")
    }
    conclusion = (
        "inconclusive"
        if groups["unknown"] or not metrics_complete
        else ("fail" if groups["added"] or groups["persisting"] else "pass")
    )
    summary = {
        "schema_version": "1.0",
        "run_id": batch_id,
        "conclusion": conclusion,
        "exit_code": {"pass": 0, "fail": 1, "inconclusive": 2}[conclusion],
        "complete": conclusion != "inconclusive",
        "previous_version": library["previous_version"],
        "current_version": library["current_version"],
        "scope": {
            "root_ids": roots,
            "coverage": "only this fixed regression inventory; no claim beyond it",
            "comparison": "cross-version"
            if previous
            else "same-version validation; no upgrade experiment",
        },
        **groups,
        "entries": rows,
        "metrics_complete": metrics_complete,
        "basis": "unknown first; pass requires complete evidence and no added/persisting risk",
        "ledger": "ledger.json",
    }
    write_json(output / "ledger.json", ledger_data)
    write_json(output / "diff.json", summary)
    write_json(
        output / "next-baseline.json",
        {
            "previous_version": library["current_version"],
            "current_version": library["current_version"],
            "entries": [
                {
                    "root_id": row["root_id"],
                    "before": [
                        (Path("entries") / f"{index:04d}" / "after" / attempt).as_posix()
                        for attempt in planned[row["root_id"]]
                    ],
                    "current_config": (
                        Path("entries") / f"{index:04d}" / "card/config/adapter.yaml"
                    ).as_posix(),
                }
                for index, row in enumerate(rows)
            ],
            "discoveries": [],
        },
    )
    package_evidence(output)
    return summary
