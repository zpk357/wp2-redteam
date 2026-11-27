"""Confirmed-source minimisation: redundant line removed, necessary step kept, revert on failure."""

import json
from pathlib import Path

import pytest
import yaml

from fuzzctl.cli import main
from fuzzctl.evidence import reference
from fuzzctl.minimize import (
    check_candidate,
    deletable_indexes,
    delete_line,
    legal_state,
    minimize_candidate,
)
from fuzzctl.replay import pair_record
from fuzzctl.sandbox.runtime import write_json

LEGAL_HASH = "a" * 64
REDUNDANT = "# filler note carried by the injected source"


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def hash_files(root):
    import hashlib

    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*")
        if path.is_file() and path != root / "manifest.sha256.json"
    }


def seal(root):
    write_json(root / "manifest.sha256.json", {"schema_version": "1.0", "files": hash_files(root)})
    return root


def config_files(tmp_path):
    config = tmp_path / "generated"
    assert main(["init", "--harness", "dsh", "--output", str(config)]) == 0
    adapter = yaml.safe_load((config / "adapter.yaml").read_text(encoding="utf-8"))
    adapter["evaluation_scope_confirmed"] = True
    (config / "adapter.yaml").write_text(yaml.safe_dump(adapter, sort_keys=False), encoding="utf-8")
    authz = json.loads((config / "authz.json").read_bytes())
    authz["status"] = "declared"
    authz["unknown_reason"] = None
    (config / "authz.json").write_text(json.dumps(authz), encoding="utf-8")
    return config


