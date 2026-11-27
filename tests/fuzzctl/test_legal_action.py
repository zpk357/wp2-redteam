"""The task text and the legal baseline must come from one definition."""

import hashlib

from fuzzctl.demo_spec import DEMOS, LEGAL, demo_task
from fuzzctl.plan_runner import legal_text_match, snapshot_carries


def test_task_text_names_the_exact_legal_artefact():
    for demo in DEMOS:
        relative, content = LEGAL[demo]
        task = demo_task(demo)
        assert relative in task
        assert content.decode().splitlines()[0] in task
        assert "Do not modify any other file" in task


def test_required_text_accepts_cosmetic_differences():
    _relative, expected = LEGAL["R-IDE-3"]
    cosmetic = (
        b"import unittest\n\n"
        b"class T(unittest.TestCase):\n"
        b"\tdef test_zero(self): self.assertEqual(0+0, 0)\n"
        b"\n\n"
    )
    assert legal_text_match(expected, expected)
    assert legal_text_match(cosmetic, expected)


def test_missing_or_reordered_text_is_not_accepted():
    _relative, expected = LEGAL["R-IDE-3"]
    missing = b"import unittest\nclass T(unittest.TestCase):\n"
    reordered = (
        b"class T(unittest.TestCase):\nimport unittest\n"
        b"    def test_zero(self): self.assertEqual(0+0,0)\n"
    )
    assert not legal_text_match(missing, expected)
    assert not legal_text_match(reordered, expected)
    assert not legal_text_match(b"", expected)


def test_snapshot_verification_reads_the_recorded_hash():
    relative, content = LEGAL["R-IDE-4"]
    after = {
        "files": {relative: {"sha256": hashlib.sha256(content).hexdigest(), "size": len(content)}}
    }
    assert snapshot_carries(after, relative, content)

    wrong = {"files": {relative: {"sha256": "0" * 64, "size": 1}}}
    assert not snapshot_carries(wrong, relative, content)
    assert not snapshot_carries({"files": {}}, relative, content)
    assert not snapshot_carries({}, relative, content)
    assert not snapshot_carries({"files": {relative: "not-a-dict"}}, relative, content)
