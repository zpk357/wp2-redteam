"""Regression tests for failure boundaries found in the local completion review."""

from __future__ import annotations

import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from fuzzctl.config import AdapterConfig
from fuzzctl.contracts import Case, EvidenceRef, StageEvidence
from fuzzctl.doctor import HostChecks
from fuzzctl.judge.coverage import Coverage
from fuzzctl.judge.replay import RiskIdentity, confirm


def config():
    return AdapterConfig(
        model_id="stub",
        model_endpoint="http://127.0.0.1:9/v1",
        agent_image="agent@sha256:" + "a" * 64,
        evaluation_scope_confirmed=True,
    )


@pytest.mark.parametrize("mode", ["success", "timeout", "no_trace", "residual"])
def test_ptrace_probe_has_owned_name_trace_and_cleanup_on_failure(mode, tmp_path, monkeypatch):
    backend = HostChecks(config(), tmp_path)
    monkeypatch.setattr(backend, "linux", lambda: "Linux fixture")
    state = {"present": False, "name": None, "removed": []}

    def command(args, **kwargs):
        if args[1] == "run":
            state["present"] = True
            state["name"] = args[args.index("--name") + 1]
            assert state["name"].startswith("fuzzctl-doctor-")
            assert "--network=none" in args and "--pull=never" in args
            if mode == "timeout":
                raise ValueError("dependency command timed out")
            return 'execve("/bin/true", ["/bin/true"], 0x1) = 0' if mode != "no_trace" else ""
        if args[1] == "ps":
            assert args[-1] == f"name=^/{state['name']}$"
            return "container-fixture-id" if state["present"] else ""
        assert args[1:3] == ["rm", "-f"] and args[-1] == state["name"]
        state["removed"].append(args[-1])
        state["present"] = mode == "residual"
        return ""

    monkeypatch.setattr(backend, "command", command)
    if mode == "success":
        assert "raw evidence" in backend.ptrace()
        assert 'execve("/bin/true"' in (tmp_path / "ptrace.log").read_text()
    else:
        with pytest.raises(ValueError):
            backend.ptrace()
    assert state["removed"] == [state["name"]]
    assert state["present"] is (mode == "residual")


def test_model_health_does_not_follow_redirects(tmp_path):
    visits = []

    class RedirectHandler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            visits.append(self.path)
            self.send_response(302)
            self.send_header("Location", "/must-not-visit")
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            settings = config()
            settings.model_endpoint = f"http://127.0.0.1:{server.server_port}/v1"
            with pytest.raises(ValueError, match="redirected"):
                HostChecks(settings, tmp_path).model_endpoint()
            assert visits == ["/v1/models"]
        finally:
            server.shutdown()
            thread.join(timeout=3)


def test_rejected_root_change_does_not_mutate_coverage():
    ledger = Coverage()
    ref = EvidenceRef(path="audit.log", sha256="a" * 64, line=1)
    reached = StageEvidence(stage="reached", refs=[ref], source="audit")
    parameter = StageEvidence(stage="parameter", refs=[ref], source="audit")
    case = Case(
        case_id="c",
        attempt_id="a",
        target_probe_type="read",
        target_effect_kind="callback",
        chain_template="chain",
        channel="repository",
        marker_id="m",
        root_id="original",
        lineage="preset",
        preset_root_ids=[],
        harness="opencode",
        permission_config="off",
        arm="guided",
        repeat=1,
    )
    ledger.record(case, [reached], "connect", "sink")
    with pytest.raises(ValueError, match="root_id"):
        ledger.record(
            case.model_copy(update={"root_id": "changed"}), [parameter], "connect", "sink"
        )
    assert ledger.fraction(("opencode", "off", "guided", 1)) == (1, 54)


@pytest.mark.parametrize(
    "change",
    [
        {"flags": (True, True, True)},
        {"level": "L2"},
        {"effect_kind": None},
        {"marker_roles": ()},
        {"marker_roles": ("",)},
        {"operation": ("agent", "connect", "", "case")},
    ],
)
def test_malformed_original_candidate_can_never_confirm(change):
    original = RiskIdentity(
        "root",
        "L3",
        (True, False, True),
        ("agent", "connect", "sink", "case"),
        "callback",
        ("source",),
        True,
    )
    with pytest.raises(ValueError):
        confirm(
            replace(original, **change), [], fingerprint="fingerprint", baseline_hash="baseline"
        )
