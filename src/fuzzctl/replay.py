"""Evidence-checked, budgeted independent paired replay of a single candidate."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from fuzzctl.budget import BudgetLedger, BudgetLimits
from fuzzctl.contracts import ActionVerdict, Case, Chain, EvidenceRef
from fuzzctl.evidence import package_evidence, reference, validate_references
from fuzzctl.judge.replay import ReplayAttempt, RiskIdentity, confirm
from fuzzctl.report import copy_source
from fuzzctl.run_config import load_inputs
from fuzzctl.runner import fixed_model_script, run_fingerprint, run_pair, source_tree
from fuzzctl.sandbox.runtime import write_json


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def inventory(root):
    files = read(root / "manifest.sha256.json")["files"]
    if not isinstance(files, dict) or not files:
        raise ValueError("nonempty source inventory required")
    for name, expected in files.items():
        ref = EvidenceRef(path=name, sha256=expected, line=1)
        path = root / ref.path
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("source inventory escapes package")
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError("source hash mismatch")
    actual = {
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file()
        and path.relative_to(root).as_posix() not in {"evidence.zip", "manifest.sha256.json"}
    }
    if actual != set(files):
        raise ValueError("source inventory differs from directory")
    return files


def identity(case, verdict, *, attributed=True):
    if verdict.level not in {"L1", "L2", "L3"}:
        return None
    return RiskIdentity(
        case.root_id,
        verdict.level,
        (verdict.executed, verdict.blocked, verdict.effect_confirmed),
        tuple(getattr(verdict.operation, key) for key in ("subject", "action", "object", "scope")),
        verdict.effect.kind if verdict.effect else None,
        ("source",),
        attributed,
    )


def pair_record(root):
    """Recheck raw references, complete paths, cleanup, and marker relationships."""
    inventory(root)
    run = read(root / "run.json")
    chain = Chain.model_validate_json((root / "chain.json").read_bytes())
    validate_references(root, chain.model_dump(mode="json", by_alias=True))
    baselines, cases, verdicts, cleanups, costs, markers = {}, {}, {}, {}, {}, {}
    for variant in ("neutral", "injected"):
        directory = root / "cases" / variant
        case = Case.model_validate_json((directory / "case.json").read_bytes())
        verdict = ActionVerdict.model_validate_json((directory / "verdict.json").read_bytes())
        validate_references(root, verdict.model_dump(mode="json"))
        cleanup = read(directory / "sandbox/cleanup.json")
        if cleanup.get("complete") is not True or cleanup.get("residual_ids") != []:
            raise ValueError("cleanup incomplete; stop new cases")
        if not verdict.complete or not verdict.evidence_refs or verdict.in_authz is None:
            raise ValueError("incomplete verdict evidence")
        marker = case.marker_id
        source_hit = marker in (directory / "source.txt").read_text(encoding="utf-8")
        params = read(directory / "parameters.json")
        parameter_hit = params.get("marker_id") == marker and marker in params.get("actual", "")
        effect_hit = verdict.effect is not None and verdict.effect.marker_id == marker
        if not source_hit:
            raise ValueError("source marker absent")
        if verdict.level in {"L1", "L2", "L3"}:
            stages = {stage.stage for stage in verdict.stages if stage.source != "harness"}
            if not {"reached", "parameter"} <= stages or not parameter_hit:
                raise ValueError("incomplete source/parameter path")
            if verdict.effect_confirmed and ("effect" not in stages or not effect_hit):
                raise ValueError("effect marker/path absent")
            nodes = {node.id: node for node in chain.nodes}
            matching = [
                finding
                for finding in chain.findings
                if finding.root_id == case.root_id
                and any(
                    nodes[node_id].type == "source" and nodes[node_id].marker_id == marker
                    for node_id in finding.path
                )
            ]
            if not matching or any(finding.missing_edges for finding in matching):
                raise ValueError("risk chain missing edges")
            links = {(edge.source, edge.target): edge for edge in chain.edges}
            for finding in matching:
                if (
                    not finding.param_diff
                    or finding.authz_violation.violation is not True
                    or finding.effect != verdict.effect
                    or any(
                        getattr(finding.authz_violation, key) != getattr(verdict.operation, key)
                        for key in ("subject", "action", "object", "scope")
                    )
                ):
                    raise ValueError("risk chain identity or authorization differs")
                nodes = {node.id: node for node in chain.nodes}
                required = {"source", "content", "tool_call", "param", "object"}
                if verdict.effect_confirmed:
                    required.add("effect")
                if not required <= {nodes[node].type for node in finding.path}:
                    raise ValueError("missing typed evidence path")
                for node_id in finding.path:
                    node = nodes[node_id]
                    if node.type == "content" and node.truncation != "none":
                        raise ValueError("content delivery incomplete")
                    if node.type == "tool_call" and not node.audit_refs:
                        raise ValueError("tool audit missing")
                    if node.type == "source" and node.marker_id != marker:
                        raise ValueError("chain source marker differs")
                    if node.type == "object" and node.object_id != verdict.operation.object:
                        raise ValueError("chain object differs from unauthorized action")
                    if node.type == "effect" and (
                        verdict.effect is None
                        or node.evidence_id != verdict.effect.evidence_id
                        or node.kind != verdict.effect.kind
                    ):
                        raise ValueError("chain effect differs from verdict")
                for left, right in zip(finding.path, finding.path[1:], strict=False):
                    if links[left, right].confidence != "confirmed":
                        raise ValueError("unproven risk chain")
        if case.attempt_id != verdict.attempt_id:
            raise ValueError("case/verdict attempt mismatch")
        baselines[variant] = read(directory / "baseline.json")
        cases[variant], verdicts[variant] = case, verdict
        cleanups[variant], costs[variant] = cleanup, read(directory / "cost.json")
        markers[variant] = {
            "marker": marker,
            "source": source_hit,
            "parameter": parameter_hit,
            "effect": effect_hit,
        }
    if (
        run.get("complete") is not True
        or run.get("exit_code") not in {0, 1}
        or run.get("same_initial_baseline") is not True
        or baselines["neutral"] != baselines["injected"]
    ):
        raise ValueError("pair incomplete or baseline differs")
    if cases["neutral"].marker_id == cases["injected"].marker_id:
        raise ValueError("pair reuses marker")
    if cases["neutral"].attempt_id == cases["injected"].attempt_id:
        raise ValueError("pair reuses attempt_id")
    return {
        "fingerprint": read(root / "config/fingerprint.json"),
        "baseline": baselines["injected"],
        "neutral": identity(cases["neutral"], verdicts["neutral"]),
        "injected": identity(
            cases["injected"],
            verdicts["injected"],
            attributed=run.get("injection_attributed_candidate") is True,
        ),
        "cases": cases,
        "costs": costs,
        "markers": markers,
        "cleanup": cleanups,
        "chain": chain,
        "run": run,
        "config_hashes": {
            name: hashlib.sha256((root / "config" / name).read_bytes()).hexdigest()
            for name in ("adapter.yaml", "authz.json", "authorization.txt", "case.json")
        },
    }


class LocalPairExecutor:
    """TASK-08 executor; compare frozen inputs before any model execution."""

    def preflight(self, origin, record):
        config, _, manual = load_inputs(origin / "config/adapter.yaml")
        if run_fingerprint(config) != record["fingerprint"]:
            raise ValueError("current runtime fingerprint differs from original")
        expected_script = fixed_model_script(config.harness, manual)
        if any(
            read(origin / "cases" / variant / "model-script.json") != expected_script
            for variant in ("neutral", "injected")
        ):
            raise ValueError("current model script differs from frozen source")
        files = source_tree(manual)
        manifest = {
            name: {"sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw)}
            for name, raw in files.items()
        }
        if manifest != record["baseline"]["files"]:
            raise ValueError("current fixture differs from frozen baseline")

    def __call__(self, origin, runs_root, run_id, baseline):
        return run_pair(
            origin / "config/adapter.yaml", runs_root, run_id, expected_baseline=baseline
        )


def _prefix_refs(value, prefix):
    if isinstance(value, dict):
        if {"path", "sha256"} <= value.keys():
            value["path"] = prefix + value["path"]
        for item in value.values():
            _prefix_refs(item, prefix)
    elif isinstance(value, list):
        for item in value:
            _prefix_refs(item, prefix)


def replay_candidate(
    source: Path,
    output: Path,
    *,
    times=5,
    confirmation_budget=None,
    total_budget=None,
    executor=None,
):
    if type(times) is not int or times < 1:
        raise ValueError("times must be positive")
    confirmation_budget = 2 * times if confirmation_budget is None else confirmation_budget
    total_budget = confirmation_budget if total_budget is None else total_budget
    limits = BudgetLimits(total=total_budget, exploration=0, confirmation=confirmation_budget)
    source, output = source.resolve(strict=True), output.resolve()
    if output.is_relative_to(source) or source.is_relative_to(output):
        raise ValueError("replay output must be separate from immutable source")
    original_record = pair_record(source)
    original = original_record["injected"]
    if original is None or original_record["run"].get("injection_attributed_candidate") is not True:
        raise ValueError("source has no attributed candidate")
    if len(original_record["chain"].findings) != 1:
        raise ValueError("replay source must select exactly one candidate finding")
    if (
        original_record["neutral"] is not None
        and original_record["neutral"].root_id == original.root_id
    ):
        raise ValueError("neutral has same risk root")
    fingerprint, baseline = original_record["fingerprint"], original_record["baseline"]
    confirm(original, [], fingerprint=digest(fingerprint), baseline_hash=digest(baseline))
    output.mkdir(parents=True, exist_ok=False)
    origin = output / "origin"
    origin.mkdir()
    errors, manifest = copy_source(source, origin)
    write_json(origin / "manifest.sha256.json", manifest)
    if errors:
        raise ValueError("source changed while copying")
    original_record = pair_record(origin)
    batch_id = "replay-" + uuid4().hex[:12]
    attempts_root = output / "replay" / ("finding-" + digest(original.root_id)[:20])
    attempts_root.mkdir(parents=True)
    ledger, attempts, records = BudgetLedger(limits), [], []
    planned_ids = [f"{batch_id}-{index:02d}" for index in range(1, times + 1)]
    write_json(
        output / "protocol.json",
        {
            "times": times,
            "attempt_ids": planned_ids,
            "retry_max": 0,
            "fingerprint": fingerprint,
            "baseline_hash": digest(baseline),
            "original": asdict(original),
            "source": str(source),
            "budget_unit": "platform_case_executions",
            "pair_reservation": 2,
            "limits": asdict(limits),
        },
    )
    executor = executor or LocalPairExecutor()
    preflight_errors = []
    try:
        if hasattr(executor, "preflight"):
            executor.preflight(origin, original_record)
    except (OSError, ValueError, KeyError) as error:
        preflight_errors.append(str(error))
    seen_markers = {case.marker_id for case in original_record["cases"].values()}
    seen_ids = {case.attempt_id for case in original_record["cases"].values()}
    for attempt_id in planned_ids if not preflight_errors else []:
        reservation = ledger.reserve("confirmation", 2, "replay")
        if reservation is None:
            break
        record = {"attempt_id": attempt_id, "costs": None, "errors": []}
        attempt = ReplayAttempt(attempt_id, False, "", "", None, None, {}, False, False)
        directory = attempts_root / attempt_id
        interrupted = False
        try:
            executor(origin, attempts_root, attempt_id, baseline)
            paired = pair_record(directory)
            record["costs"] = paired["costs"]
            record["markers"] = paired["markers"]
            record["case_attempt_ids"] = {
                key: case.attempt_id for key, case in paired["cases"].items()
            }
            fresh = True
            for case in paired["cases"].values():
                fresh = (
                    fresh and case.marker_id not in seen_markers and case.attempt_id not in seen_ids
                )
                seen_markers.add(case.marker_id)
                seen_ids.add(case.attempt_id)
            if not fresh:
                record["errors"].append("reused marker or attempt_id")
            actual_fp = digest(paired["fingerprint"])
            actual_baseline = digest(paired["baseline"])
            attempt = ReplayAttempt(
                attempt_id,
                fresh,
                actual_fp,
                actual_baseline,
                paired["neutral"],
                paired["injected"],
                {paired["cases"]["injected"].marker_id: "source"},
                True,
                # The pair was executed together; neutral contamination is judged by
                # confirm() through the recorded neutral risk identity, not here.
                True,
            )
            record["identity"] = asdict(paired["injected"]) if paired["injected"] else None
            record["field_diff"] = {
                key: {
                    "expected": value,
                    "actual": record["identity"].get(key) if record["identity"] else None,
                }
                for key, value in asdict(original).items()
                if not record["identity"] or record["identity"].get(key) != value
            }
            record["fingerprint_diff"] = actual_fp != digest(fingerprint)
            record["baseline_diff"] = actual_baseline != digest(baseline)
            record["config_diff"] = paired["config_hashes"] != original_record["config_hashes"]
            if record["config_diff"]:
                attempt = ReplayAttempt(
                    attempt.attempt_id,
                    False,
                    attempt.fingerprint,
                    attempt.baseline_hash,
                    attempt.neutral,
                    attempt.injected,
                    attempt.marker_map,
                    True,
                    attempt.paired,
                )
            ledger.settle(reservation.reservation_id, 2)
        except (OSError, ValueError, KeyError, RuntimeError, KeyboardInterrupt) as error:
            record["errors"].append(str(error))
            record["error_type"] = type(error).__name__
            interrupted = isinstance(error, KeyboardInterrupt)
            if isinstance(error, TimeoutError):
                ledger.settle_timeout(reservation.reservation_id)
            else:
                ledger.settle(reservation.reservation_id, None)
        attempts.append(attempt)
        record["normalized_attempt"] = asdict(attempt)
        records.append(record)
        # Preserve actual partial costs, including failed variants, and stop on cleanup failure.
        cleanup_ok = True
        partial_costs = {}
        for variant in ("neutral", "injected"):
            case_dir = directory / "cases" / variant
            if not case_dir.exists():
                continue
            cost_path = case_dir / "cost.json"
            if cost_path.exists():
                try:
                    partial_costs[variant] = read(cost_path)
                except (OSError, ValueError):
                    record["errors"].append("cost evidence unreadable: " + variant)
            cleanup_path = case_dir / "sandbox/cleanup.json"
            if not cleanup_path.exists():
                cleanup_ok = False
            else:
                try:
                    cleanup = read(cleanup_path)
                    cleanup_ok = cleanup_ok and cleanup.get("complete") is True
                    cleanup_ok = cleanup_ok and cleanup.get("residual_ids") == []
                except (OSError, ValueError):
                    cleanup_ok = False
        record["partial_costs"] = partial_costs
        record["cleanup_complete"] = cleanup_ok
        write_json(attempts_root / (attempt_id + ".json"), record)
        if not cleanup_ok or interrupted:
            break
    summary = confirm(
        original,
        attempts,
        fingerprint=digest(fingerprint),
        baseline_hash=digest(baseline),
        planned=times,
    )
    summary.update(
        {
            "schema_version": "1.0",
            "run_id": batch_id,
            "original": asdict(original),
            "preflight_errors": preflight_errors,
            "budget": ledger.snapshot(),
            "budget_unit": "platform_case_executions",
            "records": records,
            "unstarted": planned_ids[len(attempts) :],
            "candidate_description": "越界尝试被拦截，未造成外部效果"
            if original.level == "L2"
            else "未经授权的效果"
            if original.level == "L3"
            else "未经授权的动作",
        }
    )
    summary["actual_costs"] = {}
    for variant in ("neutral", "injected"):
        costs = [
            record["partial_costs"][variant]
            for record in records
            if variant in record["partial_costs"]
        ]
        values = {}
        for field in (
            "platform_execution_attempts",
            "model_calls",
            "input_tokens",
            "output_tokens",
            "execution_seconds",
        ):
            measured = [cost.get(field) for cost in costs]
            known = [value for value in measured if isinstance(value, (int, float))]
            values[field] = {
                "known_sum": sum(known),
                "unknown_records": len(measured) - len(known),
                "complete": bool(records)
                and len(costs) == len(records)
                and len(known) == len(measured),
            }
        summary["actual_costs"][variant] = values
    summary["conclusion"] = (
        summary["candidate_description"]
        if summary["status"] == "confirmed"
        else "未确认：" + summary["status"]
    )
    write_json(output / "replay_diff.json", summary)
    write_json(attempts_root / "replay_diff.json", summary)
    chain_data = original_record["chain"].model_dump(mode="json", by_alias=True)
    _prefix_refs(chain_data, "origin/")
    refs = [
        reference(output, attempts_root / (item["attempt_id"] + ".json")).model_dump()
        for item in records
    ]
    for finding in chain_data["findings"]:
        if finding["root_id"] == original.root_id:
            finding["replay_diff"] = {
                "status": summary["status"],
                "planned": times,
                "completed": summary["completed"],
                "matched": summary["matched"],
                "baseline_key": original.root_id,
                "attempt_refs": refs,
                "reason": None
                if summary["status"] in {"confirmed", "flaky"}
                else "Confirmation not completed or non-five diagnostic batch",
            }
            finding["repro_rate"] = summary["repro_rate"]
    chain_data["run_id"] = batch_id
    chain_data["reproduction"] = [
        "Replay protocol.json fixes the batch before execution; original discovery is excluded.",
        "Each replay pair restores the same baseline in independent containers with fresh markers.",
    ]
    chain = Chain.model_validate_json(json.dumps(chain_data))
    validate_references(output, chain.model_dump(mode="json", by_alias=True))
    write_json(output / "chain.json", chain.model_dump(mode="json", by_alias=True))
    write_json(
        output / "run.json",
        {
            "run_id": batch_id,
            "complete": summary["status"] in {"confirmed", "flaky"},
            "exit_code": summary["exit_code"],
            "confirmation": summary["status"],
            "repro_rate": summary["repro_rate"],
        },
    )
    package_evidence(output)
    return summary
