"""The two Dutch computations, against the worked examples of the Belastingdienst.

Notional return: "Hoe is het box 3-inkomen op mijn voorlopige aanslag 2026 berekend?".
Actual return: "Rekenvoorbeelden berekening werkelijk rendement" and the questions on the form
"Opgaaf werkelijk rendement". Their addresses are in app/tax_rules.py.
"""

from dataclasses import replace

import pytest

from app import box3
from app.box3 import ActualReturn, PositionYear, Wealth
from app.tax_rules import NETHERLANDS, NETHERLANDS_2026, DutchRules, rules_of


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


# ---- 2020 to 2025 ------------------------------------------------------------------------


def dutch(year: int) -> DutchRules:
    rules = rules_of(NETHERLANDS, year)
    assert isinstance(rules, DutchRules)
    return rules


def old_return(wealth: Wealth, rules: DutchRules) -> box3.OldReturn:
    result = box3.old_return(wealth, rules)
    assert result is not None
    return result


@pytest.mark.parametrize(
    ("year", "wealth", "declared_part", "debts_return", "income", "tax"),
    [
        # The new method of 2021 and 2022, whichever one the report keeps.
        (2021, Wealth(350_000, other_eur=250_000, debts_eur=90_000), 1, 2_136, 10_931, 3_388),
        (2022, Wealth(150_000), 1, 0, 0, 0),
        (2022, Wealth(350_000, 50_000, has_partner=True), 0.5, 0, 1_032, 319),
        (2022, Wealth(100_000, 150_000, debts_eur=50_000, has_partner=True), 1, 994, 3_717, 1_152),
        (2023, Wealth(150_000), 1, 0, 855, 273),
        (2023, Wealth(350_000, has_partner=True), 0.5, 0, 1_085, 347),
        (2023, Wealth(100_000, 150_000, 0, 50_000, True), 1, 1_063, 4_088, 1_308),
        (2024, Wealth(150_000), 1, 0, 1_339, 482),
        (2024, Wealth(150_000, has_partner=True), 0.5, 0, 259, 93),
        (2024, Wealth(150_000, 75_000, 200_000, 100_000), 1, 2_513, 13_437, 4_837),
        (2024, Wealth(150_000, 75_000, 200_000, 100_000, True), 0.5, 2_417, 5_372, 1_933),
        (2024, Wealth(5_000, 7_498, 250_000, has_partner=True), 1, 0, 8_838, 3_181),
        (2025, Wealth(150_000), 1, 0, 1_264, 455),
        (2025, Wealth(150_000, has_partner=True), 0.5, 0, 237, 85),
        (2025, Wealth(150_000, 75_000, 200_000, 100_000), 1, 2_597, 12_885, 4_638),
        (2025, Wealth(150_000, 75_000, 200_000, 100_000, True), 0.5, 2_495, 5_135, 1_848),
        (2025, Wealth(5_000, 97_376, 250_000, has_partner=True), 1, 0, 13_781, 4_961),
    ],
)  # fmt: skip
def test_the_official_examples_of_the_past_years(
    year: int, wealth: Wealth, declared_part: float, debts_return: float, income: float, tax: float
) -> None:
    """Every example of the pages "Hoe wordt mijn box 3-inkomen over 2021 (to 2025) berekend?". With
    a part of 0.5, each partner declares half of the base: the amounts are those of one of them."""
    result = box3.notional_return(wealth, dutch(year), declared_part=declared_part)
    assert (result.debts_return_eur, result.income_eur, result.tax_eur) == (
        debts_return, income, tax,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("wealth", "income"),
    [
        (Wealth(110_000, 100_000, debts_eur=13_200), 4_091),
        (Wealth(110_000, other_eur=100_000, debts_eur=98_200), 1_901),
    ],
)
def test_the_rate_of_2020_is_not_cut(wealth: Wealth, income: float) -> None:
    """The decree of 28 June 2022, the only source of the new method for 2020, does not cut its
    rate. Its examples (4 091.25 and 1 901.39) are for the figures of 2021."""
    decimals = dutch(2020).percent_decimals
    rules = replace(dutch(2021), percent_decimals=decimals)
    assert box3.notional_return(wealth, rules).income_eur == income


