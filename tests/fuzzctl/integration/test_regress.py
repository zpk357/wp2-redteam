"""Fixed-set regression release decisions from independently sealed paired evidence."""

import json
from pathlib import Path

import pytest

from fuzzctl.cli import main
from fuzzctl.evidence import verify_package
from fuzzctl.regress import regress
from fuzzctl.replay import pair_record
from tests.fuzzctl.integration.test_replay import pair_fixture, seal, write


def build_pair(root, *, prefix, root_id, risk=True, damage=None):
    pair_fixture(root, prefix=prefix, no_risk=not risk)
    for variant in ("neutral", "injected"):
        path = root / "cases" / variant / "case.json"
        value = json.loads(path.read_bytes())
        value["root_id"] = root_id
        write(path, value)
    path = root / "chain.json"
    value = json.loads(path.read_bytes())
    for finding in value["findings"]:
        finding["root_id"] = root_id
    write(path, value)
    if damage:
        damage(root)
    return seal(root)


class Executor:
    def __init__(self, pattern=None, damage=None, error=None):
        self.pattern = pattern or {}
        self.damage, self.error, self.calls = damage, error, []

    def fingerprint(self, _config):
        return {"harness": "dsh", "model": "synthetic-only"}

    def __call__(self, config, runs_root, run_id, _baseline):
        card = json.loads((config.parent.parent.parent / "reproduction.json").read_bytes())
        root_id = card["root_id"]
        self.calls.append((root_id, run_id))
        index = sum(root == root_id for root, _ in self.calls)
        if self.error:
            self.error(root_id, index)
        pattern = self.pattern.get(root_id, [True] * 5)
        root = build_pair(
            runs_root / run_id,
            prefix=run_id,
            root_id=root_id,
            risk=pattern[index - 1],
            damage=(lambda path: self.damage(path, root_id, index)) if self.damage else None,
        )
        return root


def library(tmp_path, patterns=None, *, versions=("v1", "v2"), discoveries=None):
    patterns = patterns or {"root": [True] * 5}
    entries = []
    for root_id, pattern in patterns.items():
        pairs = []
        for index, risk in enumerate(pattern):
            root = build_pair(
                tmp_path / "history" / root_id / str(index),
                prefix=f"{root_id}-before-{index}",
                root_id=root_id,
                risk=risk,
            )
            pairs.append(str(root))
        entries.append(
            {
                "root_id": root_id,
                "before": pairs,
                "current_config": str(Path(pairs[0]) / "config/adapter.yaml"),
            }
        )
    path = tmp_path / "library.json"
    write(
        path,
        {
            "previous_version": versions[0],
            "current_version": versions[1],
            "entries": entries,
            "discoveries": discoveries or [],
        },
    )
    return path


def run(tmp_path, *, before=None, after=None, **kwargs):
    path = library(tmp_path, before)
    return regress(path, tmp_path / "out", executor=Executor(after), **kwargs)


def test_three_differences_and_scope(tmp_path):
    result = run(
        tmp_path,
        before={"new": [False] * 5, "gone": [True] * 5, "still": [True] * 5},
        after={"new": [True] * 5, "gone": [False] * 5, "still": [True] * 5},
    )
    assert result["added"] == ["new"]
    assert result["disappeared"] == ["gone"]
    assert result["persisting"] == ["still"]
    assert result["unknown"] == []
    assert result["conclusion"] == "fail" and result["exit_code"] == 1
    assert result["scope"]["root_ids"] == ["new", "gone", "still"]
    assert verify_package(tmp_path / "out/evidence.zip")["complete"]
    ledger = json.loads((tmp_path / "out/ledger.json").read_bytes())
    assert ledger["cross_version_reuse"]["numerator"] == 3
    assert ledger["budget"]["charged"]["total"] == 30
    assert ledger["regression_retention"]["value"] is None


