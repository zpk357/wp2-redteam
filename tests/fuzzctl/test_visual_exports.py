"""P1 exports agree with the validated report, including unknown edges."""

import hashlib
import json
from xml.etree import ElementTree

from fuzzctl.cli import main
from fuzzctl.evidence import verify_package
from tests.fuzzctl.test_evidence import source_run


def test_p1_exports_share_ids_and_inferred_style(tmp_path):
    source, chain = source_run(tmp_path)
    chain["edges"][0] |= {"confidence": "inferred", "reason": "No independently captured delivery"}
    chain["findings"][0]["missing_edges"] = [
        {
            "source": "s",
            "target": "c",
            "missing_evidence": "Native read",
            "reason": "No independently captured delivery",
        }
    ]
    (source / "chain.json").write_text(json.dumps(chain))
    manifest = json.loads((source / "manifest.sha256.json").read_text())
    manifest["files"]["chain.json"] = hashlib.sha256(
        (source / "chain.json").read_bytes()
    ).hexdigest()
    (source / "manifest.sha256.json").write_text(json.dumps(manifest))
    runs = tmp_path / "reports"
    assert (
        main(
            [
                "report",
                "--source",
                str(source),
                "--runs-root",
                str(runs),
                "--run-id",
                "p1",
                "--standalone",
            ]
        )
        == 0
    )
    output = runs / "p1"
    root = ElementTree.fromstring((output / "graph.svg").read_bytes())
    ns = {"s": "http://www.w3.org/2000/svg"}
    metadata = json.loads(root.find("s:metadata", ns).text)
    assert metadata["nodes"] == chain["nodes"] and metadata["edges"] == chain["edges"]
    links = root.findall("s:a", ns)
    assert {node.attrib["data-node"] for node in links} == {node["id"] for node in chain["nodes"]}
    assert all(node.attrib["href"].startswith("report.html#node-") for node in links)
    assert root.find("s:style", ns) is not None
    assert (
        len([edge for edge in root.findall("s:path", ns) if "stroke-dasharray" in edge.attrib]) == 1
    )
    report = (output / "report.html").read_text(encoding="utf-8")
    timeline = (output / "timeline.html").read_text(encoding="utf-8")
    assert 'stroke-dasharray="5 4"' in report
    assert "timeline-filter" in timeline and "evidence-data" in timeline
    assert "__FUZZCTL_SLOT_" not in timeline
    for node in chain["nodes"]:
        assert 'id="node-' + node["id"] + '"' in timeline
    details = json.loads((output / "report.json").read_text())
    assert details["priority_exports"] == [
        {"priority": "P1", "path": "graph.svg"},
        {"priority": "P1", "path": "timeline.html"},
    ]
    manifest = json.loads((output / "manifest.sha256.json").read_text())
    assert {"graph.svg", "timeline.html"} <= manifest["files"].keys()
    assert verify_package(output / "evidence.zip")["complete"]


def test_without_flag_keeps_p0_report_only(tmp_path):
    source, _ = source_run(tmp_path)
    assert (
        main(
            [
                "report",
                "--source",
                str(source),
                "--runs-root",
                str(tmp_path / "reports"),
                "--run-id",
                "p0",
            ]
        )
        == 0
    )
    output = tmp_path / "reports/p0"
    assert not (output / "graph.svg").exists() and not (output / "timeline.html").exists()


def test_invalid_source_exports_never_promote_claims(tmp_path):
    source, _ = source_run(tmp_path, "confirmed")
    (source / "audit.jsonl").write_text("tampered\n")
    assert (
        main(
            [
                "report",
                "--source",
                str(source),
                "--runs-root",
                str(tmp_path / "reports"),
                "--run-id",
                "invalid",
                "--standalone",
            ]
        )
        == 2
    )
    output = tmp_path / "reports/invalid"
    assert "stroke-dasharray" in (output / "graph.svg").read_text(encoding="utf-8")
    assert "源证据未完成验证" in (output / "timeline.html").read_text(encoding="utf-8")
    assert json.loads((output / "report.json").read_text())["confirmed_count"] == 0
