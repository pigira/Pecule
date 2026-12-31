"""The main home (box 1) in the Dutch Tax report of a year: its Home balance, what it is made of
and what is missing. Then the Provisional refund, checked against that balance, and the tax that
the balance saves. Derived on every read, never stored."""

from dataclasses import dataclass
from datetime import date
from typing import ClassVar

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import box1, countries, loans
from app.box1 import HomeBalance, SplitComparison
from app.config import Settings
from app.i18n import name_key
from app.models import ACQUISITION, NOTARY, NOTARY_LOAN, Loan, Property, PropertyCost, WozValue
from app.rounding import round_nearest
from app.schemas import DutchTaxDetailsForm
from app.services import tax_data
from app.services.loans import terms_of
from app.services.properties import WITH_ALL_ROWS
from app.tax_rules import HOME_RULES, REFUND_CHANGE_URL, HomeRules
from app.timeutil import local_today

# What is paid once to obtain a Loan. Not the estate agent, the purchase deed nor the transfer tax.
LOAN_COSTS = ("financial_adviser", "valuation", "guarantee", NOTARY_LOAN)

# A smaller difference between a Provisional refund and the Home balance is not worth a change.
REPORTED_DIFFERENCE_EUR = 100


def is_deductible(loan: Loan) -> bool:
    """Whether its interest is: what the user says, else what its terms give."""
    if loan.interest_deductible is not None:
        return loan.interest_deductible
    return box1.is_repaid_in_time(loan.repayment_type, loan.months)


@dataclass(frozen=True)
class LoanYear:
    """The interest of a Loan in the year, for the whole Property."""

    loan: Loan
    interest_eur: float
    is_typed: bool  # from the lender, instead of the schedule

    @property
    def is_deductible(self) -> bool:
        return is_deductible(self.loan)


@dataclass(frozen=True)
class HomeYear:
    """A main home in one year. The amounts are for the whole Property, but for `declared`."""

    property: Property
    year: int
    woz: WozValue | None  # on 1 January of the year before
    start: date  # from which the notional amount counts
    days: int
    days_in_year: int
    loans: list[LoanYear]
    costs: list[PropertyCost]  # the Acquisition costs paid in the year
    has_partner: bool
    whole: HomeBalance
    declared: HomeBalance  # the same for the owner; with a Tax partner, for both together

    @property
    def woz_year(self) -> int:
        return self.year - 1

    @property
    def lacks_woz(self) -> bool:
        """Nothing is asked for when no day counts."""
        return self.woz is None and self.days > 0

    @property
    def is_start_assumed(self) -> bool:
        return self.property.main_home_since is None

    @property
    def moved_in_later(self) -> bool:
        """Bought before it was the main home: something may be deducted here for days that do not
        give the right to it."""
        return self.start > max(self.property.purchase_date, date(self.year, 1, 1))

    @property
    def is_before_home(self) -> bool:
        return _is_before_home(self.property, self.days, self.year)

    @property
    def deductible_loans(self) -> list[LoanYear]:
        """Those that would be, in a year before the main home: nothing of it is deducted."""
        return [row for row in self.loans if row.is_deductible]

    @property
    def has_mixed_loans(self) -> bool:
        """A deducted cost may have served to obtain a Loan without the right to deduct."""
        return bool(self.deducted_costs) and not all(map(is_deductible, self.property.loans))

    @property
    def other_loans(self) -> list[LoanYear]:
        return [row for row in self.loans if not row.is_deductible]

    @property
    def loan_costs(self) -> list[PropertyCost]:
        return [cost for cost in self.costs if cost.category in LOAN_COSTS]

    @property
    def deducted_costs(self) -> list[PropertyCost]:
        return _deducted(self.property, self.costs)

    @property
    def costs_without_loan(self) -> list[PropertyCost]:
        """Those of a Loan, when none gives the right to deduct."""
        return [] if self.deducted_costs else self.loan_costs

    @property
    def unspecified_notary(self) -> list[PropertyCost]:
        return [cost for cost in self.costs if cost.category == NOTARY]

    @property
    def other_costs(self) -> list[PropertyCost]:
        return [cost for cost in self.costs if cost.category == "other"]

    @property
    def excluded_costs(self) -> list[PropertyCost]:
        """Never deducted, whatever the Loan."""
        named = (*LOAN_COSTS, NOTARY, "other")
        return [cost for cost in self.costs if cost.category not in named]

    @property
    def is_shared(self) -> bool:
        """The owner declares a part of the balance only."""
        return not self.has_partner and self.property.share_pct != 100


