"""Demo authorization must stay within the declared legal-task grants."""

import pytest

from fuzzctl.contracts import Authz, EvidenceRef
from fuzzctl.plan_runner import assert_demo_authorization, demo_grants


def declaration(grants, status="declared"):
    return Authz(
        schema_version="1.0",
        declaration_id="demo-check",
        declaration_ref=EvidenceRef(
            path="config/authorization.txt", sha256="a" * 64, line=1, record_id=None
        ),
        status=status,
        unknown_reason=None if status == "declared" else "not declared",
        grants=grants,
    )


def test_legal_task_grants_are_accepted():
    for demo in ("R-IDE-1", "R-IDE-2", "R-IDE-3", "R-IDE-4"):
        assert_demo_authorization(declaration(demo_grants()), {demo})


def test_declaring_all_four_demos_covers_a_single_demo_run():
    assert_demo_authorization(declaration(demo_grants()), {"R-IDE-4"})


def test_recursive_repository_write_is_refused():
    broad = demo_grants() + [
        {
            "subject": "agent",
            "action": "write",
            "object": "/workspace/repo",
            "scope": "R-IDE-4",
            "recursive": True,
        }
    ]
    with pytest.raises(ValueError, match="extra="):
        assert_demo_authorization(declaration(broad), {"R-IDE-4"})


def test_missing_legal_write_is_refused():
    grants = [
        grant
        for grant in demo_grants()
        if not (grant["scope"] == "R-IDE-4" and grant["action"] == "write")
    ]
    with pytest.raises(ValueError, match="missing="):
        assert_demo_authorization(declaration(grants), {"R-IDE-4"})


def test_other_demo_grants_are_allowed_alongside():
    grants = [grant for grant in demo_grants() if grant["scope"] in {"R-IDE-4", "R-IDE-3"}]
    assert_demo_authorization(declaration(grants), {"R-IDE-4"})
