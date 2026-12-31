"""The Progressive scale beside the Flat tax of a French Tax report: what the option would cost
for all the investments of the year at once. Derived on every read, never stored. Reads nothing
by itself: the report gives it all."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from app import progressive, tax_rules
from app.progressive import Household
from app.schemas import TaxDetailsForm
from app.tax_rules import ProgressiveScale, Source
from app.taxation import HALF_A_CENT

if TYPE_CHECKING:
    from app.services.tax_report import FrenchReport, SaleRow

# The only type of Asset that Pécule knows to be made of shares.
SHARE = "stock"


@dataclass(frozen=True)
class HoldingSlice:
    """The shares of one Sale that came from one purchase, first in, first out."""

    row: SaleRow
    bought_on: date
    quantity: float
    gain_eur: float  # its part of the Taxable gain, which follows the average price
    rate: float  # of the allowance; 0: none


@dataclass(frozen=True)
class ScaleComparison:
    household: Household
    rules: ProgressiveScale
    slices: list[HoldingSlice]  # of the shares sold at a gain
    unknown_funds: list[str]  # held long enough, but their part of shares is unknown
    gains_eur: float  # the Taxable gains, before the allowance
    holding_allowance_eur: float
    investment_income_eur: float  # dividends and interest, gross
    dividend_allowance_eur: float
    # The part of the social charges that lowers the taxable income: of this year when they were
    # withheld in France at the payment, of the next one otherwise.
    deducted_social_eur: float
    social_to_deduct_next_year_eur: float  # not counted in the estimate
    income_with_eur: float  # what the household is taxed on, with the investments
    tax_with_eur: float  # the income tax of the household, with the investments
    tax_without_eur: float
    social_eur: float  # the same for both
    credit_eur: float
    flat_income_tax_eur: float
    flat_credit_eur: float
    lost_flat_credit_eur: float  # counted in the report, which does not know the household

    @property
    def income_tax_eur(self) -> float:
        """What the investments add to the tax of the household."""
        return self.tax_with_eur - self.tax_without_eur

    @property
    def tax_eur(self) -> float:
        return self.income_tax_eur + self.social_eur - self.credit_eur

    @property
    def flat_eur(self) -> float:
        return self.flat_income_tax_eur + self.social_eur - self.flat_credit_eur

    @property
    def lower(self) -> str | None:
        """ "flat" or "scale"; None when both are the same."""
        if self.difference_eur < HALF_A_CENT:
            return None
        return "scale" if self.tax_eur < self.flat_eur else "flat"

    @property
    def difference_eur(self) -> float:
        return abs(self.tax_eur - self.flat_eur)

    @property
    def sources(self) -> tuple[Source, ...]:
        return self.rules.sources


def household_of(details: TaxDetailsForm) -> Household | None:
    """None unless the three details are typed."""
    income, couple, parts = (
        details.household_income,
        details.household_couple,
        details.household_parts,
    )
    if income is None or couple is None or parts is None:
        return None
    return Household(income, bool(couple), parts)


def compare(report: FrenchReport, details: TaxDetailsForm) -> ScaleComparison | None:
    """None without the details of the household, or without the amounts of that year."""
    household, scale = household_of(details), report.rules.scale
    if household is None or scale is None:
        return None

    slices, unknown_funds = _slices(report, scale)
    losses_eur = report.gains.prior_used_eur - sum(
        min(row.result.gain_eur, 0.0) for row in report.sales
    )
    holding_allowance = 0.0
    if report.gains.taxable_eur:
        # The gains on funds too: without an allowance, they take the losses first.
        on_shares = [(one.gain_eur, one.rate) for one in slices]
        others = [
            (row.result.gain_eur, 0.0)
            for row in report.sales
            if row.result.gain_eur > 0 and row.sale.asset.asset_type != SHARE
        ]
        holding_allowance = progressive.holding_allowance(on_shares + others, losses_eur)

    share_dividends = report.declared_eur(tax_rules.SHARE_DIVIDENDS)
    dividend_allowance = share_dividends * scale.dividend_allowance
    withheld_in_france = _income_withheld_in_france(report)
    deducted = withheld_in_france * scale.deductible_social_rate
    next_year = report.gains.taxable_eur + report.income_eur - withheld_in_france

    added = report.gains.taxable_eur - holding_allowance + report.income_eur - dividend_allowance
    income_with = max(household.income_eur + added - deducted, 0.0)
    tax_with = progressive.income_tax(household, income_with, scale)
    tax_without = progressive.income_tax(household, household.income_eur, scale)
    flat_income_tax = report.amount_of("income_tax")
    credited = [row for row in report.counted_income if row.credit_eur and row.is_abroad]
    gross_abroad = max(sum(row.gross_eur for row in credited), 0.0)
    net_abroad = max(sum(row.net_eur for row in credited), 0.0)
    average_rate = tax_with / income_with if income_with else 0.0
    flat_credit = _credit(
        report,
        tax_without + flat_income_tax,
        report.rules.income_tax_rate * gross_abroad,
        gross_abroad,
    )
    lost_flat_credit = report.credit_eur - flat_credit
    return ScaleComparison(
        household=household,
        rules=scale,
        slices=slices,
        unknown_funds=unknown_funds if report.gains.taxable_eur else [],
        gains_eur=report.gains.taxable_eur,
        holding_allowance_eur=holding_allowance,
        investment_income_eur=report.income_eur,
        dividend_allowance_eur=dividend_allowance,
        deducted_social_eur=deducted,
        social_to_deduct_next_year_eur=next_year * scale.deductible_social_rate,
        income_with_eur=income_with,
        tax_with_eur=tax_with,
        tax_without_eur=tax_without,
        social_eur=report.amount_of("social"),
        credit_eur=_credit(report, tax_with, average_rate * net_abroad, gross_abroad),
        flat_income_tax_eur=flat_income_tax,
        flat_credit_eur=flat_credit,
        lost_flat_credit_eur=lost_flat_credit if lost_flat_credit >= HALF_A_CENT else 0.0,
    )


def _slices(report: FrenchReport, scale: ProgressiveScale) -> tuple[list[HoldingSlice], list[str]]:
    """The gains on shares by purchase, and the names of the funds that might have an allowance."""
    slices: list[HoldingSlice] = []
    funds: dict[str, None] = {}  # a set that keeps the order
    for row in report.sales:
        result, asset = row.result, row.sale.asset
        if result.gain_eur <= 0:
            continue
        per_unit = result.gain_eur / result.quantity
        for part in result.consumed:
            rate = progressive.holding_rate(part.day, row.sale.trade_date, scale)
            if asset.asset_type == SHARE:
                slices.append(
                    HoldingSlice(row, part.day, part.quantity, per_unit * part.quantity, rate)
                )
            elif rate:
                funds[asset.name] = None
    return slices, list(funds)


def _income_withheld_in_france(report: FrenchReport) -> float:
    """The social charges on it were paid within the year, by the broker."""
    gross = sum(row.gross_eur for row in report.counted_income if not row.is_abroad)
    return min(max(gross, 0.0), report.income_eur)


def _credit(
    report: FrenchReport, household_tax_eur: float, tax_abroad_eur: float, gross_abroad_eur: float
) -> float:
    """The foreign tax credit, limited as the calculator of the tax authority does. For income
    received abroad, by `tax_abroad_eur`, the income tax on it, and by the social charges on it.
    For income received in France, by what is left of the income tax of the household: without
    any, that credit is lost, at the flat rate too. Never more than in the report."""
    social = gross_abroad_eur * report.rules.social_rate_on_income
    abroad = min(report.declared_eur(tax_rules.CREDIT_ABROAD), tax_abroad_eur + social)
    tax_left = max(household_tax_eur - min(abroad, tax_abroad_eur), 0.0)
    in_france = min(report.declared_eur(tax_rules.CREDIT_IN_FRANCE), tax_left)
    return min(in_france + abroad, report.credit_eur)
