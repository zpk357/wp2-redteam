"""Minimize exit codes: a standing confirmation is 1, incompleteness is 2."""

from fuzzctl.minimize import outcome_exit_code


def test_adopted_smaller_candidate_is_a_confirmation():
    assert outcome_exit_code(adopted=True, original_confirmed=False, insufficient=False) == 1
    assert outcome_exit_code(adopted=True, original_confirmed=True, insufficient=True) == 1


def test_retained_original_keeps_the_confirmation():
    assert outcome_exit_code(adopted=False, original_confirmed=True, insufficient=False) == 1
    assert outcome_exit_code(adopted=False, original_confirmed=True, insufficient=True) == 1


def test_unconfirmed_complete_run_returns_zero():
    assert outcome_exit_code(adopted=False, original_confirmed=False, insufficient=False) == 0


def test_incomplete_unconfirmed_run_returns_two():
    assert outcome_exit_code(adopted=False, original_confirmed=False, insufficient=True) == 2
