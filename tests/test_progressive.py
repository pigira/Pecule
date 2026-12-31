"""The Progressive scale: pure maths. The expected amounts are typed from the official sources
named beside them (DECISIONS.md), not from the app."""

from datetime import date

import pytest

from app import progressive, tax_rules, taxation
from app.calc import Split, UnitFee
from app.taxation import Disposal, PoolMovement, Purchase

YEARS = [2020, 2021, 2022, 2023, 2024, 2025]


def scale_of(year: int) -> tax_rules.ProgressiveScale:
    rules = tax_rules.rules_of("fr", year)
    assert isinstance(rules, tax_rules.FrenchRules) and rules.scale
    return rules.scale


@pytest.mark.parametrize(
    ("year", "income", "parts", "is_couple", "expected"),
    [
        # 2020, 2022 and 2024: no worked example could be opened. The method of the brochures,
        # "R x rate - N x constant", with the constants of the calculator of the tax authority:
        # 54 000 x 11 % - 3 x 1 109.24, 1 185.47 and 1 264.67.
        (2020, 54_000, 3, True, 2_612.28),
        (2022, 54_000, 3, True, 2_383.59),
        (2024, 54_000, 3, True, 2_145.99),
        # economie.gouv.fr, "Comment calculer votre impôt d'après le barème", income of 2021.
        (2021, 32_000, 1, False, 3_522),
        (2021, 55_950, 3, True, 2_780),
        # Brochure pratique 2024, page 363.
        (2023, 54_000, 3, True, 2_213),
        # Service-Public F1419.
        (2025, 30_000, 1, False, 2_103.99),
        (2025, 60_000, 2, True, 4_207.98),
        (2025, 90_000, 2, True, 13_207.98),
        (2025, 60_000, 2.5, True, 3_410),
        # The advantage of the parts is capped at 1 807 per half part.
        (2025, 90_000, 2.5, True, 11_400.98),
        (2025, 90_000, 3, True, 9_593.98),
    ],
)
def test_the_official_examples(
    year: int, income: float, parts: float, is_couple: bool, expected: float
) -> None:
    household = progressive.Household(income, is_couple, parts)
    tax = progressive.tax_before_relief(household, income, scale_of(year))
    assert tax == pytest.approx(expected, abs=0.5)


@pytest.mark.parametrize(
    ("year", "constants"),
    [
        (2020, (1109.24, 5994.14, 14080.90, 20405.78)),
        (2021, (1124.75, 6078.05, 14278.00, 20691.44)),
        (2022, (1185.47, 6406.29, 15048.99, 21808.75)),
        (2023, (1242.34, 6713.77, 15771.28, 22855.52)),
        (2024, (1264.67, 6834.52, 16055.05, 23266.81)),
        (2025, (1276.00, 6896.01, 16199.48, 23476.16)),
    ],
)
def test_each_bracket_of_each_year(year: int, constants: tuple[float, ...]) -> None:
    """The direct method of the official calculator: income x rate - constant."""
    incomes = zip((20_000, 50_000, 120_000, 300_000), (0.11, 0.30, 0.41, 0.45), constants,
                  strict=True)  # fmt: skip
    for income, rate, constant in incomes:
        household = progressive.Household(income, False, 1)
        tax = progressive.tax_before_relief(household, income, scale_of(year))
        assert tax == pytest.approx(income * rate - constant, abs=0.01)


@pytest.mark.parametrize(
    ("year", "is_couple", "tax", "expected"),
    [
        (2023, True, 2_140, 1_664),  # Brochure pratique 2024, page 363
        (2025, False, 1_400, 1_136.50),  # Service-Public F34328
        (2025, True, 2_800, 2_584),
        # From these amounts on (Brochure pratique 2024, page 64), nothing is taken off.
        (2020, False, 1_722, 1_722),
        (2020, True, 2_849, 2_849),
        (2021, False, 1_746, 1_746),
        (2021, True, 2_889, 2_889),
        (2022, False, 1_841, 1_841),
        (2022, True, 3_046, 3_046),
        # Never below zero.
        (2024, False, 500, 0),
        # 889 - 45.25 % of 1 000, and 1 470 - 45.25 % of 2 000.
        (2024, False, 1_000, 563.50),
        (2024, True, 2_000, 1_435),
    ],
)
def test_the_relief_of_small_taxes(year: int, is_couple: bool, tax: float, expected: float) -> None:
    assert progressive.after_relief(tax, is_couple, scale_of(year)) == pytest.approx(
        expected, abs=0.5
    )


@pytest.mark.parametrize(
    ("year", "cap"), [(2020, 1570), (2021, 1592), (2022, 1678), (2023, 1759), (2024, 1791)]
)
def test_the_cap_of_the_parts(year: int, cap: float) -> None:
    def tax(parts: float) -> float:
        return progressive.tax_before_relief(
            progressive.Household(200_000, True, parts), 200_000, scale_of(year)
        )

    assert tax(2) - tax(2.5) == pytest.approx(cap)
    assert tax(2) - tax(2.25) == pytest.approx(cap / 2)


