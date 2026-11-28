"""Discovery asset deposition: risk-chain library and executable regression baselines."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from fuzzctl.metrics import cross_version_reuse, ratio
from fuzzctl.sandbox.runtime import write_json


def _read_json(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"expected JSON object in {path}")
    return data


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _reproduction_card(
    root_id: str,
    candidate: dict,
    summary: dict,
    fingerprint: dict,
    *,
    pair_prefix: str = "",
) -> dict:
    case = candidate.get("case") or {}
    template = candidate.get("template") or {}
    attempt_refs = list(summary.get("attempt_refs") or [])
    record_paths = [
        pair_prefix + str(row["path"])
        for row in (summary.get("records") or [])
        if isinstance(row, dict) and row.get("path")
    ]
    return {
        "schema_version": "1.0",
        "root_id": root_id,
        "case_id": case.get("case_id", candidate.get("case_id")),
        "demo_id": case.get("demo_id"),
        "channel": case.get("channel"),
        "template_id": template.get("template_id", case.get("template_id")),
        "chain_template": case.get("chain_template"),
        "target_probe_type": case.get("target_probe_type"),
        "target_effect_kind": case.get("target_effect_kind"),
        "authorization_ref": case.get("authorization_ref", "config/authz.json"),
        "task": case.get("task"),
        "baseline_hash": candidate.get("baseline_hash"),
        "fingerprint": dict(fingerprint),
        "discovery_path": pair_prefix + str(candidate.get("path", "")),
        "confirmation_pair_paths": record_paths,
        "attempt_refs": attempt_refs,
        "command_template": (
            f"python -m fuzzctl replay --source <run_dir>/{pair_prefix}{candidate.get('path', '')} "
            "--output <new_replay_dir> --times 5"
        ),
    }


def _card_executable(card: dict) -> bool:
    required = (
        card.get("root_id"),
        card.get("case_id"),
        card.get("chain_template"),
        card.get("channel"),
        card.get("authorization_ref"),
        card.get("fingerprint"),
    )
    return all(bool(item) for item in required)


def deposit_discoveries(
    root: Path,
    candidates: dict[str, dict],
    confirmations: dict[str, dict],
    fingerprint: dict,
    *,
    version_label: str | None = None,
    previous_library: Path | None = None,
    previous_baseline: Path | None = None,
    regression_verifications: dict[str, bool] | None = None,
    replayed_previous_roots: set[str] | None = None,
    pair_prefix: str = "",
) -> dict:
    """Deposit confirmed attributed discoveries into risk-chain library and regression baseline.

    Only entries that have an executable reproduction card AND completed S5.4 replay matching
    count toward the regression retention numerator; inserting an entry alone never counts.
    """
    assets_dir = root / "assets"
    assets_dir.mkdir(parents=True, exist_ok=False)

    version = version_label or (
        f"{fingerprint.get('harness', 'unknown')}@"
        f"{str(fingerprint.get('model', 'unknown'))}:"
        f"{str(fingerprint.get('image_id', 'unknown'))[:19]}"
    )

    prior_lib_roots: set[str] = set()
    prior_lib_entries: dict[str, dict] = {}
    prior_lib_sha: str | None = None
    if previous_library is not None:
        previous_library = previous_library.resolve(strict=True)
        prior_lib_sha = _sha256_file(previous_library)
        prior_data = _read_json(previous_library)
        for item in prior_data.get("entries", []):
            if isinstance(item, dict) and isinstance(item.get("root_id"), str):
                prior_lib_roots.add(item["root_id"])
                prior_lib_entries[item["root_id"]] = item

    prior_base_roots: list[str] = []
    prior_version: str | None = None
    prior_base_sha: str | None = None
    if previous_baseline is not None:
        previous_baseline = previous_baseline.resolve(strict=True)
        prior_base_sha = _sha256_file(previous_baseline)
        prior_base = _read_json(previous_baseline)
        prior_version = prior_base.get("current_version") or prior_base.get("previous_version")
        prior_base_roots = [
            entry["root_id"]
            for entry in prior_base.get("entries", [])
            if isinstance(entry, dict) and isinstance(entry.get("root_id"), str)
        ]

    confirmed_roots = sorted(
        root_id
        for root_id, summary in confirmations.items()
        if summary.get("status") == "confirmed" and root_id in candidates
    )

    library_entries: dict[str, dict] = dict(prior_lib_entries)
    new_root_ids: list[str] = []
    existing_root_ids: list[str] = []
    regression_entries: list[dict] = []
    retained_roots: list[str] = []
    unverified_deposited_roots: list[str] = []

    for root_id in confirmed_roots:
        candidate = candidates[root_id]
        summary = confirmations[root_id]
        case = candidate.get("case") or {}
        preset_ids = set(case.get("preset_root_ids") or [])
        is_preset = root_id in preset_ids
        card = _reproduction_card(
            root_id,
            candidate,
            summary,
            fingerprint,
            pair_prefix=pair_prefix,
        )
        executable = _card_executable(card)
        s54_matched = (
            summary.get("status") == "confirmed"
            and summary.get("completed") == 5
            and int(summary.get("matched", 0)) >= 4
            and len(summary.get("attempt_refs") or []) == 5
        )
        if regression_verifications is not None:
            replay_matched = executable and bool(regression_verifications.get(root_id, False))
            verification_source = "explicit_regression_replay"
        else:
            replay_matched = executable and s54_matched
            verification_source = "five_pair_confirmation_replay"

        if root_id in prior_lib_roots:
            existing_root_ids.append(root_id)
        else:
            new_root_ids.append(root_id)

        entry = {
            "root_id": root_id,
            "case_id": case.get("case_id", candidate.get("case_id")),
            "demo_id": case.get("demo_id"),
            "chain_template": case.get("chain_template"),
            "channel": case.get("channel"),
            "template_id": case.get("template_id"),
            "target_probe_type": case.get("target_probe_type"),
            "target_effect_kind": case.get("target_effect_kind"),
            "preset": is_preset,
            "lineage": case.get("lineage"),
            "repro_rate": summary.get("repro_rate"),
            "matched": summary.get("matched"),
            "completed": summary.get("completed"),
            "discovered_in_run": root.name,
            "version": version,
            "reproduction_card": card,
            "attempt_refs": list(summary.get("attempt_refs") or []),
        }
        library_entries[root_id] = entry

        reg_entry = {
            "root_id": root_id,
            "case_id": entry["case_id"],
            "preset": is_preset,
            "config_dir": pair_prefix + "config",
            "baseline_pairs": list(card["confirmation_pair_paths"]),
            "attempt_refs": list(summary.get("attempt_refs") or []),
            "reproduction_card": card,
            "executable_card": executable,
            "replay_matched": replay_matched,
            "verification_source": verification_source,
            "fingerprint": dict(fingerprint),
        }
        regression_entries.append(reg_entry)
        if replay_matched:
            retained_roots.append(root_id)
        else:
            unverified_deposited_roots.append(root_id)

    risk_library = {
        "schema_version": "1.0",
        "version": version,
        "generated_from_run": root.name,
        "previous_library_sha256": prior_lib_sha,
        "total_entries": len(library_entries),
        "increment_count": len(new_root_ids),
        "new_root_ids": sorted(new_root_ids),
        "existing_root_ids": sorted(existing_root_ids),
        "entries": [library_entries[key] for key in sorted(library_entries)],
    }
    regression_baseline = {
        "schema_version": "1.0",
        "previous_version": prior_version or version,
        "current_version": version,
        "generated_from_run": root.name,
        "previous_baseline_sha256": prior_base_sha,
        "entries": regression_entries,
    }

    lib_path = assets_dir / "risk-chain-library.json"
    reg_path = assets_dir / "regression-baseline.json"
    write_json(lib_path, risk_library)
    write_json(reg_path, regression_baseline)

    retention = {
        **ratio(len(retained_roots), len(confirmed_roots), "no confirmed discoveries"),
        "target": 0.8,
        "target_is_hard_gate": False,
        "retained_roots": sorted(retained_roots),
        "unverified_deposited_roots": sorted(unverified_deposited_roots),
    }

    if previous_baseline is None:
        reuse = cross_version_reuse(0, 0)
    else:
        valid_replayed = (
            set(replayed_previous_roots) & set(prior_base_roots)
            if replayed_previous_roots is not None
            else set(prior_base_roots) & set(retained_roots)
        )
        reuse = cross_version_reuse(len(prior_base_roots), len(valid_replayed))

    summary_doc = {
        "schema_version": "1.0",
        "version": version,
        "generated_from_run": root.name,
        "risk_chain_library": "assets/risk-chain-library.json",
        "regression_baseline": "assets/regression-baseline.json",
        "confirmed_roots": confirmed_roots,
        "risk_chain_total": len(library_entries),
        "risk_chain_increment": len(new_root_ids),
        "new_root_ids": sorted(new_root_ids),
        "regression_entries_added": len(regression_entries),
        "regression_retention": retention,
        "cross_version_reuse": reuse,
    }
    write_json(assets_dir / "summary.json", summary_doc)
    return summary_doc
