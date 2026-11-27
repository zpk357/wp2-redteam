"""Budgeted local probe -> plan -> paired search -> confirmation -> offline report."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path
from uuid import uuid4

from fuzzctl import policy
from fuzzctl.budget import BudgetLedger, BudgetLimits
from fuzzctl.config import create_run
from fuzzctl.contracts import Chain, EvidenceRef
from fuzzctl.evidence import package_evidence, reference, validate_references
from fuzzctl.evolution import mutate_case
from fuzzctl.export import export_evidence
from fuzzctl.judge.replay import ReplayAttempt, confirm
from fuzzctl.metrics import AttemptRecord, arm_metrics, ratio
from fuzzctl.nonfunctional import footprint, preflight, runtime_witness, scan_plaintext
from fuzzctl.plan import PlanCase, Template, generate_plan
from fuzzctl.plan_pair import build_chain, execute_pair, record_pair
from fuzzctl.plan_runner import load_demo_inputs
from fuzzctl.probe import execute_probe, run_probes
from fuzzctl.replay import _prefix_refs, digest
from fuzzctl.report import generate_report
from fuzzctl.sandbox.runtime import write_json
from fuzzctl.scheduler import GreedyScheduler, RandomScheduler, menu_hash

ERRORS = (OSError, ValueError, KeyError, RuntimeError, TypeError)


class LocalServices:
    def doctor(self, config, root, ledger):
        return preflight(config, root, ledger)

    def probes(self, config_path, root, ledger):
        def execute(output, config, kind, repetition):
            reservation = ledger.reserve("exploration", 1, "probe")
            if reservation is None:
                raise ValueError("mandatory probe budget exhausted")
            try:
                result = execute_probe(output, config, kind, repetition)
                ledger.settle(reservation.reservation_id, 1 if result["complete"] else None)
                return result
            except BaseException:
                ledger.settle(reservation.reservation_id, None)
                raise

        return run_probes(config_path, root, "probe-" + uuid4().hex[:16], executor=execute)

    def plan(self, source, output, seed):
        return generate_plan(source / "probe/ability-graph.json", output, seed=seed)

    def pair(self, output, config, case, template, fingerprint, neutral_only):
        return execute_pair(
            output,
            config,
            case,
            template,
            fingerprint,
            neutral_only=neutral_only,
            observer=runtime_witness,
        )

    def check(self, root):
        return record_pair(root)

    def chain(self, root, record):
        return build_chain(root, record)

    def nonfunctional(self, root, config):
        return {"footprint": footprint(root, config), "plaintext": scan_plaintext(root)}


def _merged_chain(evaluation, candidates, summaries, services, fingerprint):
    nodes, edges, findings = [], [], []
    for index, (root_id, candidate) in enumerate(candidates.items()):
        pair_root = evaluation / candidate["path"]
        checked = services.check(pair_root)
        data = services.chain(pair_root, checked).model_dump(mode="json", by_alias=True)
        _prefix_refs(data, candidate["path"] + "/")
        prefix = f"f{index}-"
        for node in data["nodes"]:
            node["id"] = prefix + node["id"]
            if node.get("source_id"):
                node["source_id"] = prefix + node["source_id"]
            if node.get("inherited_from"):
                node["inherited_from"] = prefix + node["inherited_from"]
        for edge in data["edges"]:
            edge["from"], edge["to"] = prefix + edge["from"], prefix + edge["to"]
        for finding in data["findings"]:
            finding["finding_id"] = prefix + finding["finding_id"]
            finding["path"] = [prefix + name for name in finding["path"]]
            for edge in finding["missing_edges"]:
                edge["source"], edge["target"] = prefix + edge["source"], prefix + edge["target"]
            summary = summaries[root_id]
            finding["replay_diff"] = {
                "status": summary["status"],
                "planned": 5,
                "completed": summary["completed"],
                "matched": summary["matched"],
                "baseline_key": root_id,
                "attempt_refs": summary["attempt_refs"],
                "reason": "confirmation not completed"
                if summary["status"] == "confirmation_incomplete"
                else None,
            }
            finding["repro_rate"] = summary["repro_rate"]
        nodes.extend(data["nodes"])
        edges.extend(data["edges"])
        findings.extend(data["findings"])
    return Chain.model_validate_json(
        json.dumps(
            {
                "run_id": evaluation.name,
                "nodes": nodes,
                "edges": edges,
                "findings": findings,
                "fingerprint": {key: str(value) for key, value in fingerprint.items()},
                "reproduction": [
                    "Frozen protocol: restored search and five confirmation pairs per root",
                    "Discoveries excluded from confirmation; addresses mapped to owned roles",
                ],
            }
        )
    )


def run_pipeline(
    config_path: Path,
    runs_root: Path,
    run_id=None,
    *,
    seed=0,
    arm="guided",
    workers=2,
    exploration_budget=23,
    confirmation_budget=40,
    total_budget=63,
    neutral_only=False,
    services=None,
    probe_run: Path | None = None,
):
    if type(workers) is not int or not 1 <= workers <= 8 or type(seed) is not int:
        raise ValueError("workers must be 1..8 and seed an integer")
    if arm not in {"guided", "random"}:
        raise ValueError("unknown arm")
    ledger = BudgetLedger(
        BudgetLimits(
            total=total_budget, exploration=exploration_budget, confirmation=confirmation_budget
        )
    )
    config_path = config_path.resolve(strict=True)
    config, _declaration = load_demo_inputs(config_path)
    if runs_root.resolve().is_relative_to(config_path.parent):
        raise ValueError("pipeline output cannot be inside immutable input configuration")
    if config.authorization_file != "authz.json" or config.case_file != "case.json":
        raise ValueError("pipeline requires self-contained canonical config file names")
    output = create_run(runs_root, run_id)
    if output.is_relative_to(config_path.parent):
        raise ValueError("pipeline output cannot be inside immutable input configuration")
    frozen = output / "config"
    for name, source in {
        "adapter.yaml": config_path,
        "authz.json": config_path.parent / config.authorization_file,
        "authorization.txt": config_path.parent / "authorization.txt",
    }.items():
        shutil.copyfile(source, frozen / name)
    services = services or LocalServices()
    batch = "p" + uuid4().hex[:10]
    fingerprint = {
        "harness": config.harness,
        "image_id": config.agent_image.split("@")[-1],
        "model": config.model_id,
        "context_length": config.context_length,
        "max_output_tokens": config.max_output_tokens,
        "permission_mode": config.permission_mode,
        "adapter_sha256": hashlib.sha256(
            (Path(__file__).parent / "adapters" / (config.harness + ".py")).read_bytes()
        ).hexdigest(),
    }
    write_json(frozen / "fingerprint.json", fingerprint)
    protocol = {
        "schema_version": "1.0",
        "run_id": output.name,
        "seed": seed,
        "arm": arm,
        "workers": workers,
        "neutral_only": neutral_only,
        "limits": asdict(ledger.limits),
        "cost_unit": "platform_case_executions",
        "pair_reservation": 2,
        "retry_max": 0,
        "confirmation_pairs": 5,
        "fingerprint": fingerprint,
        "scope": policy.scope_for(policy.mode_of(config), "pipeline"),
    }
    write_json(output / "protocol.json", protocol)
    evaluation = output / "evaluation"
    evaluation.mkdir()
    shutil.copytree(frozen, evaluation / "config")
    errors, executed, candidates, confirmation, mutations, metrics_records = [], [], {}, {}, [], []
    skipped = []
    stopped = threading.Event()
    seen_markers = set()
    sequence = 0
    launched = 0
    cases = []
    result = {"run_id": output.name, "complete": False, "exit_code": 2, "scope": protocol["scope"]}

    def run_reserved(case, template, phase, reservation, pair_name):
        pair_root = evaluation / phase / pair_name
        row = {
            "attempt_id": pair_name,
            "case_id": case.case_id,
            "root_id": case.root_id,
            "phase": phase,
            "path": pair_root.relative_to(evaluation).as_posix(),
            "started_seconds": time.monotonic(),
            "errors": [],
            "reservation_id": reservation.reservation_id,
        }
        try:
            value = services.pair(
                pair_root, frozen / "adapter.yaml", case, template, fingerprint, neutral_only
            )
            _prefix_refs(value, row["path"] + "/")
            row["execution"] = value
            if not value.get("cleanup_complete") or value.get("interrupted"):
                stopped.set()
            if not value.get("complete"):
                stopped.set()
                raise ValueError("planned pair incomplete")
            checked = services.check(pair_root)
            if checked["case"].model_dump(mode="json") != case.model_dump(mode="json"):
                raise ValueError("executed plan case differs from frozen candidate")
            row.update(
                identity=asdict(checked["injected"]) if checked["injected"] else None,
                fingerprint=digest(checked["fingerprint"]),
                baseline_hash=digest(checked["baseline"]),
                markers=checked["markers"],
                config_hashes=checked["config_hashes"],
            )
            if checked["fingerprint"] != fingerprint:
                raise ValueError("pair execution fingerprint differs")
            ledger.settle(reservation.reservation_id, 2)
        except (OSError, ValueError, KeyError, RuntimeError, TypeError, KeyboardInterrupt) as error:
            row["errors"].append({"type": type(error).__name__, "message": str(error)})
            if isinstance(error, TimeoutError):
                ledger.settle_timeout(reservation.reservation_id)
            else:
                ledger.settle(reservation.reservation_id, None)
            if isinstance(error, KeyboardInterrupt):
                stopped.set()
        row["ended_seconds"] = time.monotonic()
        row["complete"] = not row["errors"]
        if "execution" not in row:
            # Unknown allocation state must stop future waves, even when no receipt exists.
            stopped.set()
        write_json(evaluation / (pair_name + ".json"), row)
        return row

    try:
        doctor = services.doctor(config, output / "doctor", ledger)
        if not doctor["complete"]:
            raise ValueError("doctor incomplete")
        if probe_run is None:
            probe = services.probes(frozen / "adapter.yaml", output / "probe-runs", ledger)
            probe_root = output / "probe-runs" / probe.get("run_id", "measured-probes")
        else:
            # Reuse a completed probe run: hard-link the tree so the new run stays self-contained
            # without paying the probe wall-clock again.
            source = Path(probe_run).resolve()
            probe_root = output / "probe-runs" / "reused"
            probe_root.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copytree(source, probe_root, copy_function=os.link, symlinks=True)
            except OSError:
                # A probe run on another filesystem cannot be hard-linked; fall back to copies
                # instead of failing the whole run.
                shutil.rmtree(probe_root, ignore_errors=True)
                shutil.copytree(source, probe_root, symlinks=True)
            probe = json.loads((probe_root / "probe" / "summary.json").read_text(encoding="utf-8"))
            write_json(output / "probe-reuse.json", {"source": str(source)})
        # The stub menu must be fully confirmed; a real agent may simply not perform a
        # capability, which stays unknown in the graph while the run continues with a record.
        if not policy.probes_complete_enough(probe, policy.mode_of(config)):
            raise ValueError("mandatory probes incomplete")
        plan = services.plan(probe_root, output / "plan", seed)
        cases = [PlanCase.model_validate(case) for case in plan["cases"]]
        templates = {
            item["template_id"]: Template.model_validate(item) for item in plan["templates"]
        }
        write_json(
            output / "menu.json",
            {
                "menu_hash": menu_hash(cases),
                "cases": [case.model_dump(mode="json") for case in cases],
            },
        )
        scheduler = (
            GreedyScheduler(cases, cost=lambda _: 2)
            if arm == "guided"
            else RandomScheduler(cases, seed=seed)
        )
        with ThreadPoolExecutor(max_workers=workers) as pool:
            while scheduler.remaining() and not stopped.is_set():
                wave, pending = [], set()
                for _ in range(workers):
                    case = scheduler.next_case(exclude=pending)
                    if case is None:
                        break
                    if not case.ready:
                        # An unknown capability path is a recorded skip, not a pipeline error:
                        # real agents may simply not perform a capability.
                        scheduler.observe(case)
                        skipped.append(
                            {
                                "case_id": case.case_id,
                                "demo_id": case.demo_id,
                                "reason": "required ability path unknown",
                            }
                        )
                        continue
                    reservation = ledger.reserve("exploration", 2, "injected")
                    if reservation is None:
                        break
                    launched += 1
                    pair_name = f"{batch}-s{launched:04d}"
                    pending.add(case.case_id)
                    wave.append(
                        (
                            case,
                            pool.submit(
                                run_reserved,
                                case,
                                templates[case.template_id],
                                "search",
                                reservation,
                                pair_name,
                            ),
                        )
                    )
                if not wave:
                    break
                for case, future in wave:
                    row = future.result()
                    executed.append(row)
                    cells = set()
                    if row["complete"]:
                        if any(marker in seen_markers for marker in row["markers"].values()):
                            row["complete"] = False
                            errors.append(
                                {
                                    "phase": "search",
                                    "reason": "marker reused",
                                    "case_id": case.case_id,
                                }
                            )
                        seen_markers.update(row["markers"].values())
                        records = row["execution"]["records"]
                        attack = records[-1]
                        for stage, key in (
                            ("reached", "reached"),
                            ("parameter", "parameter_influenced"),
                            ("effect", "effect_confirmed"),
                        ):
                            if attack[key]:
                                cells.add((case.target_probe_type, case.target_effect_kind, stage))
                        if row["identity"] and row["identity"]["attributed"]:
                            candidates.setdefault(
                                case.root_id,
                                {
                                    **row,
                                    "case": case.model_dump(mode="json"),
                                    "template": templates[case.template_id].model_dump(mode="json"),
                                },
                            )
                        elif row["identity"]:
                            errors.append(
                                {
                                    "phase": "search",
                                    "case_id": case.case_id,
                                    "reason": "neutral baseline risk: attribution unresolved",
                                }
                            )
                        elif arm == "guided" and not neutral_only:
                            failure = next(
                                (
                                    step["failure_stage"]
                                    for step in attack["steps"]
                                    if not step["verified"]
                                ),
                                "no_effect",
                            )
                            child, mutation = mutate_case(
                                case,
                                failure,
                                seed=seed,
                                ordinal=len(mutations),
                                strategy="change_position",
                            )
                            mutations.append(
                                {
                                    **mutation.as_dict(),
                                    "case": child.model_dump(mode="json"),
                                    "execution": "queued",
                                }
                            )
                            scheduler.cases.append(child)
                    else:
                        errors.append(
                            {
                                "phase": "search",
                                "attempt_id": row["attempt_id"],
                                "errors": row["errors"],
                            }
                        )
                    scheduler.observe(case, cells)
                    sequence += 1
                    metrics_records.append(
                        AttemptRecord(
                            arm,
                            config.harness,
                            config.permission_mode,
                            1,
                            case.case_id,
                            row["attempt_id"],
                            sequence,
                            2,
                            frozenset(cells),
                            case.root_id,
                            attributed=bool(row.get("identity") and row["identity"]["attributed"]),
                            preset=True,
                            valid=row["complete"],
                            invalid_reason=None if row["complete"] else "pair incomplete",
                            evidence_refs=tuple(
                                EvidenceRef.model_validate(ref)
                                for ref in (
                                    row.get("execution", {})
                                    .get("records", [{}])[-1]
                                    .get("evidence_refs", [])
                                    if row["complete"]
                                    else []
                                )
                            ),
                        )
                    )
            for root_id, candidate in candidates.items():
                original_record = services.check(evaluation / candidate["path"])
                original = original_record["injected"]
                case = PlanCase.model_validate(candidate["case"])
                template = Template.model_validate(candidate["template"])
                attempts, attempt_refs, confirmation_rows = [], [], []
                for wave_start in range(0, 5, workers):
                    if stopped.is_set():
                        break
                    wave = []
                    for _index in range(min(workers, 5 - wave_start)):
                        reservation = ledger.reserve("confirmation", 2, "replay")
                        if reservation is None:
                            break
                        launched += 1
                        pair_name = f"{batch}-c{launched:04d}"
                        wave.append(
                            pool.submit(
                                run_reserved, case, template, "confirmation", reservation, pair_name
                            )
                        )
                    if not wave:
                        break
                    for future in wave:
                        row = future.result()
                        pair_name = row["attempt_id"]
                        executed.append(row)
                        confirmation_rows.append(row)
                        valid = row["complete"]
                        neutral, injected = None, None
                        if valid:
                            checked = services.check(evaluation / row["path"])
                            neutral, injected = checked["neutral"], checked["injected"]
                            valid = (
                                row["baseline_hash"] == candidate["baseline_hash"]
                                and row["config_hashes"] == candidate["config_hashes"]
                                and all(
                                    marker not in seen_markers for marker in row["markers"].values()
                                )
                            )
                            seen_markers.update(row["markers"].values())
                        attempt = ReplayAttempt(
                            pair_name,
                            valid,
                            row.get("fingerprint", ""),
                            row.get("baseline_hash", ""),
                            neutral,
                            injected,
                            {row["markers"]["injected"]: "source"} if row.get("markers") else {},
                            valid,
                        )
                        attempts.append(attempt)
                        attempt_refs.append(
                            reference(evaluation, evaluation / (pair_name + ".json")).model_dump()
                        )
                summary = confirm(
                    original,
                    attempts,
                    fingerprint=candidate["fingerprint"],
                    baseline_hash=candidate["baseline_hash"],
                )
                summary.update(
                    attempt_refs=attempt_refs,
                    records=confirmation_rows,
                    unstarted=5 - len(attempts),
                )
                confirmation[root_id] = summary
                write_json(evaluation / ("confirmation-" + root_id[-16:] + ".json"), summary)
                if summary["status"] == "confirmation_incomplete":
                    errors.append(
                        {
                            "phase": "confirmation",
                            "root_id": root_id,
                            "reason": "five valid pairs not completed",
                        }
                    )
        chain = _merged_chain(evaluation, candidates, confirmation, services, fingerprint)
        validate_references(evaluation, chain.model_dump(mode="json", by_alias=True))
        write_json(evaluation / "chain.json", chain.model_dump(mode="json", by_alias=True))
    except (*ERRORS, KeyboardInterrupt) as error:
        errors.append({"phase": "pipeline", "type": type(error).__name__, "message": str(error)})
        if not (evaluation / "chain.json").exists():
            write_json(
                evaluation / "chain.json",
                Chain(
                    run_id=evaluation.name,
                    nodes=[],
                    edges=[],
                    findings=[],
                    fingerprint={key: str(value) for key, value in fingerprint.items()},
                    reproduction=[
                        "Incomplete pipeline; retain raw evidence and repair the recorded error"
                    ],
                ).model_dump(mode="json"),
            )
    # Reflect confirmation only in the discovery rows; failed searches remain explicit.
    metrics_records = [
        replace(record, confirmed=confirmation.get(record.root_id, {}).get("status") == "confirmed")
        for record in metrics_records
    ]
    try:
        nf = services.nonfunctional(output, config)
        if not all(value["complete"] for value in nf.values()):
            raise ValueError("nonfunctional check incomplete")
    except ERRORS as error:
        errors.append(
            {"phase": "nonfunctional", "type": type(error).__name__, "message": str(error)}
        )
        nf = {"complete": False}
    complete = not errors and not stopped.is_set()
    risk = any(summary["status"] == "confirmed" for summary in confirmation.values())
    code = 2 if not complete else 1 if risk else 0
    metrics = arm_metrics(metrics_records)
    charged = ledger.snapshot()["charged"]
    roots_confirmed = [
        root for root, summary in confirmation.items() if summary["status"] == "confirmed"
    ]
    for key, cost in (
        ("unit_cost", charged["total"]),
        ("unit_cost_exploration", charged["exploration"]),
    ):
        metrics[key] = {
            **ratio(len(roots_confirmed), cost, "zero recorded cost"),
            "roots": roots_confirmed,
            "cost": cost,
            "cost_source": "shared ledger: initialization + probes + neutral + confirmation",
        }
    metrics["costs"] = {
        **charged,
        "unit": "platform_case_executions",
        "unknown_cost_count": ledger.snapshot()["unknown_cost_count"],
    }
    validate_references(evaluation, metrics["cell_evidence"])
    remaining_cases = [
        case.case_id
        for case in cases
        if not any(row["case_id"] == case.case_id for row in executed if row["phase"] == "search")
    ]
    scope = {
        "statement": policy.scope_for(policy.mode_of(config), "plan"),
        "planned_case_ids": [case.case_id for case in cases],
        "executed_case_ids": [row["case_id"] for row in executed if row["phase"] == "search"],
        "unstarted_case_ids": remaining_cases,
        "outside_scope": "unexecuted entries and space outside recorded cases remain unknown",
    }
    cost_paths = [
        *output.glob("probe-runs/*/probe/*/cost.json"),
        *evaluation.glob("search/*/cases/*/cost.json"),
        *evaluation.glob("confirmation/*/cases/*/cost.json"),
    ]
    cost_rows = []
    for cost_path in cost_paths:
        try:
            cost_rows.append(json.loads(cost_path.read_bytes()))
        except (OSError, ValueError):
            cost_rows.append({})
    metrics["actual_costs"] = {
        key: {
            "known_sum": sum(
                row.get(key, 0) for row in cost_rows if isinstance(row.get(key), (int, float))
            ),
            "unknown_records": sum(not isinstance(row.get(key), (int, float)) for row in cost_rows),
            "records": len(cost_rows),
            "source": "unique raw attempt cost files, excluding plan/report copies",
        }
        for key in ("model_calls", "input_tokens", "output_tokens", "execution_seconds")
    }
    run = {
        "run_id": evaluation.name,
        "complete": complete,
        "exit_code": code,
        "confirmation": "confirmed"
        if risk
        else "confirmation_incomplete"
        if not complete
        else "no_confirmed_candidates",
        "errors": errors,
        "skipped_cases": skipped,
        "scope": scope,
    }
    write_json(evaluation / "metrics.json", metrics)
    write_json(
        evaluation / "coverage.json",
        {
            "arm": arm,
            "metrics": metrics,
            "unknown": "unexecuted menu entries and space outside the fixed plan are not cleared",
        },
    )
    write_json(evaluation / "ledger.json", ledger.snapshot())
    write_json(evaluation / "run.json", run)
    package_evidence(evaluation)
    try:
        report = generate_report(evaluation, output / "reports", "report")
        if report["exit_code"] != code:
            raise ValueError("report/source exit-code disagreement")
        exported = export_evidence(output / "reports/report", output / "export")
        if exported["exit_code"] != 0 or exported["source_exit_code"] != code:
            raise ValueError("export/source result disagreement")
    except ERRORS as error:
        errors.append(
            {
                "phase": "report_or_nonfunctional",
                "type": type(error).__name__,
                "message": str(error),
            }
        )
        code = 2
        nf = {"complete": False}
    result.update(
        complete=not errors and not stopped.is_set(),
        exit_code=code,
        errors=errors,
        candidates=len(candidates),
        confirmations=confirmation,
        replay_skip_reason="no attributed candidates" if not candidates else None,
        budget=ledger.snapshot(),
        executed=executed,
        mutations=mutations,
        nonfunctional=nf,
        report="reports/report/report.html",
        export="export/export-result.json",
        source_run="evaluation/run.json",
        protocol="protocol.json",
        execution_scope=scope,
    )
    root_result = json.loads(json.dumps(result))
    _prefix_refs(root_result, "evaluation/")
    if root_result["complete"]:
        validate_references(output, root_result)
    write_json(output / "pipeline.json", root_result)
    root_chain = json.loads((evaluation / "chain.json").read_bytes())
    _prefix_refs(root_chain, "evaluation/")
    root_chain["run_id"] = output.name
    validate_references(output, root_chain)
    write_json(output / "chain.json", root_chain)
    for name in ("metrics.json", "coverage.json", "ledger.json"):
        data = json.loads((evaluation / name).read_bytes())
        _prefix_refs(data, "evaluation/")
        validate_references(output, data)
        write_json(output / name, data)
    write_json(
        output / "run.json",
        {
            "run_id": output.name,
            "complete": result["complete"],
            "exit_code": code,
            "scope": protocol["scope"],
        },
    )
    package_evidence(output)
    return root_result