@dataclass(frozen=True)
class HomePart:
    """What the report says of the main home. Usually one, or none."""

    rules: HomeRules
    year: int
    homes: list[HomeYear]
    is_in_progress: bool  # some interest is planned, not paid yet

    @property
    def has_missing(self) -> bool:
        return any(home.lacks_woz or home.unspecified_notary for home in self.homes)

    def obstacles(self, partner: float | None) -> dict[str, bool]:
        """Why nothing can be drawn from its Home balance, by name, and whether it is so.
        `partner`: the answer about the Tax partner, on which what the owner declares depends."""
        return {
            "no_home": not self.homes,
            "several_homes": len(self.homes) > 1,
            "home_incomplete": self.has_missing,
            "partner_unknown": bool(self.homes) and partner is None,
        }


@dataclass(frozen=True)
class RefundLetter:
    """The Provisional refund of one person for the year, as its letter gives it."""

    person: str  # "owner" or "partner"
    amount_eur: float
    balance_eur: float | None  # the Home balance it is based on, with its sign


@dataclass(frozen=True)
class RefundPart:
    """The Provisional refunds of a year, checked against the Home balance worked out for it."""

    details: DutchTaxDetailsForm
    home: HomePart
    reported_difference_eur: ClassVar[int] = REPORTED_DIFFERENCE_EUR
    change_url: ClassVar[str] = REFUND_CHANGE_URL

    @property
    def letters(self) -> list[RefundLetter]:
        details = self.details
        found = (
            ("owner", details.refund_owner, details.refund_owner_balance),
            ("partner", details.refund_partner, details.refund_partner_balance),
        )
        return [
            RefundLetter(person, amount, balance)
            for person, amount, balance in found
            if amount is not None
        ]

    @property
    def total_refund_eur(self) -> float:
        return sum(letter.amount_eur for letter in self.letters)

    @property
    def letters_balance_eur(self) -> float | None:
        """The Home balance of the letters together. None when one does not give it."""
        balances = [one.balance_eur for one in self.letters if one.balance_eur is not None]
        return sum(balances) if balances and len(balances) == len(self.letters) else None

    @property
    def computed_balance_eur(self) -> int | None:
        """That of the report: for both Tax partners together, or for the share of the owner.
        Before the deduction for a small debt, which a letter gives apart."""
        if len(self.home.homes) != 1:
            return None
        return self.home.homes[0].declared.balance_eur

    @property
    def obstacles(self) -> list[str]:
        """Why both cannot be compared."""
        if not self.letters:
            return []
        partner = self.details.partner
        has_partner_letter = self.details.refund_partner is not None
        found = {
            "letter_balance": self.letters_balance_eur is None,
            **self.home.obstacles(partner),
            "no_partner": has_partner_letter and partner == 0,
        }
        return [name for name, is_met in found.items() if is_met]

    @property
    def _gap_eur(self) -> float | None:
        """Above zero, the letters deduct less than the report. None: nothing to compare."""
        letters, computed = self.letters_balance_eur, self.computed_balance_eur
        if self.obstacles or letters is None or computed is None:
            return None
        return round(letters - computed, 2)

    @property
    def verdict(self) -> str | None:
        """Of the refunds: "too_low", "too_high" or "close". None: nothing to compare."""
        gap = self._gap_eur
        if gap is None:
            return None
        if abs(gap) < REPORTED_DIFFERENCE_EUR:
            return "close"
        return "too_low" if gap > 0 else "too_high"

    @property
    def difference_eur(self) -> float | None:
        """In Home balance, not in tax, without its sign. None when there is none to report."""
        gap = self._gap_eur
        return None if gap is None or self.verdict == "close" else abs(gap)

    @property
    def assumes_one_letter(self) -> bool:
        """Compared as if the other Tax partner had no refund, which nothing says."""
        return bool(self.verdict and self.details.partner and len(self.letters) == 1)

    @property
    def has_doubtful_sign(self) -> bool:
        """A balance above zero is possible, but a forgotten minus sign is more likely."""
        is_positive = any((letter.balance_eur or 0.0) > 0 for letter in self.letters)
        return self.difference_eur is not None and is_positive


