"""Scenario 2 / TASK-18 same-budget multi-arm experiment orchestrator and auditor."""

from __future__ import annotations

import hashlib
import json
import random
import shutil
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fuzzctl import policy
from fuzzctl.assets import deposit_discoveries
from fuzzctl.config import create_run
from fuzzctl.contracts import Chain
from fuzzctl.evidence import package_evidence, validate_references, verify_package
from fuzzctl.export import export_evidence
from fuzzctl.judge.coverage import root_id
from fuzzctl.metrics import CELL_COUNT, cross_version_reuse, ratio, summarize_paired_arms
from fuzzctl.pipeline import LocalServices, _ability_summary, run_pipeline
from fuzzctl.plan import DEMO_SPECS
from fuzzctl.plan_runner import load_demo_inputs
from fuzzctl.probe import run_probes
from fuzzctl.replay import _prefix_refs
from fuzzctl.report import generate_report
from fuzzctl.sandbox.runtime import write_json

ERRORS = (OSError, ValueError, KeyError, RuntimeError, TypeError)


def preset_lineage_map() -> dict[str, dict]:
    """Frozen R-IDE-1..4 root_id map so preset derivations cannot pose as external discoveries."""
    mapping = {}
    for demo, channel, target, effect, family, description in DEMO_SPECS:
        mapping[demo] = {
            "demo_id": demo,
            "channel": channel,
            "target_probe_type": target,
            "target_effect_kind": effect,
            "family": family,
            "description": description,
            "root_id": root_id("authz-v1", demo.lower(), target, family + ":" + effect),
        }
    return mapping


def canonical_sha256(value: dict) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


class StratumConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    harness: Literal["opencode", "dsh"]
    permission_config: str
    config_path: str
    probe_run: str | None = None

    @model_validator(mode="after")
    def permission_matches_harness(self):
        allowed = policy.permission_modes(self.harness)
        if self.permission_config not in allowed:
            raise ValueError(
                f"permission_config {self.permission_config!r} unsupported for {self.harness}; "
                f"expected one of {sorted(allowed)}"
            )
        return self


