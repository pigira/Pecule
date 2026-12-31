"""The French Progressive scale: the income tax of a household by brackets, and the allowance on
the gains of shares bought before 2018. Pure functions, no I/O, no database. The amounts of each
year are in tax_rules.py."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from app.tax_rules import ProgressiveScale


@dataclass(frozen=True)
class Household:
    income_eur: float  # the Household taxable income, without the investments held in Pécule
    is_couple: bool  # married or in a PACS, taxed together
    parts: float

    @property
    def base_parts(self) -> int:
        """Those of the adults: the advantage of the others is capped."""
        return 2 if self.is_couple else 1


def income_tax(household: Household, income_eur: float, scale: ProgressiveScale) -> float:
    """The tax of the household on `income_eur`, before its reductions and credits."""
    tax = tax_before_relief(household, income_eur, scale)
    return after_relief(tax, household.is_couple, scale)


def tax_before_relief(household: Household, income_eur: float, scale: ProgressiveScale) -> float:
    """By brackets, on the income per part, with the cap on the advantage of the parts beyond
    those of the adults ("plafonnement du quotient familial")."""
    base = _by_brackets(income_eur, household.base_parts, scale)
    extra_half_parts = 2 * (household.parts - household.base_parts)
    capped = base - extra_half_parts * scale.half_part_cap_eur
    return max(_by_brackets(income_eur, household.parts, scale), capped)


def _by_brackets(income_eur: float, parts: float, scale: ProgressiveScale) -> float:
    """Above each threshold, only what its rate adds to the one before."""
    tax, previous_rate = 0.0, 0.0
    for threshold, rate in scale.brackets:
        tax += max(income_eur / parts - threshold, 0.0) * (rate - previous_rate)
        previous_rate = rate
    return tax * parts


def after_relief(tax_eur: float, is_couple: bool, scale: ProgressiveScale) -> float:
    """What the relief of small taxes ("décote") leaves."""
    most = scale.couple_relief_eur if is_couple else scale.single_relief_eur
    relief = max(most - tax_eur * scale.relief_rate, 0.0)
    return max(tax_eur - relief, 0.0)


def holding_rate(bought_on: date, sold_on: date, scale: ProgressiveScale) -> float:
    """The part of the gain on a share that the holding period leaves untaxed."""
    if bought_on >= scale.holding_allowance_before:
        return 0.0
    # Compared without building a date: a purchase on 29 February has no anniversary every year.
    years = sold_on.year - bought_on.year
    if (sold_on.month, sold_on.day) < (bought_on.month, bought_on.day):
        years -= 1
    return next((rate for least, rate in scale.holding_allowances if years >= least), 0.0)


def holding_allowance(gains: Iterable[tuple[float, float]], losses_eur: float) -> float:
    """What is taken off the gains, each with its `holding_rate`, once the losses have lowered
    them. The losses go first to the gains with the lowest rate: the taxpayer chooses, and this
    choice gives the lowest tax."""
    allowance = 0.0
    for gain_eur, rate in sorted(gains, key=lambda gain: gain[1]):
        used = min(gain_eur, losses_eur)
        losses_eur -= used
        allowance += (gain_eur - used) * rate
    return allowance