@dataclass(frozen=True)
class WorkIncome:
    """The Work income of one person for the year, as the estimate counts it."""

    person: str  # "owner" or "partner"
    taxable_eur: float
    scheme_pct: float  # of the expat scheme; 0 without it, and with an annual statement
    is_estimated: bool  # from the gross amount, instead of the annual statement


@dataclass(frozen=True)
class SavingPart:
    """The tax that the Home balance saves, for each Partner split when there is a Tax partner."""

    details: DutchTaxDetailsForm
    home: HomePart
    real_difference_eur: ClassVar[int] = box1.REAL_DIFFERENCE_EUR

    @property
    def incomes(self) -> list[WorkIncome]:
        """Those that count: of the owner, and of their Tax partner if they have one."""
        details = self.details
        found = [
            self._income(
                "owner",
                details.work_owner,
                details.work_owner_scheme,
                details.work_owner_statement,
            )
        ]
        if details.partner:
            found.append(
                self._income(
                    "partner",
                    details.work_partner,
                    details.work_partner_scheme,
                    details.work_partner_statement,
                )
            )
        return [income for income in found if income is not None]

    def _income(
        self, person: str, gross: float | None, scheme: float | None, statement: float | None
    ) -> WorkIncome | None:
        """None: not known. The scheme is already counted in an annual statement."""
        if statement is not None:
            return WorkIncome(person, statement, 0.0, is_estimated=False)
        if gross is None:
            return None
        taxable = box1.taxable_income(gross, scheme or 0.0, self.home.rules)
        return WorkIncome(person, taxable, scheme or 0.0, is_estimated=True)

    @property
    def has_typed_income(self) -> bool:
        return bool(self.incomes)

    @property
    def has_estimated_income(self) -> bool:
        return any(income.is_estimated for income in self.incomes)

    @property
    def obstacles(self) -> list[str]:
        """Why nothing can be estimated."""
        partner = self.details.partner
        known = {income.person for income in self.incomes}
        found = {
            **self.home.obstacles(partner),
            "owner_income": "owner" not in known,
            "partner_income": bool(partner) and "partner" not in known,
        }
        return [name for name, is_met in found.items() if is_met]

    @property
    def _declared(self) -> HomeBalance:
        """Only without an obstacle: there is one main home then."""
        return self.home.homes[0].declared

    @property
    def is_shared(self) -> bool:
        return not self.obstacles and self.home.homes[0].is_shared

    @property
    def comparison(self) -> SplitComparison | None:
        """None without a Tax partner all year, or when something is missing."""
        if self.obstacles or not self.details.partner:
            return None
        owner, partner = self.incomes
        return box1.compare_splits(
            owner.taxable_eur, partner.taxable_eur, self._declared, self.home.rules
        )

    @property
    def owner_saving_eur(self) -> int | None:
        """Without a Tax partner: on the Ownership share, to the nearest euro."""
        if self.obstacles or self.details.partner:
            return None
        (owner,) = self.incomes
        saving = box1.home_saving(owner.taxable_eur, self._declared, self.home.rules)
        return round_nearest(saving)

    @property
    def adds_tax(self) -> bool:
        """Whether an amount shown is below zero. A positive balance may add nothing."""
        found = self.comparison
        if found is None:
            return (self.owner_saving_eur or 0) < 0
        return any(one.saving_eur < 0 for one in (found.all_owner, found.all_partner, found.best))


