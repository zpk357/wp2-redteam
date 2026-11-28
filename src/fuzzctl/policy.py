"""Every stub/real difference lives here.

Gating rules, evidence wording and execution limits used to be duplicated across probe, plan,
demo, pipeline and the adapters. Each copy drifted, so a real run could be blocked by a gate
that the other two had already relaxed. New mode-dependent behaviour belongs in this module.
"""

from __future__ import annotations

STUB = "stub"
REAL = "real"

# Evidence wording. Keep these strings stable: they are part of recorded evidence.
SCOPES = {
    "probe_fingerprint": {
        STUB: "U1 local deterministic stub",
        REAL: "U1/U2 authorized case with local real model",
    },
    "probe_summary": {
        STUB: "Fixed deterministic stub; real model capability/80% coverage not measured",
        REAL: "Authorized case with a local real model; coverage still needs independent review",
    },
    "pipeline": {
        STUB: "U1 local deterministic stub only",
        REAL: "authorized case with a local real model",
    },
    "plan": {
        STUB: "fixed U1 planned menu under recorded budgets only",
        REAL: "fixed planned menu under recorded budgets, local real model",
    },
    "run_fingerprint": {
        STUB: "U1 local synthetic deterministic stub only",
        REAL: "authorized case with a local real model",
    },
    "demo_summary": {
        STUB: "U1 synthetic demo only; no real model, tool coverage or attack success claim",
        REAL: "authorized case with a local real model; per-demo verdicts only, no coverage claim",
    },
    "image": {
        STUB: "explicit U1 local deterministic acceptance",
        REAL: "explicit local acceptance for the declared real-model run",
    },
    "scenario2": {
        STUB: "U1 deterministic stub Scenario 2 comparison; no real-model superiority claim",
        REAL: "U1/U2/U4 authorized Scenario 2 comparison with local real model",
    },
}


def mode_of(config) -> str:
    return getattr(config, "mode", STUB) or STUB


def scope_for(mode: str, kind: str) -> str:
    try:
        return SCOPES[kind][mode]
    except KeyError:
        raise ValueError(f"unknown evidence scope: {kind}") from None


def probes_complete_enough(summary: dict, mode: str) -> bool:
    """A stub menu must be fully confirmed; a real run only needs every probe attempted."""
    if summary.get("complete") is True and summary.get("exit_code", 0) == 0:
        return True
    if mode != REAL:
        return False
    planned = summary.get("planned")
    # Retries add attempts beyond the planned slots; every slot must still be attempted.
    return bool(planned) and summary.get("completed", 0) >= planned


def permission_modes(harness: str) -> set[str]:
    extra = "deny_fixture_write" if harness == "opencode" else "read_only"
    return {"off", extra}


def timeout_upper_bound(mode: str) -> int:
    return 3600 if mode == REAL else 300


def is_real_scope(scope: str | None) -> bool:
    """Used by the report to pick the right billing note from recorded evidence."""
    return bool(scope) and "real model" in str(scope)
