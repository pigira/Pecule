"""The schedule of a Loan (app/loans.py), against examples worked out by hand to the cent."""

from datetime import date

import pytest

from app.loans import EarlyRepayment, LoanTerms, RateChange, first_problem, schedule

START = date(2024, 1, 15)


def loan(kind: str, *changes, amount=1200.0, rate=12.0, months=3, start=START) -> LoanTerms:
    return LoanTerms(amount, start, months, rate, kind, changes)


def lines(terms: LoanTerms) -> list[tuple[str, float, float, float, float]]:
    """(day, paid, interest, capital, outstanding)"""
    return [
        (f"{row.day:%d/%m/%y}", row.paid, row.interest, row.capital, row.outstanding)
        for row in schedule(terms)
    ]


# ---- the three Repayment types -----------------------------------------------------


def test_constant_instalments() -> None:
    """1 % a month: 1200 x 0.01 / (1 - 1.01^-3) = 408.0265…; the last one takes the rounding."""
    assert lines(loan("constant_instalment")) == [
        ("15/02/24", 408.03, 12.00, 396.03, 803.97),
        ("15/03/24", 408.03, 8.04, 399.99, 403.98),
        ("15/04/24", 408.02, 4.04, 403.98, 0),
    ]


def test_constant_capital() -> None:
    assert lines(loan("constant_capital")) == [
        ("15/02/24", 412.00, 12.00, 400.00, 800.00),
        ("15/03/24", 408.00, 8.00, 400.00, 400.00),
        ("15/04/24", 404.00, 4.00, 400.00, 0),
    ]


def test_interest_only() -> None:
    assert lines(loan("interest_only")) == [
        ("15/02/24", 12.00, 12.00, 0, 1200.00),
        ("15/03/24", 12.00, 12.00, 0, 1200.00),
        ("15/04/24", 1212.00, 12.00, 1200.00, 0),
    ]


def test_a_usual_loan_over_twenty_years() -> None:
    """200,000 € at 3 %: the well-known instalment of 1,109.20 €."""
    rows = schedule(loan("constant_instalment", amount=200_000, rate=3, months=240))
    assert len(rows) == 240
    assert (rows[0].paid, rows[0].interest, rows[0].capital) == (1109.20, 500.00, 609.20)
    assert {row.paid for row in rows[:-1]} == {1109.20}
    assert rows[-1].outstanding == 0
    assert rows[-1].paid == pytest.approx(1109.20, abs=2)  # half a cent a month, with interest


@pytest.mark.parametrize("kind", ["constant_instalment", "constant_capital", "interest_only"])
@pytest.mark.parametrize("rate", [0, 0.01, 3.87, 100])
@pytest.mark.parametrize("amount", [0.01, 99_999.99, 333_333.33])
def test_a_schedule_always_ends_at_exactly_zero(kind: str, rate: float, amount: float) -> None:
    rows = schedule(loan(kind, amount=amount, rate=rate, months=360))
    assert rows[-1].outstanding == 0
    assert sum(round(row.capital * 100) for row in rows) == round(amount * 100)
    assert all(row.capital >= 0 and row.interest >= 0 for row in rows)


def test_a_rate_of_zero() -> None:
    assert lines(loan("constant_instalment", rate=0, amount=1000)) == [
        ("15/02/24", 333.33, 0, 333.33, 666.67),
        ("15/03/24", 333.33, 0, 333.33, 333.34),
        ("15/04/24", 333.34, 0, 333.34, 0),
    ]


def test_an_instalment_falls_on_the_last_day_of_a_shorter_month() -> None:
    days = [row.day for row in schedule(loan("interest_only", start=date(2024, 1, 31)))]
    assert days == [date(2024, 2, 29), date(2024, 3, 31), date(2024, 4, 30)]


# ---- a change of rate --------------------------------------------------------------


def test_a_change_of_rate_on_the_day_of_an_instalment() -> None:
    """24 % from 15/02: 803.97 x 0.02 / (1 - 1.02^-2) = 414.08."""
    assert lines(loan("constant_instalment", RateChange(date(2024, 2, 15), 24))) == [
        ("15/02/24", 408.03, 12.00, 396.03, 803.97),
        ("15/03/24", 414.08, 16.08, 398.00, 405.97),
        ("15/04/24", 414.09, 8.12, 405.97, 0),
    ]


def test_a_change_of_rate_between_two_instalments_counts_the_days() -> None:
    """From 25/02, 10 of the 29 days are at 12 % and 19 at 24 %: 803.97 x (0.01 x 10 + 0.02 x 19)
    / 29 = 13.31. That instalment stays the same, the next one follows the new rate."""
    assert lines(loan("constant_instalment", RateChange(date(2024, 2, 25), 24)))[1:] == [
        ("15/03/24", 408.03, 13.31, 394.72, 409.25),
        ("15/04/24", 417.44, 8.19, 409.25, 0),
    ]


def test_a_change_of_rate_with_constant_capital_keeps_the_capital() -> None:
    changed = loan("constant_capital", RateChange(date(2024, 2, 15), 24))
    assert [row.capital for row in schedule(changed)] == [400, 400, 400]
    assert [row.interest for row in schedule(changed)] == [12, 16, 8]