# ---- the holding period ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("bought", "sold", "rate"),
    [
        (date(2015, 3, 1), date(2024, 3, 1), 0.65),
        (date(2016, 3, 1), date(2024, 3, 1), 0.65),  # eight years to the day
        (date(2016, 3, 2), date(2024, 3, 1), 0.50),
        (date(2017, 12, 31), date(2020, 1, 1), 0.50),
        (date(2018, 1, 1), date(2028, 1, 1), 0),  # too late, however long
        (date(2016, 2, 29), date(2024, 2, 28), 0.50),
        (date(2016, 2, 29), date(2024, 2, 29), 0.65),
    ],
)
def test_the_allowance_of_a_holding_period(bought: date, sold: date, rate: float) -> None:
    assert progressive.holding_rate(bought, sold, scale_of(2024)) == rate


def test_losses_lower_the_gains_without_an_allowance_first() -> None:
    """As the taxpayer may choose (Conseil d'État, 12 November 2015)."""
    gains = [(1_000, 0.65), (400, 0.50), (300, 0.0)]
    assert progressive.holding_allowance(gains, 0) == pytest.approx(650 + 200)
    # 300 off the first, 100 off the one at 50 %.
    assert progressive.holding_allowance(gains, 400) == pytest.approx(650 + 150)
    assert progressive.holding_allowance(gains, 1_200) == pytest.approx(0.65 * 500)
    assert progressive.holding_allowance(gains, 5_000) == 0


def pool(*contents: tuple[date, object]) -> list[PoolMovement]:
    return [PoolMovement(i, day, content) for i, (day, content) in enumerate(contents)]  # type: ignore[arg-type]


def parts(sale: taxation.TaxableSale) -> list[tuple[date, float]]:
    return [(part.day, part.quantity) for part in sale.consumed]


def test_a_sale_takes_the_oldest_shares_first() -> None:
    old, new, sold, later = date(2015, 1, 5), date(2019, 1, 5), date(2022, 1, 5), date(2023, 1, 5)
    sales = taxation.taxable_sales(
        pool(
            (old, Purchase(10, 100)),
            (new, Purchase(10, 300)),
            (sold, Disposal(4, 100)),
            (later, Disposal(10, 300)),
        )
    )
    assert parts(sales[2]) == [(old, 4)]
    assert parts(sales[3]) == [(old, 6), (new, 4)]
    # The gain still follows the average price: 300 - 10 x 20.
    assert sales[3].gain_eur == pytest.approx(100)


def test_splits_and_fees_in_units_change_every_purchase_alike() -> None:
    old, new, sold = date(2015, 1, 5), date(2019, 1, 5), date(2023, 1, 5)
    sales = taxation.taxable_sales(
        pool(
            (old, Purchase(10, 100)),
            (new, Purchase(10, 300)),
            (date(2020, 1, 1), Split(2)),
            (date(2021, 1, 1), UnitFee(4)),
            (sold, Disposal(27, 900)),
        )
    )
    # 20 + 20 shares, of which the fee leaves nine tenths.
    [(first, a), (second, b)] = parts(sales[4])
    assert (first, second) == (old, new)
    assert (a, b) == pytest.approx((18, 9))


def test_a_split_changes_the_purchases_of_its_listing_only() -> None:
    old, new, sold = date(2015, 1, 5), date(2019, 1, 5), date(2023, 1, 5)
    sales = taxation.taxable_sales(
        [
            PoolMovement("a", old, Purchase(10, 100), listing=1),
            PoolMovement("b", new, Purchase(10, 300), listing=2),
            PoolMovement("split", date(2020, 1, 1), Split(2), listing=1),
            PoolMovement("sold", sold, Disposal(20, 900), listing=1),
        ]
    )
    assert parts(sales["sold"]) == [(old, 20)]


def test_a_split_after_a_sale_of_shares_bought_on_another_listing() -> None:
    old, new, sold = date(2015, 1, 5), date(2019, 1, 5), date(2020, 1, 5)
    sales = taxation.taxable_sales(
        [
            PoolMovement("a", old, Purchase(10, 100), listing=1),
            PoolMovement("b", new, Purchase(10, 300), listing=2),
            # Takes the ten shares bought on the first listing, where ten are still held.
            PoolMovement("sold", sold, Disposal(10, 500), listing=2),
            PoolMovement("split", date(2021, 1, 1), Split(2), listing=1),
            PoolMovement("last", date(2022, 1, 5), Disposal(20, 900), listing=1),
        ]
    )
    assert parts(sales["last"]) == [(new, 20)]
