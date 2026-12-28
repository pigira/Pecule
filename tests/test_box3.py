"""The two Dutch computations, against the worked examples of the Belastingdienst.

Notional return: "Hoe is het box 3-inkomen op mijn voorlopige aanslag 2026 berekend?".
Actual return: "Rekenvoorbeelden berekening werkelijk rendement" and the questions on the form
"Opgaaf werkelijk rendement". Their addresses are in app/tax_rules.py.
"""

import pytest

from app import box3
from app.box3 import ActualReturn, PositionYear, Wealth
from app.tax_rules import NETHERLANDS_2026


@pytest.mark.parametrize(
    ("wealth", "taxable_return", "base", "taxed_base", "share", "income", "tax"),
    [
        (Wealth(savings_eur=150_000), 1_920, 150_000, 90_643, 0.6042, 1_160, 417),
        (
            # Investments of 75 000 and a second home of 200 000.
            Wealth(150_000, investments_eur=75_000, other_eur=200_000, debts_eur=100_000),
            15_822, 328_800, 269_443, 0.8194, 12_964, 4_667,
        ),
        (
            # The partner who declares the whole base.
            Wealth(5_000, investments_eur=96_570, other_eur=250_000, has_partner=True),
            20_858, 351_570, 232_856, 0.6623, 13_814, 4_973,
        ),
    ],
)  # fmt: skip
def test_the_notional_return_of_the_official_examples(
    wealth: Wealth, taxable_return: float, base: float, taxed_base: float, share: float,
    income: float, tax: float,
) -> None:  # fmt: skip
    result = box3.notional_return(wealth, NETHERLANDS_2026)
    assert (
        result.taxable_return_eur, result.base_eur, result.taxed_base_eur, result.share,
        result.income_eur, result.tax_eur,
    ) == (taxable_return, base, taxed_base, share, income, tax)  # fmt: skip


def test_the_threshold_of_the_debts_doubles_with_a_partner() -> None:
    wealth = Wealth(150_000, 75_000, 200_000, 100_000, has_partner=True)
    result = box3.notional_return(wealth, NETHERLANDS_2026)
    assert result.deductible_debts_eur == 92_400
    assert (result.debts_return_eur, result.taxable_return_eur) == (2_495, 15_925)
    assert result.taxed_base_eur == 213_886


@pytest.mark.parametrize(
    "wealth", [Wealth(), Wealth(savings_eur=59_357), Wealth(investments_eur=10, debts_eur=90_000)]
)
def test_nothing_is_due_up_to_the_allowance(wealth: Wealth) -> None:
    result = box3.notional_return(wealth, NETHERLANDS_2026)
    assert (result.taxed_base_eur, result.income_eur, result.tax_eur) == (0, 0, 0)


def test_the_actual_return_of_the_official_example() -> None:
    """Purchases of 1 200, Sales of 3 000, dividends of 700, interest received and paid."""
    year = PositionYear(start_eur=150_000, end_eur=160_000, bought_eur=1_200, sold_eur=3_000)
    assert year.change_eur == 11_800
    result = ActualReturn(
        changes_eur=year.change_eur,
        income_eur=700,
        savings_interest_eur=2_000,
        debt_interest_eur=1_500,
    )
    assert result.total_eur == 13_000


@pytest.mark.parametrize(
    ("year", "change"),
    [
        (PositionYear(0, 110, 100, 0), 10),  # bought on 1 May for 100
        (PositionYear(100, 0, 0, 120), 20),  # sold for 120
    ],
)
def test_a_purchase_or_a_sale_during_the_year_is_no_return(
    year: PositionYear, change: float
) -> None:
    assert year.change_eur == change


def test_a_negative_actual_return_counts_as_zero() -> None:
    result = ActualReturn(changes_eur=-1_200, savings_interest_eur=800)
    assert (result.total_eur, result.taxed_eur) == (-400, 0)
    assert box3.actual_tax(result, NETHERLANDS_2026) == 0


def test_the_actual_return_has_no_allowance() -> None:
    result = ActualReturn(changes_eur=-300, savings_interest_eur=1_000)
    assert box3.actual_tax(result, NETHERLANDS_2026) == 252  # 36 % of 700


def test_foreign_tax_lowers_the_tax_to_zero_at_most() -> None:
    """The Dutch dividend tax, an advance payment, can be paid back; a foreign tax cannot."""
    assert box3.after_credits(100, foreign_credit_eur=30, dutch_withheld_eur=20) == (30, 50)
    assert box3.after_credits(10, foreign_credit_eur=30, dutch_withheld_eur=20) == (10, -20)


def test_the_british_treaty_rate_is_known() -> None:
    """Its page has no country code in the official list, unlike the others."""
    assert NETHERLANDS_2026.treaty_rates["GB"] == 0.10
