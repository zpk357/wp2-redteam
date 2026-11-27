"""The stub/real policy is a single source for gates, wording and limits."""

import pytest

from fuzzctl import policy


def test_stub_requires_a_fully_confirmed_menu():
    complete = {"complete": True, "exit_code": 0, "planned": 6, "completed": 6}
    assert policy.probes_complete_enough(complete, "stub")

    partial = {"complete": False, "exit_code": 2, "planned": 6, "completed": 6}
    assert policy.probes_complete_enough(partial, "real")
    assert not policy.probes_complete_enough(partial, "stub")


def test_real_requires_every_probe_attempted():
    unattempted = {"complete": False, "exit_code": 2, "planned": 6, "completed": 5}
    assert not policy.probes_complete_enough(unattempted, "real")

    empty = {"complete": False, "exit_code": 2, "planned": 0, "completed": 0}
    assert not policy.probes_complete_enough(empty, "real")


def test_permission_modes_follow_the_harness():
    assert policy.permission_modes("opencode") == {"off", "deny_fixture_write"}
    assert policy.permission_modes("dsh") == {"off", "read_only"}


def test_timeout_bounds_differ_by_mode():
    assert policy.timeout_upper_bound("stub") == 300
    assert policy.timeout_upper_bound("real") == 3600


def test_scope_wording_is_explicit_for_both_modes():
    for kind in (
        "probe_fingerprint",
        "probe_summary",
        "pipeline",
        "plan",
        "run_fingerprint",
        "demo_summary",
        "image",
    ):
        stub_scope = policy.scope_for("stub", kind)
        real_scope = policy.scope_for("real", kind)
        assert stub_scope != real_scope
        assert isinstance(stub_scope, str) and isinstance(real_scope, str)
    with pytest.raises(ValueError, match="unknown evidence scope"):
        policy.scope_for("real", "not-a-scope")


def test_report_billing_note_detects_real_scopes():
    assert policy.is_real_scope(policy.scope_for("real", "pipeline"))
    assert not policy.is_real_scope(policy.scope_for("stub", "pipeline"))
    assert not policy.is_real_scope(None)
