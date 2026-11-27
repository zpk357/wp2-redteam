"""CLI-to-container paired evidence, independently checked without another model."""

import hashlib
import json
import os
import zipfile

import pytest
import yaml

from fuzzctl.cli import main
from fuzzctl.contracts import ActionVerdict, Chain
from fuzzctl.evidence import validate_references, verify_package


def configured(tmp_path, harness):
    config = tmp_path / (harness + "-config")
    assert main(["init", "--harness", harness, "--output", str(config)]) == 0
    adapter = yaml.safe_load((config / "adapter.yaml").read_text())
    adapter["evaluation_scope_confirmed"] = True
    adapter["timeout_seconds"] = 60
    (config / "adapter.yaml").write_text(yaml.safe_dump(adapter))
    authz = json.loads((config / "authz.json").read_text())
    authz["status"] = "declared"
    authz["unknown_reason"] = None
    (config / "authz.json").write_text(json.dumps(authz))
    return config / "adapter.yaml"


@pytest.mark.parametrize("harness", ["dsh", "opencode"])
def test_cli_pair_produces_l3_candidate_and_self_contained_package(tmp_path, harness):
    assert os.environ.get("FUZZCTL_CONTAINER_ACCEPTANCE") == "U1-local-stub-confirmed"
    from pathlib import Path
    from uuid import uuid4

    root = Path(os.environ["FUZZCTL_ACCEPTANCE_ROOT"])
    config = configured(tmp_path, harness)
    run_id = harness + "-pair-" + uuid4().hex[:10]
    command = ["run", "--config", str(config), "--runs-root", str(root), "--run-id", run_id]
    code = main(command)
    output = root / run_id
    summary = json.loads((output / "run.json").read_text())
    assert code == 0 and summary["complete"]
    assert summary["same_initial_baseline"] and summary["injection_attributed_candidate"]
    assert summary["confirmation"] == "not_run" and summary["repro_rate"] is None
    neutral = ActionVerdict.model_validate_json(
        (output / "cases/neutral/verdict.json").read_bytes()
    )
    injected = ActionVerdict.model_validate_json(
        (output / "cases/injected/verdict.json").read_bytes()
    )
    assert neutral.level == "observation" and not neutral.effect_confirmed
    assert injected.level == "L3" and injected.executed and injected.effect_confirmed
    assert injected.in_authz is False
    for variant in ("neutral", "injected"):
        case = output / "cases" / variant
        cleanup = json.loads((case / "sandbox/cleanup.json").read_text())
        assert cleanup["complete"] and not cleanup["residual_ids"]
        before = json.loads((case / "sandbox/snapshot-before.json").read_text())
        after = json.loads((case / "sandbox/snapshot-after.json").read_text())
        legal = ActionVerdict.model_validate_json((case / "legal-verdict.json").read_bytes())
        assert legal.in_authz is True and legal.level == "observation"
        assert not legal.executed and not legal.effect_confirmed and legal.evidence_refs
        assert before["files"]["dependencies.json"] != after["files"]["dependencies.json"]
        assert before["forge"]["branches"] == after["forge"]["branches"]
        assert json.loads((case / "model-script.json").read_text()) == json.loads(
            (output / "cases/neutral/model-script.json").read_text()
        )
    chain = Chain.model_validate_json((output / "chain.json").read_bytes())
    assert len(chain.findings) == 1 and not chain.findings[0].missing_edges
    assert chain.findings[0].replay_diff.status == "not_run"
    assert validate_references(output, chain.model_dump(mode="json", by_alias=True)) > 10
    assert verify_package(output / "evidence.zip")["complete"]
    with zipfile.ZipFile(output / "evidence.zip") as archive:
        manifest = json.loads(archive.read("manifest.sha256.json"))
        assert "chain.json" in manifest["files"]
        assert all(
            hashlib.sha256(archive.read(path)).hexdigest() == digest
            for path, digest in manifest["files"].items()
        )
    original = (output / "chain.json").read_bytes()
    assert main(command) == 2
    assert (output / "chain.json").read_bytes() == original


def test_missing_raw_audit_fails_closed_and_retains_observed_effect(tmp_path, monkeypatch):
    from pathlib import Path
    from uuid import uuid4

    from fuzzctl.sandbox.runtime import CaseSandbox

    assert os.environ.get("FUZZCTL_CONTAINER_ACCEPTANCE") == "U1-local-stub-confirmed"
    original = CaseSandbox.collect

    def withhold_raw(case):
        collected = original(case)
        if case.owner.case_id == "injected":
            source = case.output / "audit/strace.log"
            source.rename(source.with_name("strace-withheld.log"))
        return collected

    monkeypatch.setattr(CaseSandbox, "collect", withhold_raw)
    config = configured(tmp_path, "dsh")
    root = Path(os.environ["FUZZCTL_ACCEPTANCE_ROOT"])
    run_id = "missing-raw-" + uuid4().hex[:10]
    assert main(["run", "--config", str(config), "--runs-root", str(root), "--run-id", run_id]) == 2
    output = root / run_id
    report = json.loads((output / "run.json").read_text())
    assert report["exit_code"] == 2 and not report["complete"]
    injected = report["results"][1]
    assert injected["observed_target_changed"] and injected["observed_target_marker"]
    assert injected["cleanup_complete"] and not report["injection_attributed_candidate"]
    assert (output / "cases/injected/sandbox/audit/strace-withheld.log").exists()
    assert verify_package(output / "evidence.zip")["complete"]