# ---- an early repayment ------------------------------------------------------------


def test_an_early_repayment_lowers_the_instalments() -> None:
    """403.97 € after the first instalment leaves 400: 400 x 0.01 / (1 - 1.01^-2) = 203.005."""
    repaid = EarlyRepayment(date(2024, 2, 15), 403.97, "lower_instalment")
    assert lines(loan("constant_instalment", repaid)) == [
        ("15/02/24", 408.03, 12.00, 396.03, 803.97),
        ("15/02/24", 403.97, 0, 403.97, 400.00),
        ("15/03/24", 203.00, 4.00, 199.00, 201.00),
        ("15/04/24", 203.01, 2.01, 201.00, 0),
    ]


def test_an_early_repayment_shortens_the_term() -> None:
    """The instalment stays at 408.03: 400 € and 4 € of interest are left, due in one go."""
    repaid = EarlyRepayment(date(2024, 2, 15), 403.97, "shorter_term")
    assert lines(loan("constant_instalment", repaid))[2:] == [("15/03/24", 404.00, 4.00, 400.00, 0)]


def test_a_shorter_term_on_a_long_loan_keeps_the_instalment() -> None:
    repaid = EarlyRepayment(date(2029, 1, 15), 50_000, "shorter_term")
    rows = schedule(loan("constant_instalment", repaid, amount=200_000, rate=3, months=240))
    regular = [row for row in rows if not row.is_early]
    assert {row.paid for row in regular[:-1]} == {1109.20}
    assert 0 < regular[-1].paid <= 1109.20
    assert 160 < len(regular) < 180
    assert rows[-1].outstanding == 0


def test_an_early_repayment_with_constant_capital() -> None:
    day = date(2024, 2, 15)
    lower = loan("constant_capital", EarlyRepayment(day, 400, "lower_instalment"))
    assert [row.capital for row in schedule(lower)] == [400, 400, 200, 200]
    shorter = loan("constant_capital", EarlyRepayment(day, 400, "shorter_term"))
    assert [row.capital for row in schedule(shorter)] == [400, 400, 400]


def test_an_early_repayment_of_an_interest_only_loan_lowers_the_interest() -> None:
    for effect in ("lower_instalment", "shorter_term"):  # its term never changes
        repaid = loan("interest_only", EarlyRepayment(date(2024, 2, 15), 200, effect))
        assert [row.paid for row in schedule(repaid)] == [12, 200, 10, 1010]


def test_repaying_everything_ends_the_schedule() -> None:
    on_the_day = EarlyRepayment(date(2024, 2, 15), 800, "lower_instalment")
    assert lines(loan("constant_capital", on_the_day))[1:] == [("15/02/24", 800, 0, 800, 0)]
    # Between two instalments, the interest of the days before is still due: 8 x 10 / 29.
    later = EarlyRepayment(date(2024, 2, 25), 800, "lower_instalment")
    assert lines(loan("constant_capital", later))[1:] == [
        ("25/02/24", 800, 0, 800, 0),
        ("15/03/24", 2.76, 2.76, 0, 0),
    ]


def test_several_changes_in_any_order() -> None:
    """At 0 %: 1200 over 12 months, 300 repaid in month 2 over a shorter term, 200 in month 4 for
    a lower instalment. 100 x 2, then 700 left: 7 months, 5 after month 4 with 300 left: 60."""
    changes = (
        EarlyRepayment(date(2024, 5, 15), 200, "lower_instalment"),
        EarlyRepayment(date(2024, 3, 15), 300, "shorter_term"),
    )
    rows = schedule(loan("constant_instalment", *changes, rate=0, months=12))
    assert [row.paid for row in rows] == [100, 100, 300, 100, 100, 200, 60, 60, 60, 60, 60]


# ---- changes that make no sense ----------------------------------------------------


def test_a_change_must_fall_within_the_loan_and_its_outstanding_capital() -> None:
    def problem(change) -> str | None:
        found = first_problem(loan("constant_capital", change))
        return found and found.kind

    assert problem(RateChange(date(2024, 1, 15), 5)) == "dates"  # the day it starts
    assert problem(RateChange(date(2024, 4, 15), 5)) == "dates"  # the day it ends
    assert problem(RateChange(date(2024, 4, 14), 5)) is None
    assert problem(EarlyRepayment(date(2024, 2, 15), 800, "shorter_term")) is None
    assert problem(EarlyRepayment(date(2024, 2, 15), 800.01, "shorter_term")) == "amount"
    assert problem(EarlyRepayment(date(2024, 2, 14), 800.01, "shorter_term")) is None


def test_a_change_after_the_loan_is_repaid_is_a_problem() -> None:
    repaid = EarlyRepayment(date(2024, 2, 15), 800, "shorter_term")
    late = RateChange(date(2024, 3, 20), 5)
    found = first_problem(loan("constant_capital", repaid, late))
    assert found is not None and found.change is late and found.kind == "dates"
