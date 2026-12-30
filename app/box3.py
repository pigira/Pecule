"""The Dutch tax on wealth ("box 3"): pure functions, no I/O, no database.

Both returns that the report compares. The rates are in tax_rules.py. Like the worked examples of
the Belastingdienst, the Notional return is rounded at each step to whole euros, always to the
advantage of the taxpayer.
"""

import math
from dataclasses import dataclass

from app.calc import safe_ratio
from app.tax_rules import DutchRules

# 1920.0000000000002 is 1920: a float residue must not cost a euro.
_RESIDUE = 1e-6


def round_down(value: float) -> int:
    return math.floor(value + _RESIDUE)


def round_up(value: float) -> int:
    return math.ceil(value - _RESIDUE)


@dataclass(frozen=True)
class Wealth:
    """What is held and owed on 1 January, by both partners when there are two."""

    savings_eur: float = 0.0
    investments_eur: float = 0.0
    other_eur: float = 0.0
    debts_eur: float = 0.0
    has_partner: bool = False

    @property
    def persons(self) -> int:
        return 2 if self.has_partner else 1


@dataclass(frozen=True)
class NotionalReturn:
    """Each step, in the order of the official examples."""

    savings_return_eur: float
    assets_return_eur: float  # investments and other assets
    deductible_debts_eur: float  # above the threshold
    debts_return_eur: float
    taxable_return_eur: float
    base_eur: float
    allowance_eur: float
    taxed_base_eur: float
    share: float  # taxed_base / base
    income_eur: float
    tax_eur: float


def notional_return(wealth: Wealth, rules: DutchRules) -> NotionalReturn:
    """With a partner, for both together: how they share it does not change the total, but for
    the rounding."""
    savings = round_down(wealth.savings_eur)
    assets = round_down(wealth.investments_eur + wealth.other_eur)
    debts = round_up(max(wealth.debts_eur - rules.debt_threshold_eur * wealth.persons, 0.0))
    savings_return = round_down(savings * rules.savings_rate)
    assets_return = round_down(assets * rules.assets_rate)
    debts_return = round_up(debts * rules.debts_rate)
    taxable_return = savings_return + assets_return - debts_return

    base = max(savings + assets - debts, 0)
    allowance = rules.allowance_eur * wealth.persons
    taxed_base = max(base - allowance, 0)
    share = round_down(safe_ratio(taxed_base, base) * 10_000) / 10_000
    income = round_down(max(taxable_return, 0) * share)
    return NotionalReturn(
        savings_return_eur=savings_return,
        assets_return_eur=assets_return,
        deductible_debts_eur=debts,
        debts_return_eur=debts_return,
        taxable_return_eur=taxable_return,
        base_eur=base,
        allowance_eur=allowance,
        taxed_base_eur=taxed_base,
        share=share,
        income_eur=income,
        tax_eur=round_down(income * rules.tax_rate),
    )


@dataclass(frozen=True)
class PositionYear:
    """What happened to a Position between 1 January and 31 December. Fees are left out: the
    Dutch rules do not deduct them."""

    start_eur: float
    end_eur: float
    bought_eur: float
    sold_eur: float

    @property
    def change_eur(self) -> float:
        """Realized or not. What was paid in is no gain, what was taken out is no loss."""
        return self.end_eur - self.start_eur - self.bought_eur + self.sold_eur


@dataclass(frozen=True)
class ActualReturn:
    changes_eur: float = 0.0  # of all the Positions
    income_eur: float = 0.0  # what the Envelopes received, gross
    savings_interest_eur: float = 0.0  # with the FX result of the accounts: may be negative
    other_return_eur: float = 0.0
    debt_interest_eur: float = 0.0  # the only cost that is deducted

    @property
    def total_eur(self) -> float:
        return (
            self.changes_eur
            + self.income_eur
            + self.savings_interest_eur
            + self.other_return_eur
            - self.debt_interest_eur
        )

    @property
    def taxed_eur(self) -> float:
        """Never negative, and a loss is not carried to another year. No allowance."""
        return max(round_down(self.total_eur), 0)


def actual_tax(result: ActualReturn, rules: DutchRules) -> float:
    return round_down(result.taxed_eur * rules.tax_rate)


def after_credits(
    tax_eur: float, *, foreign_credit_eur: float, dutch_withheld_eur: float
) -> tuple[float, float]:
    """The foreign credit that is used, at most the tax, and what is left to pay. Negative: to be
    paid back, which only the Dutch dividend tax can be."""
    used = min(max(foreign_credit_eur, 0.0), tax_eur)
    return used, tax_eur - used - dutch_withheld_eur
