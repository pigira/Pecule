"""The main home in the Dutch income tax ("box 1"): pure functions, no I/O, no database.

Each amount is rounded once to whole euros, to the advantage of the taxpayer: what is added to the
income goes down, what is deducted goes up. The rates are in tax_rules.py.
"""

from dataclasses import dataclass
from datetime import date

from app.box3 import round_down, round_up
from app.loans import INTEREST_ONLY
from app.tax_rules import HomeRules

# How long the interest of a Loan can be deducted, and within which it must be repaid.
MAX_DEDUCTIBLE_MONTHS = 360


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
