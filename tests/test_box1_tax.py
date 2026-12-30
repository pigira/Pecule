"""The tax that the Home balance saves, and the Partner split. GitHub issue #101. Every expected
amount is worked out by hand from the rates of the year, in the comments."""

import pytest

from app import box1
from app.box1 import HomeBalance
from app.tax_rules import HOME_RULES

RULES_2026, RULES_2027 = HOME_RULES[2026], HOME_RULES[2027]


def balance(interest: int, notional: int = 0, costs: int = 0) -> HomeBalance:
    return HomeBalance(notional, interest, costs, RULES_2027.small_debt_rate)


TEN_THOUSAND = balance(10_000)


@pytest.mark.parametrize(
    ("income", "saved"),
    [
        (50_000, 4_436.00),  # 38.02 %, and 6.34 % of the general tax credit
        (120_000, 3_802.00),  # 49.50 % limited to 38.02 %; no credit at either income
        # Crosses the last bracket and the end of the credit, both at 80,819:
        # 38.02 % of 10,000, and the credit of 75,000: 3,164 - 6.34 % x 44,090 = 368.69.
        (85_000, 4_170.69),
        # Crosses the first bracket: 5,663 x 38.02 % + 4,337 x 35.84 % + 634.
        (45_000, 4_341.45),
        # Crosses the start of the fall of the credit: 3,584 + 6.34 % x 4,090.
        (35_000, 3_843.31),
        # The credits cannot exceed the tax: 7,168 - 3,164 - 3,320.06 was left to pay.
        (20_000, 683.94),
        (0, 0),
    ],
)
def test_the_saving_of_2027(income: float, saved: float) -> None:
    assert box1.home_saving(income, TEN_THOUSAND, RULES_2027) == pytest.approx(saved, abs=0.005)


@pytest.mark.parametrize(("income", "saved"), [(50_000, 4_395.80), (120_000, 3_756.00)])
def test_the_saving_of_2026(income: float, saved: float) -> None:
    """37.56 % and 6.398 %."""
    assert box1.home_saving(income, TEN_THOUSAND, RULES_2026) == pytest.approx(saved, abs=0.005)


def test_the_limit_applies_to_the_interest_and_costs_before_the_notional_amount() -> None:
    """49.50 % of 12,280, minus 11.48 % of the 13,260 deducted, not of the 12,280."""
    home = balance(11_000, notional=980, costs=2_260)
    assert box1.home_saving(120_000, home, RULES_2027) == pytest.approx(4_556.35, abs=0.005)


def test_a_balance_above_zero_costs_tax() -> None:
    """1,000 minus the deduction for a small debt of 671: 329 x 44.36 %."""
    home = balance(0, notional=1_000)
    assert box1.home_saving(50_000, home, RULES_2027) == pytest.approx(-145.94, abs=0.005)


@pytest.mark.parametrize(
    ("rules", "gross", "scheme", "taxable"),
    [
        (RULES_2026, 100_000, 30, 70_000),
        (RULES_2027, 100_000, 27, 73_000),
        (RULES_2027, 100_000, 0, 100_000),
        (RULES_2026, 300_000, 30, 221_400),  # 30 % of 262,000
        (RULES_2027, 300_000, 27, 226_290),  # 27 % of 273,000
    ],
)
def test_the_expat_scheme_stops_at_its_limit(rules, gross, scheme, taxable) -> None:
    assert box1.taxable_income(gross, scheme, rules) == pytest.approx(taxable)


def test_the_best_split_may_be_between_both_ends() -> None:
    """45,000 each and -20,000: 10,000 each saves twice 4,341.45. All for one saves
    5,663 x 44.36 % + 8,427 x 42.18 % + 5,910 x 35.84 %."""
    found = box1.compare_splits(45_000, 45_000, balance(20_000), RULES_2027)
    assert found.all_owner.saving_eur == found.all_partner.saving_eur == 8_185
    assert found.best.saving_eur == 8_683
    assert 0 < found.best.owner_pct < 100
    assert found.best.owner_pct + found.best.partner_pct == 100
    assert not found.makes_no_difference


def test_the_best_split_is_the_simplest_of_those_that_save_the_same() -> None:
    found = box1.compare_splits(200_000, 200_000, TEN_THOUSAND, RULES_2027)
    assert (found.best.owner_pct, found.best.saving_eur) == (100, 3_802)
    assert found.makes_no_difference


def test_both_ends_may_save_the_same_and_more_than_between_them() -> None:
    """85,000 each: 38.02 % down to 80,819, then 44.36 %. Two halves use the lower rate twice:
    4,170.69 against 2 x (4,181 x 38.02 % + 819 x 44.36 %)."""
    found = box1.compare_splits(85_000, 85_000, TEN_THOUSAND, RULES_2027)
    assert found.all_owner.saving_eur == found.all_partner.saving_eur == found.best.saving_eur
    assert found.is_tied and not found.makes_no_difference
    alone = box1.compare_splits(50_000, 120_000, TEN_THOUSAND, RULES_2027)
    assert not alone.is_tied


@pytest.mark.parametrize("home", [TEN_THOUSAND, balance(40_000, 980, 5_000), balance(0, 9_000)])
def test_the_best_split_is_never_worse_than_either_end(home: HomeBalance) -> None:
    incomes = [0, 15_000, 32_000, 41_000, 79_000, 88_000, 150_000]
    for owner in incomes:
        for partner in incomes:
            found = box1.compare_splits(owner, partner, home, RULES_2027)
            ends = (found.all_owner.saving_eur, found.all_partner.saving_eur)
            assert found.best.saving_eur >= max(ends)
            gap = found.all_owner.exact_eur - found.all_partner.exact_eur
            assert found.difference_eur >= abs(gap)


@pytest.mark.parametrize(
    ("interest", "difference", "is_even"), [(772, 48.94, True), (789, 50.02, False)]
)
def test_no_real_difference_below_50_euros(interest: int, difference: float, is_even: bool) -> None:
    """44.36 % for one, 38.02 % for the other: 6.34 % apart."""
    found = box1.compare_splits(50_000, 120_000, balance(interest), RULES_2027)
    assert found.difference_eur == pytest.approx(difference, abs=0.005)
    assert found.makes_no_difference == is_even