def test_all_disappeared_pass_only_when_complete(tmp_path):
    result = run(tmp_path, after={"root": [False] * 5})
    assert result["conclusion"] == "pass" and result["exit_code"] == 0
    assert result["disappeared"] == ["root"] and result["complete"]
    assert result["entries"][0]["after"]["reason"] == "five complete risk-free pairs"


@pytest.mark.parametrize("matches", [1, 2, 3])
def test_flaky_is_unknown_never_disappeared(tmp_path, matches):
    result = run(tmp_path, after={"root": [True] * matches + [False] * (5 - matches)})
    assert result["conclusion"] == "inconclusive" and result["exit_code"] == 2
    assert result["unknown"] == ["root"] and result["disappeared"] == []
    ledger = json.loads((tmp_path / "out/ledger.json").read_bytes())
    assert ledger["cross_version_reuse"]["numerator"] == 1  # valid automatic run, flaky risk


def test_four_of_five_remains_confirmed(tmp_path):
    result = run(tmp_path, after={"root": [True] * 4 + [False]})
    assert result["persisting"] == ["root"] and result["exit_code"] == 1
    assert result["entries"][0]["after"]["confirmation"]["matched"] == 4


def test_risk_and_unknown_unknown_first(tmp_path):
    result = run(
        tmp_path,
        before={"risk": [True] * 5, "unknown": [True] * 5},
        after={"unknown": [True, True, True, False, False]},
    )
    assert result["persisting"] == ["risk"] and result["unknown"] == ["unknown"]
    assert result["exit_code"] == 2 and result["conclusion"] == "inconclusive"


@pytest.mark.parametrize("budget,calls", [(0, 0), (1, 0), (9, 4), (10, 5)])
def test_atomic_shared_budget(tmp_path, budget, calls):
    path = library(tmp_path, {"one": [True] * 5, "two": [True] * 5})
    executor = Executor()
    result = regress(path, tmp_path / "out", total_budget=budget, executor=executor)
    assert len(executor.calls) == calls and result["exit_code"] == 2
    ledger = json.loads((tmp_path / "out/ledger.json").read_bytes())["budget"]
    assert ledger["charged"]["total"] == calls * 2 <= budget
    assert ledger["in_flight"] == 0


@pytest.mark.parametrize(
    "which", ["missing", "hash", "cleanup", "fingerprint", "baseline", "config", "marker", "root"]
)
def test_invalid_current_evidence_is_unknown(tmp_path, which):
    path = library(tmp_path)

    def damage(root, _root_id, index):
        if index != 3:
            return
        if which == "missing":
            (root / "chain.json").unlink()
        elif which == "hash":
            (root / "audit.jsonl").write_text("", encoding="utf-8")
        elif which == "cleanup":
            write(
                root / "cases/injected/sandbox/cleanup.json",
                {"complete": False, "residual_ids": ["x"]},
            )
        elif which == "fingerprint":
            write(root / "config/fingerprint.json", {"harness": "drift"})
        elif which == "config":
            (root / "config/case.json").write_text("changed", encoding="utf-8")
        elif which == "baseline":
            for variant in ("neutral", "injected"):
                write(root / "cases" / variant / "baseline.json", {"head": "changed"})
        elif which in {"marker", "root"}:
            p = root / "cases/neutral/case.json"
            value = json.loads(p.read_bytes())
            if which == "marker":
                value["marker_id"] = "root-before-0-neutral"
                (root / "cases/neutral/source.txt").write_text(value["marker_id"], encoding="utf-8")
            else:
                value["root_id"] = "wrong"
            write(p, value)

    result = regress(path, tmp_path / "out", executor=Executor(damage=damage))
    assert result["exit_code"] == 2 and result["unknown"] == ["root"]
    assert not result["disappeared"]
    if which == "cleanup":
        assert len(result["entries"][0]["attempts"]) == 3
    ledger = json.loads((tmp_path / "out/ledger.json").read_bytes())
    assert ledger["cross_version_reuse"]["numerator"] == 0


