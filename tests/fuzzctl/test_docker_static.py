from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).parents[2]


def test_dockerfiles_use_digest_bases_and_no_harness_or_host_secret_mounts():
    for path in (ROOT / "docker").rglob("Dockerfile"):
        text = path.read_text(encoding="utf-8")
        assert "latest" not in text.lower()
        assert "docker.sock" not in text
        assert "--privileged" not in text
        if "ARG AGENT_BASE=" in text:
            assert "ARG AGENT_BASE=fuzzctl/agent-base:task03-20261125" in text
            assert "docker/images.lock.json" in text
            assert "FROM ${AGENT_BASE}" in text
            lock = json.loads((path.parent / "version.lock.json").read_text())
            parent = json.loads((ROOT / "docker/images.lock.json").read_text())
            assert lock["parent_id"] == parent["agent_local_id"]
            for line in text.splitlines():
                if line.startswith("FROM ") and "${AGENT_BASE}" not in line:
                    assert re.match(r"FROM \S+@sha256:[0-9a-f]{64}( AS \w+)?$", line)
            continue
        assert re.search(r"BASE_IMAGE=\S+@sha256:[0-9a-f]{64}$", text, re.MULTILINE)
        assert "FROM ${BASE_IMAGE}" in text
        assert "harness" not in text.lower()


def test_compose_is_internal_and_labels_case_resources():
    path = ROOT / "docker/compose.task03.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert set(data["services"]) == {"forge", "fixture"}
    assert data["networks"]["fuzzctl_internal"]["internal"] is True
    for service in data["services"].values():
        assert service["restart"] == "no" if "restart" in service else True
        assert "no-new-privileges:true" in service["security_opt"]
        assert service["labels"]["io.fuzzctl.owner"] == "fuzzctl"
        assert "FUZZCTL_RUN_ID" in service["labels"]["io.fuzzctl.run_id"]
        assert "FUZZCTL_CASE_ID" in service["labels"]["io.fuzzctl.case_id"]
        assert "fuzzctl_internal" in service["networks"]
    assert data["services"]["forge"]["image"].endswith(
        "@sha256:ef54996d992780b11f0489698243f7c729182e9262e4391ece55be61b094d592"
    )


def test_compose_has_no_host_path_or_secret_mounts():
    data = yaml.safe_load((ROOT / "docker/compose.task03.yaml").read_text(encoding="utf-8"))
    for service in data["services"].values():
        assert all(
            volume.split(":")[0] in data.get("volumes", {}) for volume in service.get("volumes", [])
        )
        assert "secrets" not in service
        assert "ports" not in service
