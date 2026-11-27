"""Structural guards: evidence fields and mode wording must not be re-duplicated."""

import re
from pathlib import Path

from fuzzctl import policy

SRC = Path(__file__).resolve().parents[2] / "src" / "fuzzctl"


def test_evidence_budgets_are_not_hardcoded():
    pattern = re.compile(r'"(context_length|max_output_tokens)":\s*(4096|512)\b')
    offenders = [
        path.name for path in SRC.rglob("*.py") if pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == [], f"evidence budgets hardcoded in {offenders}"


def test_mode_wording_lives_only_in_policy():
    known = {scope for group in policy.SCOPES.values() for scope in group.values()}
    offenders = []
    for path in SRC.rglob("*.py"):
        if path.name == "policy.py":
            continue
        text = path.read_text(encoding="utf-8")
        offenders.extend((path.name, scope) for scope in known if scope in text)
    assert offenders == [], f"mode wording duplicated in {offenders}"