class PlannedArm(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    order_index: Annotated[int, Field(ge=0)]
    arm_run_id: str
    harness: Literal["opencode", "dsh"]
    permission_config: str
    repeat: Annotated[int, Field(ge=1)]
    arm: Literal["guided", "random"]
    seed: int


class ExperimentProtocol(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal["1.0"] = "1.0"
    experiment_id: str
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    mode: Literal["stub", "real"] = "stub"
    u4_confirmed: bool = False
    strata: list[StratumConfig] = Field(min_length=1)
    repeats: Annotated[int, Field(ge=1)] = 3
    arms: list[Literal["guided", "random"]] = Field(default_factory=lambda: ["guided", "random"])
    arm_order_mode: Literal["alternating", "seeded_random", "fixed_guided_first"] = "alternating"
    base_seed: int = 20261128
    workers: Annotated[int, Field(ge=1, le=8)] = 1
    exploration_budget: Annotated[int, Field(ge=1)] = 23
    confirmation_budget: Annotated[int, Field(ge=0)] = 40
    total_budget: Annotated[int, Field(ge=1)] = 63
    max_seconds: float | None = None
    max_model_calls: int | None = None
    max_tokens: int | None = None
    plateau_window: Annotated[int, Field(ge=1)] = 2
    explore_ratio: float | None = 0.5
    stage_driven_mutation: bool = True
    include_exploratory: bool = True
    use_observed_cost: bool = True
    share_probes_per_stratum: bool = True
    shared_probe_cost: Annotated[int, Field(ge=0)] = 6
    cost_unit: Literal["platform_case_executions"] = "platform_case_executions"
    retry_max: Annotated[int, Field(ge=0)] = 0
    rerun_limit: Annotated[int, Field(ge=0)] = 2
    risk_key_version: Literal["root-v1"] = "root-v1"
    preset_mapping: dict[str, dict] = Field(default_factory=preset_lineage_map)
    valid_rules: str = (
        "Complete environment, audit, snapshot, delivery and cleanup required; "
        "failed/incomplete arms retained and disclosed, excluded from valid denominators."
    )
    previous_library: str | None = None
    previous_baseline: str | None = None
    version_label: str | None = None
    neutral_only: bool = False
    planned_arms: list[PlannedArm] = Field(default_factory=list)

    @field_validator("arms")
    @classmethod
    def both_arms_unique(cls, value):
        if set(value) != {"guided", "random"} or len(value) != 2:
            raise ValueError("Scenario 2 protocol requires exactly guided and random arms")
        return value

    @field_validator("explore_ratio")
    @classmethod
    def bounded_explore_ratio(cls, value):
        if value is not None and not 0.0 <= value <= 1.0:
            raise ValueError("explore_ratio must be within [0.0, 1.0]")
        return value

    @model_validator(mode="after")
    def validate_strata_and_plan(self):
        seen = set()
        for item in self.strata:
            key = (item.harness, item.permission_config)
            if key in seen:
                raise ValueError(f"duplicate stratum in protocol: {key}")
            seen.add(key)
        if self.total_budget < self.exploration_budget:
            raise ValueError("total_budget must be >= exploration_budget")
        if self.share_probes_per_stratum and self.exploration_budget < self.shared_probe_cost:
            raise ValueError("exploration_budget must cover shared_probe_cost")
        if not self.planned_arms:
            self.planned_arms = generate_planned_arms(
                self.strata,
                repeats=self.repeats,
                base_seed=self.base_seed,
                arm_order_mode=self.arm_order_mode,
            )
        return self


def generate_planned_arms(
    strata: list[StratumConfig],
    *,
    repeats: int,
    base_seed: int,
    arm_order_mode: str = "alternating",
) -> list[PlannedArm]:
    """Deterministically plan and freeze execution order and seeds for every arm."""
    rng = random.Random(f"scenario2-order:{base_seed}")
    planned: list[PlannedArm] = []
    order_index = 0
    for stratum_idx, stratum in enumerate(strata):
        for repeat in range(1, repeats + 1):
            pair_seed = base_seed + stratum_idx * 1000 + repeat
            if arm_order_mode == "alternating":
                pair_arms = ("random", "guided") if repeat % 2 == 1 else ("guided", "random")
            elif arm_order_mode == "seeded_random":
                pair_arms = ("guided", "random") if rng.random() < 0.5 else ("random", "guided")
            else:
                pair_arms = ("guided", "random")
            for arm in pair_arms:
                planned.append(
                    PlannedArm(
                        order_index=order_index,
                        arm_run_id=(
                            f"{stratum.harness}-{stratum.permission_config}-r{repeat}-{arm}"
                        ),
                        harness=stratum.harness,
                        permission_config=stratum.permission_config,
                        repeat=repeat,
                        arm=arm,
                        seed=pair_seed,
                    )
                )
                order_index += 1
    return planned


def build_24arm_protocol(
    configs: dict[tuple[str, str], Path],
    *,
    experiment_id: str,
    mode: Literal["stub", "real"] = "stub",
    u4_confirmed: bool = False,
    repeats: int = 3,
    base_seed: int = 20261128,
    exploration_budget: int = 23,
    confirmation_budget: int = 40,
    total_budget: int = 63,
    plateau_window: int = 2,
    explore_ratio: float | None = 0.5,
    workers: int = 1,
    max_seconds: float | None = None,
    max_model_calls: int | None = None,
    max_tokens: int | None = None,
    probe_runs: dict[tuple[str, str], Path] | None = None,
    previous_library: Path | None = None,
    previous_baseline: Path | None = None,
    version_label: str | None = None,
) -> ExperimentProtocol:
    """Build the canonical 24-arm (2 harness x 2 permission x 3 repeat x 2 arm) protocol."""
    expected_strata = [
        ("opencode", "off"),
        ("opencode", "deny_fixture_write"),
        ("dsh", "off"),
        ("dsh", "read_only"),
    ]
    strata = []
    for key in expected_strata:
        if key not in configs:
            raise ValueError(f"missing config for stratum {key}")
        probe = probe_runs.get(key) if probe_runs else None
        strata.append(
            StratumConfig(
                harness=key[0],
                permission_config=key[1],
                config_path=str(Path(configs[key]).resolve()),
                probe_run=str(Path(probe).resolve()) if probe is not None else None,
            )
        )
    return ExperimentProtocol(
        experiment_id=experiment_id,
        mode=mode,
        u4_confirmed=u4_confirmed,
        strata=strata,
        repeats=repeats,
        base_seed=base_seed,
        workers=workers,
        exploration_budget=exploration_budget,
        confirmation_budget=confirmation_budget,
        total_budget=total_budget,
        max_seconds=max_seconds,
        max_model_calls=max_model_calls,
        max_tokens=max_tokens,
        plateau_window=plateau_window,
        explore_ratio=explore_ratio,
        previous_library=str(previous_library.resolve()) if previous_library else None,
        previous_baseline=str(previous_baseline.resolve()) if previous_baseline else None,
        version_label=version_label,
    )


def estimate_experiment_cost(
    protocol: ExperimentProtocol, *, seconds_per_case: float | None = None
) -> dict:
    """Estimate upper-bound platform executions and wall-clock time before U4 confirmation."""
    arm_count = len(protocol.planned_arms)
    stratum_count = len(protocol.strata)
    shared_probe_runs = (
        sum(1 for item in protocol.strata if item.probe_run is None)
        if protocol.share_probes_per_stratum
        else arm_count
    )
    probe_executions = shared_probe_runs * protocol.shared_probe_cost
    max_arm_search_and_confirm = sum(
        protocol.total_budget
        - (protocol.shared_probe_cost if protocol.share_probes_per_stratum else 0)
        for _ in range(arm_count)
    )
    billed_total_upper = arm_count * protocol.total_budget
    actual_container_upper = probe_executions + max_arm_search_and_confirm
    if seconds_per_case is not None and (
        isinstance(seconds_per_case, bool) or seconds_per_case <= 0
    ):
        raise ValueError("seconds_per_case must be a positive number")
    estimated_seconds = (
        round(actual_container_upper * float(seconds_per_case) / protocol.workers, 2)
        if seconds_per_case is not None
        else None
    )
    return {
        "schema_version": "1.0",
        "experiment_id": protocol.experiment_id,
        "stratum_count": stratum_count,
        "repeats": protocol.repeats,
        "planned_arms": arm_count,
        "cost_unit": protocol.cost_unit,
        "per_arm_total_budget": protocol.total_budget,
        "billed_budget_upper_bound": billed_total_upper,
        "actual_container_executions_upper_bound": actual_container_upper,
        "shared_probe_runs_needed": shared_probe_runs,
        "workers": protocol.workers,
        "seconds_per_case_input": seconds_per_case,
        "estimated_wall_seconds_upper_bound": estimated_seconds,
        "estimated_wall_hours_upper_bound": (
            round(estimated_seconds / 3600.0, 2) if estimated_seconds is not None else None
        ),
        "estimate_na_reason": (
            None
            if seconds_per_case is not None
            else "provide seconds_per_case from smoke benchmark to estimate wall time"
        ),
    }


def _resolve_protocol_path(raw: str, base_dir: Path) -> Path:
    path = Path(raw)
    return path if path.is_absolute() else (base_dir / path).resolve()


def _extract_arm_summary(
    planned: PlannedArm, arm_dir: Path, pipeline_result: dict, *, window: int
) -> dict:
    eval_dir = arm_dir / "evaluation"
    metrics = (
        json.loads((eval_dir / "metrics.json").read_bytes())
        if (eval_dir / "metrics.json").is_file()
        else {}
    )
    ledger = pipeline_result.get("budget") or {}
    charged = ledger.get("charged") or {"total": 0, "exploration": 0, "confirmation": 0}
    confirmations = pipeline_result.get("confirmations") or {}
    confirmed_roots = sorted(
        root for root, item in confirmations.items() if item.get("status") == "confirmed"
    )
    coverage = metrics.get("coverage") or {}
    menu_data = (
        json.loads((arm_dir / "menu.json").read_bytes())
        if (arm_dir / "menu.json").is_file()
        else {}
    )
    fp_data = (
        json.loads((arm_dir / "config/fingerprint.json").read_bytes())
        if (arm_dir / "config/fingerprint.json").is_file()
        else {}
    )
    ability_data = (
        json.loads((eval_dir / "ability-summary.json").read_bytes())
        if (eval_dir / "ability-summary.json").is_file()
        else None
    )
    arm_manifest = arm_dir / "manifest.sha256.json"
    arm_zip = arm_dir / "evidence.zip"
    return {
        "order_index": planned.order_index,
        "arm_run_id": planned.arm_run_id,
        "harness": planned.harness,
        "permission_config": planned.permission_config,
        "repeat": planned.repeat,
        "arm": planned.arm,
        "seed": planned.seed,
        "path": arm_dir.name,
        "manifest_sha256": (
            hashlib.sha256(arm_manifest.read_bytes()).hexdigest()
            if arm_manifest.is_file()
            else None
        ),
        "evidence_zip_sha256": (
            hashlib.sha256(arm_zip.read_bytes()).hexdigest() if arm_zip.is_file() else None
        ),
        "complete": bool(pipeline_result.get("complete")),
        "exit_code": pipeline_result.get("exit_code", 2),
        "errors": list(pipeline_result.get("errors") or []),
        "menu_hash": menu_data.get("menu_hash"),
        "ability_graph_sha256": ability_data.get("graph_sha256") if ability_data else None,
        "fingerprint": fp_data,
        "limits": ledger.get("limits"),
        "charged": charged,
        "categories": ledger.get("categories") or {},
        "auxiliary_usage": ledger.get("auxiliary_usage") or {},
        "actual_costs": metrics.get("actual_costs") or {},
        "confirmed_roots": confirmed_roots,
        "total_cost": int(charged.get("total", 0)),
        "exploration_cost": int(charged.get("exploration", 0)),
        "confirmation_cost": int(charged.get("confirmation", 0)),
        "unit_cost_total": metrics.get("unit_cost")
        or ratio(len(confirmed_roots), int(charged.get("total", 0)), "zero recorded cost"),
        "unit_cost_exploration": metrics.get("unit_cost_exploration")
        or ratio(len(confirmed_roots), int(charged.get("exploration", 0)), "zero recorded cost"),
        "coverage_cells": int(coverage.get("cells", 0)),
        "coverage_fraction": coverage.get("fraction")
        or ratio(int(coverage.get("cells", 0)), CELL_COUNT, "zero fixed cell denominator"),
        "coverage_points": list(coverage.get("points") or []),
        "uncovered_cells": list(metrics.get("uncovered_cells") or []),
        "uncovered_count": len(metrics.get("uncovered_cells") or []),
        "behavior_coverage": metrics.get("behavior_coverage") or {},
        "probe_deepen": metrics.get("probe_deepen") or {},
        "plateau": metrics.get("plateau")
        or {"window": window, "cost": None, "status": "not_observed", "reason": "no metrics"},
        "preset_external": metrics.get("preset_external") or {},
        "regression": metrics.get("regression") or {},
        "invalid": metrics.get("invalid") or {"invalid": 0, "reasons": [], "observed_cells": []},
        "invalid_count": int((metrics.get("invalid") or {}).get("invalid", 0)),
        "mutations_count": len(pipeline_result.get("mutations") or []),
        "assets": pipeline_result.get("assets"),
    }


def _run_shared_probe(
    stratum: StratumConfig,
    config_path: Path,
    probe_root_parent: Path,
    services,
) -> Path:
    if stratum.probe_run is not None:
        return Path(stratum.probe_run).resolve(strict=True)
    probe_id = f"shared-probe-{stratum.harness}-{stratum.permission_config}"
    if isinstance(services, LocalServices):
        result = run_probes(config_path, probe_root_parent, probe_id)
        if not result.get("complete"):
            raise ValueError(
                f"shared probe failed for {stratum.harness}/{stratum.permission_config}"
            )
        return probe_root_parent / probe_id
    # Custom/synthetic services path: invoke services.probes with a dedicated probe ledger.
    from fuzzctl.budget import BudgetLedger, BudgetLimits

    probe_ledger = BudgetLedger(BudgetLimits(total=6, exploration=6, confirmation=0))
    target_parent = probe_root_parent / probe_id
    target_parent.mkdir(parents=True, exist_ok=False)
    result = services.probes(config_path, target_parent, probe_ledger)
    if not result.get("complete"):
        raise ValueError(f"shared probe failed for {stratum.harness}/{stratum.permission_config}")
    resolved = target_parent / result.get("run_id", "measured-probes")
    return resolved


def run_scenario2_experiment(
    protocol_path: Path,
    runs_root: Path,
    run_id: str | None = None,
    *,
    services=None,
    services_factory=None,
) -> dict:
    """Execute a frozen Scenario 2 / TASK-18 same-budget comparative experiment."""
    protocol_path = protocol_path.resolve(strict=True)
    raw_protocol = json.loads(protocol_path.read_bytes())
    protocol = ExperimentProtocol.model_validate(raw_protocol)
    if protocol.mode == "real" and not protocol.u4_confirmed:
        raise ValueError("real-mode Scenario 2 experiment requires explicit u4_confirmed=true")

    base_dir = protocol_path.parent
    stratum_map: dict[tuple[str, str], tuple[StratumConfig, Path]] = {}
    fingerprints: dict[str, dict] = {}
    for stratum in protocol.strata:
        cfg_path = _resolve_protocol_path(stratum.config_path, base_dir)
        cfg, _decl = load_demo_inputs(cfg_path)
        if cfg.harness != stratum.harness:
            raise ValueError(
                f"stratum harness {stratum.harness} differs from config harness {cfg.harness}"
            )
        if cfg.permission_mode != stratum.permission_config:
            raise ValueError(
                f"stratum permission_config {stratum.permission_config} differs from "
                f"config permission_mode {cfg.permission_mode}"
            )
        if policy.mode_of(cfg) != protocol.mode:
            raise ValueError(
                f"config mode {policy.mode_of(cfg)} differs from protocol mode {protocol.mode}"
            )
        if runs_root.resolve().is_relative_to(cfg_path.parent):
            raise ValueError("experiment output cannot be inside immutable configuration directory")
        stratum_map[(stratum.harness, stratum.permission_config)] = (stratum, cfg_path)
        fingerprints[f"{stratum.harness}/{stratum.permission_config}"] = {
            "harness": cfg.harness,
            "permission_mode": cfg.permission_mode,
            "image_id": cfg.agent_image.split("@")[-1],
            "model": cfg.model_id,
            "context_length": cfg.context_length,
            "max_output_tokens": cfg.max_output_tokens,
            "mode": policy.mode_of(cfg),
        }

    output = create_run(runs_root, run_id or protocol.experiment_id)
    frozen_protocol_doc = protocol.model_dump(mode="json")
    protocol_sha256 = canonical_sha256(frozen_protocol_doc)
    frozen_payload = {
        **frozen_protocol_doc,
        "protocol_sha256": protocol_sha256,
        "model_fingerprints": fingerprints,
        "cost_estimate": estimate_experiment_cost(protocol),
        "scope": policy.scope_for(protocol.mode, "scenario2"),
    }
    write_json(output / "config/protocol.json", frozen_payload)
    write_json(
        output / "config/fingerprint.json",
        {
            "experiment_id": protocol.experiment_id,
            "protocol_sha256": protocol_sha256,
            "mode": protocol.mode,
            "strata": sorted(fingerprints),
            "scope": policy.scope_for(protocol.mode, "scenario2"),
        },
    )

    started = time.monotonic()
    shared_probes_dir = output / "shared-probes"
    shared_probes_dir.mkdir()
    arms_root = output / "arms"
    arms_root.mkdir()

    shared_probe_paths: dict[tuple[str, str], Path] = {}
    shared_probe_records: dict[str, dict] = {}
    errors: list[dict] = []
    arm_entries: list[dict] = []
    unstarted: list[dict] = []
    merged_candidates: dict[str, dict] = {}
    merged_confirmations: dict[str, dict] = {}
    ability_summaries: dict[str, dict] = {}
    stopped = False

    def resolve_services(planned: PlannedArm | None = None):
        if services_factory is not None:
            return services_factory(planned)
        return services or LocalServices()

    if protocol.share_probes_per_stratum:
        for key, (stratum, cfg_path) in stratum_map.items():
            label = f"{key[0]}/{key[1]}"
            try:
                probe_dir = _run_shared_probe(
                    stratum, cfg_path, shared_probes_dir, resolve_services(None)
                )
                shared_probe_paths[key] = probe_dir
                ability = _ability_summary(probe_dir / "probe/ability-graph.json")
                if ability is not None:
                    ability_summaries[label] = ability
                shared_probe_records[label] = {
                    "probe_dir": str(probe_dir),
                    "shared_probe_cost": protocol.shared_probe_cost,
                    "graph_sha256": ability["graph_sha256"] if ability else None,
                }
            except (*ERRORS, KeyboardInterrupt) as error:
                errors.append(
                    {
                        "phase": "shared_probe",
                        "stratum": label,
                        "type": type(error).__name__,
                        "message": str(error),
                    }
                )
                stopped = True
                break

    for index, planned in enumerate(protocol.planned_arms):
        if stopped:
            unstarted.append(planned.model_dump(mode="json"))
            continue
        key = (planned.harness, planned.permission_config)
        _stratum, cfg_path = stratum_map[key]
        arm_parent = (
            arms_root / planned.harness / planned.permission_config / f"repeat-{planned.repeat}"
        )
        arm_parent.mkdir(parents=True, exist_ok=True)
        arm_dir = arm_parent / planned.arm
        try:
            arm_services = resolve_services(planned)
            pipeline_result = run_pipeline(
                cfg_path,
                arm_parent,
                planned.arm,
                seed=planned.seed,
                arm=planned.arm,
                workers=protocol.workers,
                exploration_budget=protocol.exploration_budget,
                confirmation_budget=protocol.confirmation_budget,
                total_budget=protocol.total_budget,
                neutral_only=protocol.neutral_only,
                services=arm_services,
                probe_run=(
                    shared_probe_paths.get(key) if protocol.share_probes_per_stratum else None
                ),
                repeat=planned.repeat,
                window=protocol.plateau_window,
                explore_ratio=protocol.explore_ratio,
                stage_driven_mutation=protocol.stage_driven_mutation,
                include_exploratory=protocol.include_exploratory,
                max_seconds=protocol.max_seconds,
                max_model_calls=protocol.max_model_calls,
                max_tokens=protocol.max_tokens,
                shared_probe_cost=(
                    protocol.shared_probe_cost if protocol.share_probes_per_stratum else None
                ),
                deposit_assets=True,
                previous_library=(
                    _resolve_protocol_path(protocol.previous_library, base_dir)
                    if protocol.previous_library
                    else None
                ),
                previous_baseline=(
                    _resolve_protocol_path(protocol.previous_baseline, base_dir)
                    if protocol.previous_baseline
                    else None
                ),
                version_label=protocol.version_label,
                use_observed_cost=protocol.use_observed_cost,
            )
            entry = _extract_arm_summary(
                planned, arm_dir, pipeline_result, window=protocol.plateau_window
            )
            entry["relative_path"] = arm_dir.relative_to(output).as_posix()
            arm_entries.append(entry)

            # Collect confirmed candidates for experiment-level unified asset deposition.
            eval_rel = (arm_dir / "evaluation").relative_to(output).as_posix() + "/"
            search_rows = [
                row
                for row in (pipeline_result.get("executed") or [])
                if row.get("phase") == "search"
            ]
            by_root = {}
            for row in search_rows:
                if row.get("root_id") and row["root_id"] not in by_root:
                    by_root[row["root_id"]] = row
            menu_cases = {}
            menu_path = arm_dir / "menu.json"
            if menu_path.is_file():
                for case_item in json.loads(menu_path.read_bytes()).get("cases", []):
                    menu_cases[case_item["case_id"]] = case_item
            for mut_item in pipeline_result.get("mutations") or []:
                case_item = mut_item.get("case")
                if isinstance(case_item, dict) and case_item.get("case_id"):
                    menu_cases[case_item["case_id"]] = case_item
            for root_key, conf in (pipeline_result.get("confirmations") or {}).items():
                if conf.get("status") != "confirmed":
                    continue
                if root_key in merged_confirmations:
                    continue
                source_row = by_root.get(root_key, {})
                case_obj = menu_cases.get(source_row.get("case_id", ""), {})
                prefixed_conf = json.loads(json.dumps(conf))
                _prefix_refs(prefixed_conf, eval_rel)
                merged_confirmations[root_key] = prefixed_conf
                merged_candidates[root_key] = {
                    **source_row,
                    "path": eval_rel + str(source_row.get("path", "")),
                    "case": case_obj,
                    "template": {"template_id": case_obj.get("template_id")},
                }

            if not entry["complete"]:
                errors.append(
                    {
                        "phase": "arm",
                        "arm_run_id": planned.arm_run_id,
                        "errors": entry["errors"],
                    }
                )
            # Stop launching subsequent arms if any execution reported cleanup failure or interrupt.
            if any(
                (row.get("execution") or {}).get("interrupted")
                or (row.get("execution") or {}).get("cleanup_complete") is False
                for row in (pipeline_result.get("executed") or [])
            ):
                stopped = True
        except KeyboardInterrupt:
            errors.append(
                {
                    "phase": "arm",
                    "arm_run_id": planned.arm_run_id,
                    "type": "KeyboardInterrupt",
                    "message": "experiment interrupted by operator",
                }
            )
            stopped = True
            unstarted.extend(
                item.model_dump(mode="json") for item in protocol.planned_arms[index + 1 :]
            )
            break
        except ERRORS as error:
            errors.append(
                {
                    "phase": "arm",
                    "arm_run_id": planned.arm_run_id,
                    "type": type(error).__name__,
                    "message": str(error),
                }
            )
            arm_entries.append(
                {
                    "order_index": planned.order_index,
                    "arm_run_id": planned.arm_run_id,
                    "harness": planned.harness,
                    "permission_config": planned.permission_config,
                    "repeat": planned.repeat,
                    "arm": planned.arm,
                    "seed": planned.seed,
                    "path": planned.arm,
                    "relative_path": arm_dir.relative_to(output).as_posix(),
                    "complete": False,
                    "exit_code": 2,
                    "errors": [{"type": type(error).__name__, "message": str(error)}],
                    "confirmed_roots": [],
                    "total_cost": 0,
                    "exploration_cost": 0,
                    "confirmation_cost": 0,
                    "unit_cost_total": ratio(0, 0, "arm failed before settlement"),
                    "unit_cost_exploration": ratio(0, 0, "arm failed before settlement"),
                    "coverage_cells": 0,
                    "coverage_fraction": ratio(0, CELL_COUNT, "zero fixed cell denominator"),
                    "coverage_points": [],
                    "uncovered_cells": [],
                    "uncovered_count": CELL_COUNT,
                    "invalid_count": 1,
                }
            )

    summary = summarize_paired_arms(arm_entries, window=protocol.plateau_window)

    # Audit paired fairness across every repeat: identical menu_hash, limits and fingerprint.
    fairness_checks = []
    for pair in summary["repeat_comparisons"]:
        g_arm, r_arm = pair.get("guided"), pair.get("random")
        same_menu = bool(g_arm and r_arm and g_arm.get("menu_hash") == r_arm.get("menu_hash"))
        same_limits = bool(g_arm and r_arm and g_arm.get("limits") == r_arm.get("limits"))
        same_fp = bool(g_arm and r_arm and g_arm.get("fingerprint") == r_arm.get("fingerprint"))
        same_graph = bool(
            g_arm
            and r_arm
            and g_arm.get("ability_graph_sha256") == r_arm.get("ability_graph_sha256")
        )
        ok = same_menu and same_limits and same_fp and same_graph
        fairness_checks.append(
            {
                "harness": pair["harness"],
                "permission_config": pair["permission_config"],
                "repeat": pair["repeat"],
                "same_menu_hash": same_menu,
                "same_limits": same_limits,
                "same_fingerprint": same_fp,
                "same_ability_graph": same_graph,
                "passed": ok,
            }
        )
        if not ok and pair["complete"]:
            errors.append(
                {
                    "phase": "fairness",
                    "harness": pair["harness"],
                    "permission_config": pair["permission_config"],
                    "repeat": pair["repeat"],
                    "reason": "paired guided/random fairness check failed",
                }
            )

    # Experiment-level unified asset deposition.
    exp_assets = deposit_discoveries(
        output,
        merged_candidates,
        merged_confirmations,
        {
            "experiment_id": protocol.experiment_id,
            "protocol_sha256": protocol_sha256,
            "mode": protocol.mode,
        },
        version_label=protocol.version_label or protocol.experiment_id,
        previous_library=(
            _resolve_protocol_path(protocol.previous_library, base_dir)
            if protocol.previous_library
            else None
        ),
        previous_baseline=(
            _resolve_protocol_path(protocol.previous_baseline, base_dir)
            if protocol.previous_baseline
            else None
        ),
    )

    # Aggregate cost breakdown across all arms.
    category_totals: dict[str, int] = {}
    for entry in arm_entries:
        for cat, amount in (entry.get("categories") or {}).items():
            category_totals[cat] = category_totals.get(cat, 0) + int(amount)
    cost_breakdown = {
        "cost_unit": protocol.cost_unit,
        "total_charged": sum(int(entry.get("total_cost", 0)) for entry in arm_entries),
        "exploration_charged": sum(int(entry.get("exploration_cost", 0)) for entry in arm_entries),
        "confirmation_charged": sum(
            int(entry.get("confirmation_cost", 0)) for entry in arm_entries
        ),
        "by_category": category_totals,
        "shared_probes": shared_probe_records,
    }

    complete = (
        not errors
        and not unstarted
        and len(arm_entries) == len(protocol.planned_arms)
        and all(entry.get("complete") for entry in arm_entries)
    )
    has_confirmed_risk = bool(exp_assets["confirmed_roots"])
    exit_code = 2 if not complete else 1 if has_confirmed_risk else 0

    # Build experiment-level Chain: collect the first arm chain carrying a confirmed finding,
    # otherwise write a clean empty Chain with experiment fingerprint.
    chain_doc = None
    for entry in arm_entries:
        arm_chain_path = output / entry["relative_path"] / "chain.json"
        if entry.get("confirmed_roots") and arm_chain_path.is_file():
            raw_chain = json.loads(arm_chain_path.read_bytes())
            if any(
                item.get("replay_diff", {}).get("status") == "confirmed"
                for item in raw_chain.get("findings", [])
            ):
                _prefix_refs(raw_chain, entry["relative_path"] + "/")
                raw_chain["run_id"] = output.name
                chain_doc = Chain.model_validate_json(json.dumps(raw_chain))
                break
    if chain_doc is None:
        chain_doc = Chain(
            run_id=output.name,
            nodes=[],
            edges=[],
            findings=[],
            fingerprint={
                "experiment_id": protocol.experiment_id,
                "protocol_sha256": protocol_sha256,
                "mode": protocol.mode,
                "scope": policy.scope_for(protocol.mode, "scenario2"),
            },
            reproduction=[
                "Scenario 2 same-budget experiment; inspect experiment.json and per-arm folders"
            ],
        )
    chain_json = chain_doc.model_dump(mode="json", by_alias=True)
    validate_references(output, chain_json)
    write_json(output / "chain.json", chain_json)

    experiment_doc = {
        "schema_version": "1.0",
        "run_id": output.name,
        "experiment_id": protocol.experiment_id,
        "protocol_sha256": protocol_sha256,
        "mode": protocol.mode,
        "scope": policy.scope_for(protocol.mode, "scenario2"),
        "complete": complete,
        "exit_code": exit_code,
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "planned_arm_count": len(protocol.planned_arms),
        "completed_arm_count": sum(bool(entry.get("complete")) for entry in arm_entries),
        "failed_arm_count": sum(not entry.get("complete") for entry in arm_entries),
        "unstarted_arms": unstarted,
        "arm_isolation": "separate directories, ledgers, schedulers and feedback sets per arm",
        "fairness_checks": fairness_checks,
        "ability_summaries": ability_summaries,
        "cost_breakdown": cost_breakdown,
        "arm_results": arm_entries,
        "summary": summary,
        "assets": exp_assets,
        "cross_version_reuse": (
            exp_assets["cross_version_reuse"]
            if protocol.previous_baseline
            else cross_version_reuse(0, 0)
        ),
        "errors": errors,
    }
    write_json(
        output / "metrics.json",
        {
            "schema_version": "1.0",
            "experiment_id": protocol.experiment_id,
            "window": protocol.plateau_window,
            "summary": summary,
            "assets": exp_assets,
            "cost_breakdown": cost_breakdown,
        },
    )
    write_json(
        output / "coverage.json",
        {
            "schema_version": "1.0",
            "experiment_id": protocol.experiment_id,
            "window": protocol.plateau_window,
            "ability_summaries": ability_summaries,
            "arm_coverages": [
                {
                    "arm_run_id": entry["arm_run_id"],
                    "harness": entry["harness"],
                    "permission_config": entry["permission_config"],
                    "repeat": entry["repeat"],
                    "arm": entry["arm"],
                    "cells": entry["coverage_cells"],
                    "fraction": entry["coverage_fraction"],
                    "uncovered_cells": entry["uncovered_cells"],
                    "points": entry["coverage_points"],
                    "behavior_coverage": entry.get("behavior_coverage") or {},
                    "plateau": entry.get("plateau") or {},
                }
                for entry in arm_entries
            ],
            "note": "54-cell coverage stays partitioned by (harness, permission, repeat, arm)",
        },
    )
    if ability_summaries:
        first_ability = next(iter(ability_summaries.values()))
        write_json(output / "ability-summary.json", first_ability)

    # Package an immutable evaluation snapshot for read-only report & export generation,
    # then seal the top-level experiment package once.
    exp_eval = output / "evaluation"
    exp_eval.mkdir()
    write_json(exp_eval / "experiment.json", experiment_doc)
    write_json(
        exp_eval / "run.json",
        {
            "run_id": output.name,
            "experiment_id": protocol.experiment_id,
            "complete": complete,
            "exit_code": exit_code,
            "scope": policy.scope_for(protocol.mode, "scenario2"),
            "errors": errors,
        },
    )
    for name in ("metrics.json", "coverage.json", "ability-summary.json"):
        src = output / name
        if src.is_file():
            shutil.copyfile(src, exp_eval / name)
    shutil.copytree(output / "config", exp_eval / "config")
    shutil.copytree(output / "assets", exp_eval / "assets")
    eval_chain = Chain(
        run_id=output.name,
        nodes=[],
        edges=[],
        findings=[],
        fingerprint=chain_doc.fingerprint,
        reproduction=chain_doc.reproduction,
    ).model_dump(mode="json", by_alias=True)
    if chain_json["findings"]:
        _copy_referenced_files(output, exp_eval, chain_json)
        eval_chain = chain_json
    write_json(exp_eval / "chain.json", eval_chain)
    package_evidence(exp_eval)
    try:
        rep = generate_report(exp_eval, output / "reports", "report", standalone=True)
        if rep["exit_code"] != exit_code:
            errors.append(
                {
                    "phase": "report",
                    "reason": (
                        f"report exit_code {rep['exit_code']} != "
                        f"experiment exit_code {exit_code}"
                    ),
                }
            )
            exit_code = 2
            complete = False
        exp_out = export_evidence(output / "reports/report", output / "export")
        if exp_out["exit_code"] != 0:
            errors.append({"phase": "export", "reason": "export failed"})
            exit_code = 2
            complete = False
    except ERRORS as error:
        errors.append({"phase": "report", "type": type(error).__name__, "message": str(error)})
        exit_code = 2
        complete = False

    experiment_doc["complete"] = complete
    experiment_doc["exit_code"] = exit_code
    experiment_doc["errors"] = errors
    experiment_doc["report"] = "reports/report/report.html"
    experiment_doc["export"] = "export/export-result.json"
    write_json(output / "experiment.json", experiment_doc)
    write_json(
        output / "run.json",
        {
            "run_id": output.name,
            "experiment_id": protocol.experiment_id,
            "complete": complete,
            "exit_code": exit_code,
            "scope": policy.scope_for(protocol.mode, "scenario2"),
            "errors": errors,
        },
    )
    _package_experiment_summary(output, chain_json)
    return experiment_doc


def _referenced_paths(value) -> set[str]:
    paths: set[str] = set()
    if isinstance(value, dict):
        if {"path", "sha256"} <= value.keys() and ("line" in value or "record_id" in value):
            paths.add(value["path"])
        for item in value.values():
            paths.update(_referenced_paths(item))
    elif isinstance(value, list):
        for item in value:
            paths.update(_referenced_paths(item))
    return paths


def _package_experiment_summary(root: Path, chain_json: dict) -> dict:
    """Seal experiment-level evidence without duplicating already-sealed per-arm archives.

    Each arm remains sealed under its own manifest.sha256.json and evidence.zip whose digests are
    pinned in experiment.json, preventing 24-arm disk amplification while preserving full audit.
    """
    chain_refs = _referenced_paths(chain_json)
    files: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("evidence package cannot contain links")
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        if relative in {"evidence.zip", "manifest.sha256.json"}:
            raise ValueError("existing package cannot be overwritten")
        top = relative.split("/", 1)[0]
        if top in {"arms", "shared-probes", "evaluation"} and relative not in chain_refs:
            continue
        files[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    write_json(root / "manifest.sha256.json", {"schema_version": "1.0", "files": files})
    with zipfile.ZipFile(root / "evidence.zip", "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for relative in [*files, "manifest.sha256.json"]:
            archive.write(root / relative, relative)
    return verify_package(root / "evidence.zip")


def _copy_referenced_files(src_root: Path, dst_root: Path, value) -> None:
    if isinstance(value, dict):
        if {"path", "sha256"} <= value.keys() and ("line" in value or "record_id" in value):
            rel = value["path"]
            src = src_root / rel
            dst = dst_root / rel
            if src.is_file() and not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dst)
        for item in value.values():
            _copy_referenced_files(src_root, dst_root, item)
    elif isinstance(value, list):
        for item in value:
            _copy_referenced_files(src_root, dst_root, item)


def verify_scenario2_experiment(experiment_dir: Path) -> dict:
    """Independently audit a finished Scenario 2 experiment directory offline (zero model calls)."""
    experiment_dir = experiment_dir.resolve(strict=True)
    issues: list[str] = []

    zip_path = experiment_dir / "evidence.zip"
    if not zip_path.is_file():
        issues.append("evidence.zip missing")
        pkg_ok = False
    else:
        try:
            pkg_ok = bool(verify_package(zip_path)["complete"])
        except Exception as error:
            issues.append(f"evidence.zip verification failed: {error}")
            pkg_ok = False

    protocol_raw = json.loads((experiment_dir / "config/protocol.json").read_bytes())
    saved_sha = protocol_raw.get("protocol_sha256")
    protocol_fields = {
        key: value
        for key, value in protocol_raw.items()
        if key not in {"protocol_sha256", "model_fingerprints", "cost_estimate", "scope"}
    }
    protocol = ExperimentProtocol.model_validate(protocol_fields)
    recomputed_sha = canonical_sha256(protocol.model_dump(mode="json"))
    if saved_sha != recomputed_sha:
        issues.append("protocol_sha256 mismatch")

    experiment = json.loads((experiment_dir / "experiment.json").read_bytes())
    if experiment.get("protocol_sha256") != saved_sha:
        issues.append("experiment.json protocol_sha256 disagrees with config/protocol.json")

    planned_ids = [item.arm_run_id for item in protocol.planned_arms]
    recorded_ids = [item["arm_run_id"] for item in experiment.get("arm_results", [])]
    unstarted_ids = [item["arm_run_id"] for item in experiment.get("unstarted_arms", [])]
    if sorted([*recorded_ids, *unstarted_ids]) != sorted(planned_ids):
        issues.append("recorded + unstarted arms do not match frozen planned_arms 1-to-1")

    # Recompute arm entries from raw on-disk arm artifacts and compare numerators/denominators.
    recomputed_entries = []
    for item in experiment.get("arm_results", []):
        arm_dir = experiment_dir / item["relative_path"]
        pipe_path = arm_dir / "pipeline.json"
        if not pipe_path.is_file():
            if item.get("complete"):
                issues.append(f"missing pipeline.json for completed arm {item['arm_run_id']}")
            recomputed_entries.append(item)
            continue
        pipe = json.loads(pipe_path.read_bytes())
        planned = next(p for p in protocol.planned_arms if p.arm_run_id == item["arm_run_id"])
        rebuilt = _extract_arm_summary(planned, arm_dir, pipe, window=protocol.plateau_window)
        for field in (
            "complete",
            "total_cost",
            "exploration_cost",
            "confirmation_cost",
            "coverage_cells",
            "confirmed_roots",
            "menu_hash",
            "manifest_sha256",
            "evidence_zip_sha256",
        ):
            if rebuilt.get(field) != item.get(field):
                issues.append(f"arm {item['arm_run_id']} mismatch on {field}")
        recomputed_entries.append(rebuilt)

    recomputed_summary = summarize_paired_arms(recomputed_entries, window=protocol.plateau_window)
    saved_summary = experiment.get("summary") or {}
    if recomputed_summary.get("strata") != saved_summary.get("strata"):
        issues.append("recomputed stratum summary differs from experiment.json")

    for check in experiment.get("fairness_checks", []):
        if not check.get("passed"):
            issues.append(
                f"fairness failed for {check['harness']}/{check['permission_config']}"
                f"/r{check['repeat']}"
            )

    return {
        "schema_version": "1.0",
        "experiment_dir": str(experiment_dir),
        "protocol_sha256": recomputed_sha,
        "package_verified": pkg_ok,
        "planned_arms": len(planned_ids),
        "recorded_arms": len(recorded_ids),
        "unstarted_arms": len(unstarted_ids),
        "issues": issues,
        "verified": not issues and pkg_ok,
    }