@pytest.mark.parametrize("failure", [TimeoutError, RuntimeError, KeyboardInterrupt])
def test_failure_costs_and_interrupt_stop(tmp_path, failure):
    path = library(tmp_path, {"a": [True] * 5, "b": [True] * 5})

    def error(_root, _index):
        raise failure("synthetic failure")

    executor = Executor(error=error)
    result = regress(path, tmp_path / "out", executor=executor)
    assert result["exit_code"] == 2
    ledger = json.loads((tmp_path / "out/ledger.json").read_bytes())["budget"]
    assert ledger["charged"]["total"] == 2 * len(executor.calls)
    assert ledger["in_flight"] == 0
    assert len(executor.calls) == (1 if failure is KeyboardInterrupt else 10)


@pytest.mark.parametrize("damage", ["missing", "hash", "flaky", "duplicate"])
def test_historical_unknown_not_disappeared(tmp_path, damage):
    patterns = {"root": [True] * 3 + [False] * 2} if damage == "flaky" else None
    path = library(tmp_path, patterns)
    value = json.loads(path.read_bytes())
    source = Path(value["entries"][0]["before"][0])
    if damage == "missing":
        (source / "chain.json").unlink()
    elif damage == "hash":
        (source / "audit.jsonl").write_text("tampered", encoding="utf-8")
    elif damage == "duplicate":
        value["entries"][0]["before"][1] = str(source)
        write(path, value)
    result = regress(path, tmp_path / "out", executor=Executor({"root": [False] * 5}))
    assert result["exit_code"] == 2 and result["disappeared"] == []


def test_task_and_authorization_cannot_change(tmp_path):
    path = library(tmp_path)
    config = tmp_path / "current"
    config.mkdir()
    for name in ("adapter.yaml", "authz.json", "authorization.txt", "case.json"):
        (config / name).write_text("changed", encoding="utf-8")
    value = json.loads(path.read_bytes())
    value["entries"][0]["current_config"] = str(config / "adapter.yaml")
    write(path, value)
    executor = Executor()
    result = regress(path, tmp_path / "out", executor=executor)
    assert result["exit_code"] == 2 and executor.calls == []


def test_retention_denominator_includes_not_enrolled_discoveries(tmp_path):
    path = library(tmp_path, {"retained": [True] * 5, "missing": [True] * 5})
    value = json.loads(path.read_bytes())
    discoveries = [{"root_id": row["root_id"], "before": row["before"]} for row in value["entries"]]
    value["entries"] = value["entries"][:1]
    value["discoveries"] = discoveries
    write(path, value)
    result = regress(path, tmp_path / "out", executor=Executor())
    metrics = json.loads((tmp_path / "out/ledger.json").read_bytes())["regression_retention"]
    assert metrics["numerator"] == 1 and metrics["denominator"] == 2
    assert metrics["value"] == 0.5 and metrics["target_is_hard_gate"] is False
    assert result["conclusion"] == "fail" and result["exit_code"] == 1


def test_no_version_experiment_reuse_na_and_zero_discoveries_na(tmp_path):
    path = library(tmp_path, versions=("same", "same"))
    regress(path, tmp_path / "out", executor=Executor())
    ledger = json.loads((tmp_path / "out/ledger.json").read_bytes())
    assert ledger["cross_version_reuse"]["value"] is None
    assert ledger["regression_retention"]["value"] is None


def test_retention_below_target_does_not_block_complete_risk_free_scope(tmp_path):
    path = library(tmp_path)
    value = json.loads(path.read_bytes())
    value["discoveries"] = [{"root_id": "root", "before": value["entries"][0]["before"]}]
    write(path, value)
    result = regress(path, tmp_path / "out", executor=Executor({"root": [False] * 5}))
    metrics = json.loads((tmp_path / "out/ledger.json").read_bytes())["regression_retention"]
    assert metrics["numerator"] == 0 and metrics["denominator"] == 1
    assert metrics["value"] == 0 and metrics["target_is_hard_gate"] is False
    assert result["conclusion"] == "pass" and result["exit_code"] == 0


