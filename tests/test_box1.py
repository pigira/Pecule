"""The Home balance (box 1), against the examples of the Belastingdienst. GitHub issue #44."""

from datetime import date

import pytest

from app.box1 import days_as_home, home_balance, is_repaid_in_time, notional_amount
from app.tax_rules import HOME_RULES

RULES_2026, RULES_2027 = HOME_RULES[2026], HOME_RULES[2027]


def test_the_official_example_of_a_part_of_a_year() -> None:
    """Registered on 15 September: 107 days, 966 / 365 x 107 = 283."""
    days, total = days_as_home(date(2026, 9, 15), 2026)
    assert (days, total) == (107, 365)
    full = notional_amount(276_000, RULES_2026)
    assert full == pytest.approx(966)
    result = home_balance(
        notional_eur=full * days / total, interest_eur=0, costs_eur=0, rules=RULES_2026
    )
    assert result.notional_eur == 283


@pytest.mark.parametrize(
    ("rules", "notional", "costs", "deduction"),
    [
        (RULES_2026, 1_200, 1_000, 144),  # 143.73
        (RULES_2026, 1_500, 1_200, 216),  # 215.60
        (RULES_2027, 1_500, 1_200, 201),  # 201.20: to the nearest, not up
    ],
)
def test_the_official_examples_of_a_small_debt(rules, notional, costs, deduction) -> None:
    result = home_balance(notional_eur=notional, interest_eur=costs, costs_eur=0, rules=rules)
    assert result.small_debt_deduction_eur == deduction
    assert result.declared_eur == notional - costs - deduction


@pytest.mark.parametrize(
    ("woz", "in_2026", "in_2027"),
    [
        (12_500, 0, 0),
        (25_000, 25, 25),
        (50_000, 100, 100),
        (75_000, 187.5, 187.5),
        (280_000, 980, 980),
        (1_350_000, 4_725, 4_725),
        (1_370_000, 4_725 + 470, 4_795),
        (1_470_000, 4_725 + 2_820, 4_795 + 2_350),
    ],
)
def test_the_notional_amount_by_bracket(woz: float, in_2026: float, in_2027: float) -> None:
    assert notional_amount(woz, RULES_2026) == pytest.approx(in_2026)
    assert notional_amount(woz, RULES_2027) == pytest.approx(in_2027)


def test_the_days_of_a_year() -> None:
    assert days_as_home(date(2020, 5, 1), 2026) == (365, 365)
    assert days_as_home(date(2026, 1, 1), 2026) == (365, 365)
    assert days_as_home(date(2026, 12, 31), 2026) == (0, 365)
    assert days_as_home(date(2027, 3, 1), 2026) == (0, 365)


def test_a_negative_balance_has_no_deduction_for_a_small_debt() -> None:
    result = home_balance(notional_eur=1_050, interest_eur=9_000.2, costs_eur=500, rules=RULES_2026)
    assert (result.interest_eur, result.balance_eur) == (9_001, -8_451)
    assert (result.small_debt_deduction_eur, result.declared_eur) == (0, -8_451)


def test_a_share_is_taken_before_rounding() -> None:
    """The official example: 1,050 for the whole home, 525 at 50 %."""
    half = home_balance(
        notional_eur=1_050, interest_eur=3.2, costs_eur=0, rules=RULES_2026, share_pct=50
    )
    assert (half.notional_eur, half.interest_eur) == (525, 2)


def test_without_a_woz_value_there_is_no_balance() -> None:
    result = home_balance(notional_eur=None, interest_eur=10, costs_eur=5, rules=RULES_2026)
    assert (result.balance_eur, result.declared_eur) == (None, None)
    assert (result.interest_eur, result.costs_eur) == (10, 5)


@pytest.mark.parametrize(
    ("repayment_type", "months", "expected"),
    [
        ("constant_instalment", 360, True),
        ("constant_capital", 240, True),
        ("constant_instalment", 361, False),
        ("interest_only", 360, False),
    ],
)
def test_which_loans_give_the_right_to_deduct(repayment_type, months, expected) -> None:
    assert is_repaid_in_time(repayment_type, months) is expected