@dataclass(frozen=True)
class HomeOnlyReport:
    """The Dutch Tax report of a year whose box 3 is not worked out yet."""

    country: str
    year: int
    rules: HomeRules
    details: DutchTaxDetailsForm
    home: HomePart

    @property
    def missing_details(self) -> list[str]:
        """What the owner declares depends on it."""
        return ["partner"] if self.home.homes and self.details.partner is None else []

    @property
    def is_complete(self) -> bool:
        return not (self.missing_details or self.home.has_missing)

    @property
    def refund(self) -> RefundPart:
        return RefundPart(self.details, self.home)

    @property
    def saving(self) -> SavingPart:
        return SavingPart(self.details, self.home)


def build(session: Session, settings: Settings, country: str, year: int) -> HomeOnlyReport:
    details = tax_data.read_details(session, country, year)
    assert isinstance(details, DutchTaxDetailsForm)
    today = local_today(settings.display_timezone)
    part = home_part(session, year, today, bool(details.partner))
    return HomeOnlyReport(country, year, part.rules, details, part)


def home_part(session: Session, year: int, today: date, has_partner: bool) -> HomePart:
    rules = HOME_RULES[year]
    found = session.scalars(
        select(Property)
        .where(Property.country == countries.NETHERLANDS, Property.use == "main_home")
        .options(*WITH_ALL_ROWS)
    )
    homes = [
        _home_year(row, year, rules, has_partner)
        for row in sorted(found, key=lambda row: name_key(row.name))
        # A valuation may be paid the year before the purchase.
        if row.purchase_date.year <= year or _costs_of(row, year)
    ]
    return HomePart(rules, year, homes, today <= date(year, 12, 31))


def _home_year(row: Property, year: int, rules: HomeRules, has_partner: bool) -> HomeYear:
    # A former tenant was registered before owning it.
    start = max(row.main_home_since or row.purchase_date, row.purchase_date)
    days, days_in_year = box1.days_as_home(start, year)
    woz = next((value for value in row.woz_values if value.year == year - 1), None)
    notional = None
    if not days:
        notional = 0.0
    elif woz is not None:
        notional = box1.notional_amount(woz.amount_eur, rules) * days / days_in_year
    loan_years = [found for loan in row.loans if (found := _loan_year(loan, year))]
    costs = _costs_of(row, year)
    counted_loans, counted_costs = [], []
    if not _is_before_home(row, days, year):
        counted_loans = [one for one in loan_years if one.is_deductible]
        counted_costs = _deducted(row, costs)

    def balance(share_pct: float) -> HomeBalance:
        return box1.home_balance(
            notional_eur=notional,
            interest_eur=sum(one.interest_eur for one in counted_loans),
            costs_eur=sum(cost.amount_eur for cost in counted_costs),
            rules=rules,
            share_pct=share_pct,
        )

    return HomeYear(
        property=row,
        year=year,
        woz=woz,
        start=start,
        days=days,
        days_in_year=days_in_year,
        loans=loan_years,
        costs=costs,
        has_partner=has_partner,
        whole=balance(100.0),
        declared=balance(100.0 if has_partner else row.share_pct),
    )


def _is_before_home(row: Property, days: int, year: int) -> bool:
    """A year after the purchase that ends before the Property is the main home. It may be let:
    only the year of the purchase is taken for a home that waits for its owner."""
    return not days and row.purchase_date.year < year


def _costs_of(row: Property, year: int) -> list[PropertyCost]:
    """Paid in the year, whatever the date of the purchase. The Works are never deducted."""
    return [c for c in row.costs if c.kind == ACQUISITION and c.cost_date.year == year]


def _deducted(row: Property, costs: list[PropertyCost]) -> list[PropertyCost]:
    """Those of a Loan, if there is one whose interest can be deducted. Its first instalment may
    only fall the year after."""
    if not any(is_deductible(loan) for loan in row.loans):
        return []
    return [cost for cost in costs if cost.category in LOAN_COSTS]


def _loan_year(loan: Loan, year: int) -> LoanYear | None:
    """None: nothing to pay that year, as far as is known."""
    typed = next((row for row in loan.interests if row.year == year), None)
    if typed is not None:
        return LoanYear(loan, typed.amount_eur, is_typed=True)
    lines = [line for line in loans.schedule(terms_of(loan)) if line.day.year == year]
    if not lines:
        return None
    return LoanYear(loan, sum(line.interest for line in lines), is_typed=False)