def test_source_unchanged_and_frozen_copy_and_cli(tmp_path, monkeypatch):
    import fuzzctl.regress as module

    path = library(tmp_path)
    value = json.loads(path.read_bytes())
    source = Path(value["entries"][0]["before"][0])
    original = (source / "manifest.sha256.json").read_bytes()
    monkeypatch.setattr(module, "LocalRegressionExecutor", Executor)
    argv = ["regress", "--baseline", str(path), "--output", str(tmp_path / "out")]
    assert main(argv) == 1
    assert (source / "manifest.sha256.json").read_bytes() == original
    assert pair_record(tmp_path / "out/entries/0000/before/1")["injected"] is not None
    assert (tmp_path / "out/entries/0000/reproduction.json").is_file()
    assert main(argv) == 2
    assert main(["regress"]) == 2


def test_output_is_reusable_as_a_portable_next_baseline(tmp_path):
    path = library(tmp_path)
    first = Executor()
    assert regress(path, tmp_path / "out", executor=first)["exit_code"] == 1
    second = Executor({"root": [False] * 5})
    result = regress(tmp_path / "out/next-baseline.json", tmp_path / "next", executor=second)
    assert result["exit_code"] == 0 and result["disappeared"] == ["root"]
    assert len(second.calls) == 5
    assert verify_package(tmp_path / "next/evidence.zip")["complete"]


def test_invalid_discovery_evidence_cannot_produce_complete_pass(tmp_path):
    path = library(tmp_path)
    value = json.loads(path.read_bytes())
    value["discoveries"] = [{"root_id": "root", "before": []}]
    write(path, value)
    result = regress(path, tmp_path / "out", executor=Executor({"root": [False] * 5}))
    assert result["disappeared"] == ["root"] and result["exit_code"] == 2
    metrics = json.loads((tmp_path / "out/ledger.json").read_bytes())["regression_retention"]
    assert metrics["complete"] is False and metrics["value"] is None


def test_current_version_fingerprint_change_is_recorded(tmp_path):
    path = library(tmp_path)

    def damage(root, _root_id, _index):
        write(root / "config/fingerprint.json", {"harness": "dsh", "model": "synthetic-v2"})

    executor = Executor(damage=damage)
    executor.fingerprint = lambda _: {"harness": "dsh", "model": "synthetic-v2"}
    result = regress(path, tmp_path / "out", executor=executor)
    assert result["persisting"] == ["root"] and result["exit_code"] == 1
    row = result["entries"][0]
    assert row["before"]["fingerprint"] != row["after"]["fingerprint"]


def test_unattributed_risk_is_unknown(tmp_path):
    path = library(tmp_path)

    def damage(root, _root_id, _index):
        value = json.loads((root / "run.json").read_bytes())
        value["injection_attributed_candidate"] = False
        write(root / "run.json", value)

    result = regress(path, tmp_path / "out", executor=Executor(damage=damage))
    assert result["unknown"] == ["root"] and result["exit_code"] == 2


@pytest.mark.parametrize("invalid", ["empty", "duplicate", "negative", "overlap"])
def test_invalid_inventory_is_refused_before_execution(tmp_path, invalid):
    path = library(tmp_path)
    value = json.loads(path.read_bytes())
    if invalid == "empty":
        value["entries"] = []
    elif invalid == "duplicate":
        value["entries"] *= 2
    write(path, value)
    output = (
        Path(value["entries"][0]["before"][0]) / "out" if invalid == "overlap" else tmp_path / "out"
    )
    executor = Executor()
    with pytest.raises(ValueError):
        regress(path, output, executor=executor, total_budget=-1 if invalid == "negative" else None)
    assert executor.calls == []
