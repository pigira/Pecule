"""The main home in the Dutch income tax ("box 1"), and an estimate of the tax it saves: pure
functions, no I/O, no database.

Each amount to declare is rounded once to whole euros, to the advantage of the taxpayer: what is
added to the income goes down, what is deducted goes up. The rates are in tax_rules.py.
"""

import math
from dataclasses import dataclass
from datetime import date

from app.box3 import round_down, round_up
from app.loans import INTEREST_ONLY
from app.tax_rules import HomeRules, IncomeTaxRules

# How long the interest of a Loan can be deducted, and within which it must be repaid.
MAX_DEDUCTIBLE_MONTHS = 360

# Below, one Partner split is as good as another: the incomes are only estimates.
REAL_DIFFERENCE_EUR = 50


def notional_amount(woz_eur: float, rules: HomeRules) -> float:
    """Of a full year, not rounded. The rate of a bracket applies to the whole value."""
    if woz_eur > rules.threshold_eur:
        return rules.threshold_amount_eur + (woz_eur - rules.threshold_eur) * rules.rate_above
    return woz_eur * next(rate for limit, rate in rules.brackets if woz_eur <= limit)


def days_as_home(start: date, year: int) -> tuple[int, int]:
    """The days that count, and those of the year. The day of the registration does not count: in
    the official example, one on 15 September gives 107 days."""
    first, last = date(year, 1, 1), date(year, 12, 31)
    total = (last - first).days + 1
    if start <= first:
        return total, total
    return max((last - start).days, 0), total


def is_repaid_in_time(repayment_type: str, months: int) -> bool:
    """Whether the terms of a Loan give the right to deduct its interest: fully repaid within 360
    months, at least as fast as with constant instalments."""
    return repayment_type != INTEREST_ONLY and months <= MAX_DEDUCTIBLE_MONTHS


@dataclass(frozen=True)
class HomeBalance:
    """The Home balance of a year in whole euros: the whole Property, or the share of one owner."""

    notional_eur: int | None  # None: the WOZ value is not known
    interest_eur: int
    costs_eur: int
    small_debt_rate: float

    @property
    def balance_eur(self) -> int | None:
        if self.notional_eur is None:
            return None
        return self.notional_eur - self.interest_eur - self.costs_eur

    @property
    def small_debt_deduction_eur(self) -> int:
        """For no or a small home debt: a part of a positive balance. To the nearest euro, as in
        the three official examples."""
        return int(max(self.balance_eur or 0, 0) * self.small_debt_rate + 0.5)

    @property
    def declared_eur(self) -> int | None:
        """What is added to the income; negative, what lowers it."""
        balance = self.balance_eur
        return None if balance is None else balance - self.small_debt_deduction_eur


def home_balance(
    *,
    notional_eur: float | None,
    interest_eur: float,
    costs_eur: float,
    rules: HomeRules,
    share_pct: float = 100.0,
) -> HomeBalance:
    """From the amounts of the whole Property, not rounded."""
    ratio = share_pct / 100
    return HomeBalance(
        None if notional_eur is None else round_down(notional_eur * ratio),
        round_up(interest_eur * ratio),
        round_up(costs_eur * ratio),
        rules.small_debt_rate,
    )


# ---- the tax it saves ----------------------------------------------------------------------


def taxable_income(gross_eur: float, scheme_pct: float, rules: HomeRules) -> float:
    """The Work income after the expat scheme, whose part of the gross amount is not taxed."""
    covered = min(gross_eur, rules.income_tax.expat_limit_eur)
    return gross_eur - covered * scheme_pct / 100


def to_nearest(amount_eur: float) -> int:
    """An estimate is shown in whole euros, in nobody's favour."""
    return math.floor(amount_eur + 0.5)


def home_saving(
    income_eur: float, home: HomeBalance, rules: HomeRules, part_pct: float = 100.0
) -> float:
    """The tax without the Home balance, minus the tax with this part of it. Not rounded; below
    zero when the balance adds to the income. `income_eur` is the taxable Work income."""
    tax_rules, ratio = rules.income_tax, part_pct / 100
    deducted = (home.interest_eur + home.costs_eur) * ratio
    with_home = _tax(income_eur, (home.declared_eur or 0) * ratio, deducted, tax_rules)
    return _tax(income_eur, 0.0, 0.0, tax_rules) - with_home


def _tax(work_eur: float, home_eur: float, deducted_eur: float, rules: IncomeTaxRules) -> float:
    """What is left to pay on both incomes, after the credits."""
    income = work_eur + home_eur
    tax, start = 0.0, 0.0
    for limit, rate in (*rules.brackets, (math.inf, rules.top_rate)):
        tax += max(min(income, limit) - start, 0.0) * rate
        start = limit
    # The interest and the costs only, before the notional amount (article 2.10, 2 and 3).
    limited = min(max(income + deducted_eur - rules.top_from_eur, 0.0), deducted_eur)
    tax += limited * rules.deduction_cut
    # Article 8.8: the credits never exceed the tax. This is why the labour credit is needed,
    # though the Home balance does not change it.
    return max(tax - _general_credit(income, rules) - _labour_credit(work_eur, rules), 0.0)


def _general_credit(income_eur: float, rules: IncomeTaxRules) -> float:
    rate, start = rules.general_credit_fall
    return max(rules.general_credit_eur - max(income_eur - start, 0.0) * rate, 0.0)


def _labour_credit(work_eur: float, rules: IncomeTaxRules) -> float:
    credit = 0.0
    for rate, start, highest in rules.labour_credit:
        credit = min(credit + max(work_eur - start, 0.0) * rate, highest)
    rate, start = rules.labour_credit_fall
    return max(credit - max(work_eur - start, 0.0) * rate, 0.0)


@dataclass(frozen=True)
class PartnerSplit:
    """One Partner split, and the tax that both partners save together."""

    owner_pct: int
    exact_eur: float

    @property
    def partner_pct(self) -> int:
        return 100 - self.owner_pct

    @property
    def saving_eur(self) -> int:
        return to_nearest(self.exact_eur)


@dataclass(frozen=True)
class SplitComparison:
    all_owner: PartnerSplit
    all_partner: PartnerSplit
    best: PartnerSplit
    is_tied: bool  # another split saves as much as the best one
    difference_eur: float  # between the best split and the worst one

    @property
    def makes_no_difference(self) -> bool:
        return self.difference_eur < REAL_DIFFERENCE_EUR


def compare_splits(
    owner_eur: float, partner_eur: float, home: HomeBalance, rules: HomeRules
) -> SplitComparison:
    """Every split in whole percents. Among those that save the same, one of both ends is the best:
    it is the simplest."""
    splits = [
        PartnerSplit(
            pct,
            # Without the residues of the floats: two equal savings must compare as equal.
            round(
                home_saving(owner_eur, home, rules, pct)
                + home_saving(partner_eur, home, rules, 100 - pct),
                6,
            ),
        )
        for pct in range(101)
    ]
    savings = [split.exact_eur for split in splits]
    return SplitComparison(
        all_owner=splits[100],
        all_partner=splits[0],
        best=max(splits, key=_preference),
        is_tied=savings.count(max(savings)) > 1,
        difference_eur=max(savings) - min(savings),
    )


def _preference(split: PartnerSplit) -> tuple[float, bool, int]:
    return split.exact_eur, split.owner_pct in (0, 100), split.owner_pct
