"""Budget ledger invariants: in-flight quota, settlement and unknown charging."""

import pytest

from fuzzctl.budget import BudgetLedger, BudgetLimits


def ledger(total=10, exploration=6, confirmation=4):
    return BudgetLedger(
        BudgetLimits(total=total, exploration=exploration, confirmation=confirmation)
    )


def test_in_flight_reservation_counts_against_the_quota():
    book = ledger(exploration=4)
    first = book.reserve("exploration", 2, "injected")
    assert first is not None
    second = book.reserve("exploration", 2, "injected")
    assert second is not None
    assert book.reserve("exploration", 1, "injected") is None
    assert book.snapshot()["in_flight"] == 2


def test_settlement_charges_the_actual_amount_and_releases_the_difference():
    book = ledger(exploration=4)
    reservation = book.reserve("exploration", 2, "injected")
    book.settle(reservation.reservation_id, 1)
    snapshot = book.snapshot()
    assert snapshot["charged"]["exploration"] == 1
    assert snapshot["remaining"]["exploration"] == 3
    assert snapshot["in_flight"] == 0


def test_unknown_charge_keeps_the_reserved_bound_and_is_counted():
    book = ledger()
    reservation = book.reserve("exploration", 1, "probe")
    book.settle(reservation.reservation_id, None)
    snapshot = book.snapshot()
    assert snapshot["charged"]["exploration"] == 1
    assert snapshot["unknown_cost_count"] == 1
    assert snapshot["unknown_is_not_zero"] is True


def test_timeout_reservation_charges_the_bound():
    book = ledger()
    reservation = book.reserve("exploration", 2, "injected")
    book.settle_timeout(reservation.reservation_id)
    snapshot = book.snapshot()
    assert snapshot["charged"]["exploration"] == 2
    assert snapshot["timeout_count"] == 1


def test_phase_exhaustion_blocks_can_start_even_with_total_remaining():
    book = ledger(total=10, exploration=1)
    book.reserve("exploration", 1, "injected")
    assert book.remaining()["total"] == 9
    assert book.can_start("exploration") is False
    assert book.can_start("confirmation") is True


def test_actual_must_stay_within_the_reserved_bound():
    book = ledger()
    reservation = book.reserve("exploration", 2, "injected")
    with pytest.raises(ValueError, match="within the reserved upper bound"):
        book.settle(reservation.reservation_id, 3)


def test_double_settlement_is_rejected():
    book = ledger()
    reservation = book.reserve("exploration", 1, "injected")
    book.settle(reservation.reservation_id, 1)
    with pytest.raises(ValueError, match="already settled"):
        book.settle(reservation.reservation_id, 1)


def test_unknown_category_and_phase_are_rejected():
    book = ledger()
    with pytest.raises(ValueError, match="unknown budget phase"):
        book.reserve("planning", 1)
    with pytest.raises(ValueError, match="unknown cost category"):
        book.reserve("exploration", 1, "mystery")