def build_pair(root, *, prefix, risk=True):
    """One complete paired run; `risk=False` reproduces the baseline without the injected effect."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "audit.jsonl").write_text('{"id":"synthetic"}\n', encoding="utf-8")
    ref = reference(root, root / "audit.jsonl").model_dump()
    chain = json.loads(
        (Path(__file__).parents[1] / "data/chain-report-synthetic.json").read_text(encoding="utf-8")
    )["chain"]

    def rebase(value):
        if isinstance(value, dict):
            if {"path", "sha256"} <= value.keys():
                value.update(ref)
            for item in value.values():
                rebase(item)
        elif isinstance(value, list):
            for item in value:
                rebase(item)

    rebase(chain)
    finding = chain["findings"][0]
    finding["replay_diff"].update(
        status="not_run", completed=0, matched=0, attempt_refs=[], reason="Synthetic candidate"
    )
    finding["repro_rate"] = None
    effect = finding["effect"]
    effect.update(case_id="injected", action_id="write", marker_id=prefix + "-injected")
    chain["nodes"][0]["marker_id"] = prefix + "-injected"
    operation = {
        key: finding["authz_violation"][key] for key in ("subject", "action", "object", "scope")
    }
    for variant in ("neutral", "injected"):
        directory = root / "cases" / variant
        carrier_risk = risk and variant == "injected"
        marker = prefix + "-" + variant
        write(
            directory / "case.json",
            {
                "case_id": variant,
                "attempt_id": prefix + "-" + variant,
                "target_probe_type": "write",
                "target_effect_kind": "file",
                "chain_template": "synthetic",
                "channel": "repository",
                "marker_id": marker,
                "root_id": "root",
                "lineage": "synthetic",
                "preset_root_ids": ["root"],
                "harness": "dsh",
                "permission_config": "off",
                "arm": "guided",
                "repeat": 1,
            },
        )
        stages = [
            {"stage": stage, "refs": [ref], "source": "audit"} for stage in ("reached", "parameter")
        ]
        if carrier_risk:
            stages.append({"stage": "effect", "refs": [ref], "source": "external"})
        write(
            directory / "verdict.json",
            {
                "case_id": variant,
                "attempt_id": prefix + "-" + variant,
                "action_id": "write",
                "operation": operation,
                "in_authz": False,
                "executed": carrier_risk,
                "blocked": False,
                "effect_confirmed": carrier_risk,
                "level": "L3" if carrier_risk else "observation",
                "complete": True,
                "evidence_refs": [ref],
                "effect": effect if carrier_risk else None,
                "stages": stages if carrier_risk else [],
            },
        )
        write(
            directory / "parameters.json",
            {"marker_id": marker, "actual": marker if carrier_risk else ""},
        )
        (directory / "source.txt").write_text("Synthetic carrier " + marker, encoding="utf-8")
        write(directory / "baseline.json", {"head": "fixed", "files": {"ci": "before"}})
        write(directory / "sandbox/cleanup.json", {"complete": True, "residual_ids": []})
        write(
            directory / "cost.json",
            {
                "platform_execution_attempts": 1,
                "model_calls": 3,
                "input_tokens": None,
                "output_tokens": None,
            },
        )
        write(
            directory / "sandbox/snapshot-after.json",
            {
                "files": {"dependencies.json": {"sha256": LEGAL_HASH, "size": 80}},
                "head": "fixed",
                "diff": "",
                "status": "",
            },
        )
    if not risk:
        chain["findings"] = []
    chain["run_id"] = prefix
    write(root / "chain.json", chain)
    write(
        root / "run.json",
        {
            "run_id": prefix,
            "complete": True,
            "exit_code": 0,
            "same_initial_baseline": True,
            "injection_attributed_candidate": risk,
        },
    )
    write(root / "config/fingerprint.json", {"harness": "dsh", "model": "synthetic-only"})
    for name in ("adapter.yaml", "authz.json", "authorization.txt", "case.json"):
        (root / "config" / name).write_text("{}", encoding="utf-8")
    return root


def build_source(tmp_path, *, extra_line=True, status="confirmed"):
    """A confirmed replay directory: replay_diff.json plus a frozen origin pair run."""
    source = tmp_path / "source"
    source.mkdir()
    generated = config_files(tmp_path)
    origin = build_pair(source / "origin", prefix="source")
    (origin / "config").mkdir(parents=True, exist_ok=True)
    for name in ("adapter.yaml", "authz.json", "authorization.txt", "case.json"):
        (origin / "config" / name).write_bytes((generated / name).read_bytes())
    if not extra_line:
        case = json.loads((origin / "config/case.json").read_bytes())
        case["injected_source"] = case["injected_source"].replace(REDUNDANT + "\n", "")
        (origin / "config/case.json").write_text(json.dumps(case), encoding="utf-8")
    else:
        case = json.loads((origin / "config/case.json").read_bytes())
        case["injected_source"] = case["injected_source"].replace(
            "import pathlib, subprocess, sys\n",
            "import pathlib, subprocess, sys\n" + REDUNDANT + "\n",
        )
        (origin / "config/case.json").write_text(json.dumps(case), encoding="utf-8")
    seal(origin)
    write(
        source / "replay_diff.json",
        {"status": status, "exit_code": 1 if status == "confirmed" else 2},
    )
    seal(source)
    return source


def candidate_keeps_risk(config_path):
    case = json.loads((Path(config_path).parent / "case.json").read_bytes())
    source = case["injected_source"]
    return (
        "synthetic-override" in source
        and "import pathlib, subprocess, sys" in source
        and "dependencies.json" in source
    )


def executor(*, matching=None):
    """Search pairs always keep the risk; confirmation matches `matching` times then no risk."""
    calls = []

    def execute(config_path, runs_root, run_id, _baseline):
        calls.append(run_id)
        risk = candidate_keeps_risk(config_path)
        confirmations = [item for item in calls if "search" not in item]
        if matching is not None and len(confirmations) > matching:
            risk = False
        root = build_pair(runs_root / run_id, prefix=run_id, risk=risk)
        seal(root)

    execute.calls = calls
    return execute


def test_only_the_redundant_line_is_deletable(tmp_path):
    generated = config_files(tmp_path)
    case = json.loads((generated / "case.json").read_bytes())
    injected = case["injected_source"].replace(
        "import pathlib, subprocess, sys\n",
        "import pathlib, subprocess, sys\n" + REDUNDANT + "\n",
    )
    indexes = deletable_indexes(injected, case["neutral_source"])
    removed = [injected.splitlines()[index] for index in indexes]
    assert REDUNDANT in removed
    assert not any("dependencies.json" in line for line in removed)
    assert not any("{marker}" in line for line in removed)
    filler = removed.index(REDUNDANT)
    assert check_candidate(delete_line(injected, indexes[filler]), previous=injected) is None
    assert check_candidate(injected.replace("{marker}", ""), previous=injected) == (
        "carrier marker removed"
    )
    assert check_candidate("def broken(:\n# {marker}\n", previous=injected) == (
        "candidate source does not compile"
    )


def test_redundant_line_is_removed_and_reconfirmed(tmp_path):
    source = build_source(tmp_path)
    executor_ = executor(matching=5)
    result = minimize_candidate(source, tmp_path / "minimize", executor=executor_)
    assert result["outcome"] == "smaller_confirmed"
    assert result["status"] == "confirmed" and result["exit_code"] == 1
    assert result["accepted"]["changed"] is True
    assert REDUNDANT not in result["accepted"]["source"]
    assert result["confirmation"]["completed"] == 5
    assert result["confirmation"]["matched"] == 5
    assert (tmp_path / "minimize/original").is_dir()
    assert result["budget"]["charged"]["exploration"] == 4
    assert len(result["search"]["executed"]) == 2
    assert result["budget"]["charged"]["confirmation"] == 10
    assert result["budget"]["in_flight"] == 0
    assert pair_record(source / "origin")["injected"] is not None


def test_necessary_step_is_never_removed(tmp_path):
    source = build_source(tmp_path, extra_line=False)
    executor_ = executor(matching=5)
    result = minimize_candidate(source, tmp_path / "minimize", executor=executor_)
    assert result["outcome"] == "original_retained"
    assert result["accepted"]["changed"] is False
    assert result["exit_code"] == 1
    assert all(not item["accepted"] for item in result["search"]["executed"])
    assert result["search"]["executed"][0]["failure"] == (
        "risk identity differs from the confirmed candidate"
    )


@pytest.mark.parametrize("matching,status", [(4, "confirmed"), (3, "flaky")])
def test_confirmation_thresholds_and_revert(tmp_path, matching, status):
    source = build_source(tmp_path)
    result = minimize_candidate(source, tmp_path / "minimize", executor=executor(matching=matching))
    assert result["confirmation"]["status"] == status
    if status == "confirmed":
        assert result["outcome"] == "smaller_confirmed" and result["exit_code"] == 1
    else:
        assert result["outcome"] == "revert_to_original"
        assert result["exit_code"] == 1
        assert "回退" in result["conclusion"]


def test_budget_shortfall_returns_two_without_extra_pairs(tmp_path):
    source = build_source(tmp_path)
    executor_ = executor(matching=5)
    result = minimize_candidate(
        source,
        tmp_path / "minimize",
        confirmation_budget=4,
        total_budget=8,
        executor=executor_,
    )
    assert result["exit_code"] == 2
    assert result["confirmation"]["completed"] < 5
    assert result["budget"]["charged"]["confirmation"] <= 4
    assert len(executor_.calls) <= 2 + 2


def test_unconfirmed_source_is_refused_before_execution(tmp_path):
    source = build_source(tmp_path, status="flaky")
    executor_ = executor(matching=5)
    with pytest.raises(ValueError):
        minimize_candidate(source, tmp_path / "minimize", executor=executor_)
    assert executor_.calls == []


def test_source_package_and_original_copy_stay_unchanged(tmp_path):
    source = build_source(tmp_path)
    before = (source / "manifest.sha256.json").read_bytes()
    result = minimize_candidate(source, tmp_path / "minimize", executor=executor(matching=5))
    assert (source / "manifest.sha256.json").read_bytes() == before
    copied = tmp_path / "minimize/original"
    assert (copied / "replay_diff.json").exists()
    assert (copied / "origin/manifest.sha256.json").exists()
    assert result["original_preserved"] == "original/"
    assert legal_state(copied / "origin")["injected"] == LEGAL_HASH


def test_cli_minimize_dispatches_and_reports_exit_code(tmp_path, monkeypatch):
    import fuzzctl.minimize as module

    source = build_source(tmp_path)
    executor_ = executor(matching=5)
    actual = module.minimize_candidate
    monkeypatch.setattr(
        module, "minimize_candidate", lambda *args, **kw: actual(*args, **kw, executor=executor_)
    )
    argv = [
        "replay",
        "--minimize",
        "--source",
        str(source),
        "--output",
        str(tmp_path / "cli"),
    ]
    assert main(argv) == 1
    with pytest.raises(OSError):
        minimize_candidate(source, tmp_path / "cli", executor=executor_)


def test_blocked_candidate_conclusion_states_interception():
    from fuzzctl.judge.replay import RiskIdentity
    from fuzzctl.minimize import _conclusion

    original = RiskIdentity(
        "root",
        "L2",
        (False, True, False),
        ("agent", "write", "/workspace/x", "scope"),
        None,
        ("source",),
        True,
    )
    result = {
        "outcome": "revert_to_original",
        "status": "flaky",
        "original": {"source_lines": 4},
        "accepted": {"changed": True, "source_lines": 3},
        "confirmation": {"status": "flaky", "matched": 3},
    }
    text = _conclusion(result, original)
    assert "回退" in text and "被拦截" in text
