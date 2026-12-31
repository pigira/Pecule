"""The Dutch tax on wealth ("box 3"): pure functions, no I/O, no database.

Both returns that the report compares, and the two methods of the Notional return until 2022. The
rates are in tax_rules.py. The Notional return is rounded at each step to whole euros, like the
worked examples of the Belastingdienst: to the advantage of the taxpayer, but for the return on the
debts from 2022 to 2025, to the nearest euro.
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


def round_nearest(value: float) -> int:
    return round_down(value + 0.5)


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
    # taxable_return / base, for the years that tax the base at that rate. None: `share` is used.
    rate: float | None
    income_eur: float
    tax_eur: float


def notional_return(
    wealth: Wealth, rules: DutchRules, *, declared_part: float = 1
) -> NotionalReturn:
    """By kind of wealth. With a partner, for both together: how they share it does not change the
    total, but for the rounding. `declared_part`: what one of them declares, when it is not all."""
    savings, assets, debts, base = _base(wealth, rules)
    savings_return = round_down(savings * rules.savings_rate)
    assets_return = round_down(assets * rules.assets_rate)
    round_debts = round_up if rules.rounds_debts_up else round_nearest
    debts_return = round_debts(debts * rules.debts_rate)
    taxable_return = savings_return + assets_return - debts_return

    allowance = rules.allowance_eur * wealth.persons
    taxed_base = max(base - allowance, 0) * declared_part
    share = _cut(safe_ratio(taxed_base, base), rules)
    rate = None
    if rules.applies_rate_to_base:
        rate = _cut(safe_ratio(max(taxable_return, 0), base), rules)
        income = round_down(taxed_base * rate)
    else:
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
        rate=rate,
        income_eur=income,
        tax_eur=round_down(income * rules.tax_rate),
    )


def _base(wealth: Wealth, rules: DutchRules) -> tuple[int, int, int, int]:
    """Savings, other assets, debts above the threshold, and the net wealth they make."""
    savings = round_down(wealth.savings_eur)
    assets = round_down(wealth.investments_eur + wealth.other_eur)
    debts = round_up(max(wealth.debts_eur - rules.debt_threshold_eur * wealth.persons, 0.0))
    return savings, assets, debts, max(savings + assets - debts, 0)


def _cut(ratio: float, rules: DutchRules) -> float:
    """To the decimals that a percentage has in that year."""
    if rules.percent_decimals is None:
        return ratio
    scale = 10 ** (rules.percent_decimals + 2)
    return round_down(ratio * scale) / scale


@dataclass(frozen=True)
class BracketStep:
    amount_eur: float  # the part of the base that falls in the bracket
    rate: float
    return_eur: float


@dataclass(frozen=True)
class OldReturn:
    """The Notional return by brackets. With a partner, `steps` and what is named "per person" are
    for one of them, and the rest for both together."""

    persons: int
    base_eur: float
    allowance_eur: float
    taxed_base_eur: float
    steps: tuple[BracketStep, ...]  # one per bracket, even empty
    income_per_person_eur: float
    income_eur: float
    tax_eur: float

    @property
    def base_per_person_eur(self) -> float:
        return self.taxed_base_eur / self.persons


def old_return(wealth: Wealth, rules: DutchRules) -> OldReturn | None:
    """None: a year without the old method. Partners may share the base as they wish. Two equal
    parts are taken: the brackets are per person and their rates rise, so that no other split is
    lower."""
    method = rules.old_method
    if method is None:
        return None
    *_, base = _base(wealth, rules)
    allowance = rules.allowance_eur * wealth.persons
    taxed_base = max(base - allowance, 0)
    per_person = taxed_base / wealth.persons
    steps, floor = [], 0.0
    for ceiling, rate in (*method.brackets, (math.inf, method.top_rate)):
        amount = max(min(per_person, ceiling) - floor, 0.0)
        steps.append(BracketStep(amount, rate, amount * rate))
        floor = ceiling
    income = round_down(sum(step.return_eur for step in steps))
    return OldReturn(
        persons=wealth.persons,
        base_eur=base,
        allowance_eur=allowance,
        taxed_base_eur=taxed_base,
        steps=tuple(steps),
        income_per_person_eur=income,
        income_eur=income * wealth.persons,
        tax_eur=round_down(income * rules.tax_rate) * wealth.persons,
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