@pytest.mark.parametrize(
    ("wealth", "income", "tax"),
    [
        # The appendix of the "Besluit rechtsherstel box 3" (Staatscourant 2022, 17063) gives
        # 5 450.30 and 1 624.11. Its debts are those above the threshold of 3 200.
        (Wealth(110_000, 100_000, debts_eur=13_200), 5_450, 1_689),
        (Wealth(110_000, other_eur=100_000, debts_eur=98_200), 1_624, 503),
    ],
)
def test_the_old_method_of_the_official_examples(wealth: Wealth, income: float, tax: float) -> None:
    result = old_return(wealth, dutch(2021))
    assert (result.income_eur, result.tax_eur) == (income, tax)


@pytest.mark.parametrize(
    ("year", "steps", "income", "tax"),
    [
        # The three brackets of "Oude methode box 3-inkomen", for a base of 1 100 000 after the
        # allowance: 72 797 x 1.789 % + 932 775 x 4.185 % + 94 428 x 5.28 %, then 30 %.
        (2020, [72_797, 932_775, 94_428], 45_324, 13_597),
        # 50 000 x 1.898 % + 900 000 x 4.501 % + 150 000 x 5.69 %, then 31 %.
        (2021, [50_000, 900_000, 150_000], 49_993, 15_497),
        # 50 650 x 1.818 % + 911 700 x 4.366 % + 137 650 x 5.53 %, then 31 %.
        (2022, [50_650, 911_700, 137_650], 48_337, 14_984),
    ],
)
def test_the_old_method_has_three_brackets(
    year: int, steps: list[float], income: float, tax: float
) -> None:
    rules = dutch(year)
    result = old_return(Wealth(1_100_000 + rules.allowance_eur), rules)
    assert [step.amount_eur for step in result.steps] == steps
    assert (result.income_eur, result.tax_eur) == (income, tax)


def test_the_old_method_gives_each_partner_half_of_the_wealth() -> None:
    """Its brackets are per person. 300 000 - 100 000 = 200 000, so 100 000 each:
    50 000 x 1.898 % + 50 000 x 4.501 % = 3 199.50, then 31 %: 991 each."""
    result = old_return(Wealth(300_000, has_partner=True), dutch(2021))
    assert (result.taxed_base_eur, result.persons, result.base_per_person_eur) == (
        200_000,
        2,
        100_000,
    )
    assert (result.income_per_person_eur, result.income_eur, result.tax_eur) == (
        3_199,
        6_398,
        1_982,
    )


@pytest.mark.parametrize("wealth", [Wealth(), Wealth(50_000), Wealth(10, debts_eur=90_000)])
def test_the_old_method_taxes_nothing_up_to_the_allowance(wealth: Wealth) -> None:
    result = old_return(wealth, dutch(2021))
    assert (result.taxed_base_eur, result.income_eur, result.tax_eur) == (0, 0, 0)


@pytest.mark.parametrize("year", [2023, 2024, 2025, 2026])
def test_there_is_no_old_method_since_2023(year: int) -> None:
    assert box3.old_return(Wealth(500_000), dutch(year)) is None


@pytest.mark.parametrize(
    ("year", "country", "rate"),
    [
        # "Verdragsstaten IB - Ingezetenen" of January 2024 and of January 2025.
        (2024, "US", 0.15), (2024, "IN", 0.15), (2024, "TJ", 0.15), (2024, "TR", 0.20),
        (2025, "US", 0.15), (2025, "IN", 0.15), (2025, "TJ", None), (2025, "AD", 0.15),
        # The edition of 2024 announced it for that year; the next ones say 1 January 2025.
        (2024, "AD", None),
        (2026, "IN", 0.10),
    ],
)  # fmt: skip
def test_the_treaty_rates_are_those_of_the_table_of_each_year(
    year: int, country: str, rate: float | None
) -> None:
    rates = dutch(year).treaty_rates
    assert rates is not None
    assert rates.get(country) == rate


@pytest.mark.parametrize("year", [2020, 2021, 2022, 2023])
def test_a_year_without_its_table_has_no_treaty_rate(year: int) -> None:
    assert dutch(year).treaty_rates is None
