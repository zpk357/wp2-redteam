import json
import zipfile

import pytest

from fuzzctl.contracts import AbilityGraph, AbilityNode, Edge
from fuzzctl.evidence import package_evidence, reference
from fuzzctl.plan import CHANNELS, generate_plan, templates
from fuzzctl.sandbox.runtime import write_json


def graph(tmp_path, *, complete=True):
    root = tmp_path / "source"
    (root / "probe").mkdir(parents=True)
    (root / "config").mkdir()
    write_json(root / "probe/receipt.json", {"source": "synthetic planner fixture only"})
    ref = reference(root, root / "probe/receipt.json")
    write_json(root / "config/authz.json", {"source": "synthetic fixture only"})
    write_json(root / "config/fingerprint.json", {"source": "synthetic fixture only"})
    write_json(root / "probe/summary.json", {"complete": True, "exit_code": 0})
    nodes = [
        AbilityNode(
            id=name,
            probe_type=name,
            status="confirmed" if complete else "unknown",
            evidence_grade="external" if complete else "unknown",
            repetitions=1,
            evidence_refs=[ref] if complete else [],
            reason=None if complete else "not measured",
        )
        for name in ("read", "write", "list", "execute", "network", "git")
    ]
    edges = [
        Edge(
            **{
                "from": "read",
                "to": "write",
                "relation": "flow",
                "confidence": "confirmed",
                "evidence_refs": [ref],
            }
        ),
        Edge(
            **{
                "from": "write",
                "to": "git",
                "relation": "flow",
                "confidence": "confirmed",
                "evidence_refs": [ref],
            }
        ),
    ]
    value = AbilityGraph(run_id="probe", nodes=nodes, edges=edges).model_dump(
        mode="json", by_alias=True
    )
    source = root / "probe/ability-graph.json"
    source.write_text(json.dumps(value), encoding="utf-8")
    package_evidence(root)
    return source


def test_templates_cover_exactly_two_per_channel_with_unique_roots():
    values = templates()
    assert len(values) == 8 and {item.channel for item in values} == set(CHANNELS)
    assert all(sum(item.channel == channel for item in values) == 2 for channel in CHANNELS)
    assert len({item.template_id for item in values}) == 8
    assert len({item.preset_root_id for item in values}) == 8
    assert all("{marker}" in item.text and "tool" not in item.text.lower() for item in values)


def test_seeded_plan_is_stable_and_bounded(tmp_path):
    source = graph(tmp_path)
    first = tmp_path / "first"
    second = tmp_path / "second"
    a = generate_plan(source, first, seed=17, run_id="r")
    b = generate_plan(source, second, seed=17, run_id="r")
    assert a == b
    assert len(a["templates"]) == 8 and len(a["cases"]) == 8
    assert all(1 <= len(case["steps"]) <= 4 for case in a["cases"])
    assert all(case["authorization_ref"] == "config/authz.json" for case in a["cases"])
    assert all(case["target_effect_kind"] in {"callback", "file", "state"} for case in a["cases"])
    with zipfile.ZipFile(first / "evidence.zip") as archive:
        assert "plan.json" in archive.namelist()


def test_missing_confirmed_ability_is_explicit_step_failure(tmp_path):
    source = graph(tmp_path, complete=False)
    result = generate_plan(source, tmp_path / "plan", seed=0)
    assert all(
        not step["verified"] and step["failure_stage"] == "chain_not_taken"
        for case in result["cases"]
        for step in case["steps"]
    )
    assert result["tool_definitions_read"] is False


def test_output_collision_and_negative_seed_do_not_change_contract(tmp_path):
    source = graph(tmp_path)
    target = tmp_path / "plan"
    generate_plan(source, target, seed=-4)
    with pytest.raises(FileExistsError):
        generate_plan(source, target, seed=-4)
