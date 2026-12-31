"""Builds the Dutch Tax report ("box 3") of a year: the wealth held on 1 January, the tax on its
Notional return and on its Actual return, and what is missing. Until 2022, the Notional return has
two methods, and the lower tax is the one kept. Derived on every read, never
stored. Reads the database only: the past prices are fetched by backfill.py."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import box3, countries, tax_rules, taxation
from app.box3 import ActualReturn, NotionalReturn, OldReturn, PositionYear, Wealth
from app.calc import EUR, QUANTITY_TOLERANCE, Series, last_at, open_quantities, ratio_after
from app.config import Settings
from app.i18n import name_key
from app.models import Asset, Envelope, Income, Transaction
from app.schemas import DutchTaxDetailsForm
from app.services import backfill, curves, dutch_home, history, pricing, tax_report
from app.services.dutch_home import HomeOnlyReport, HomePart, RefundPart, SavingPart
from app.tax_rules import HOME_RULES, DutchRules, HomeRules
from app.taxation import HALF_A_CENT
from app.timeutil import local_today

# The close of a Friday stands for the weekend and the holidays around it; an older one does not.
OLDEST_CLOSE = timedelta(days=7)

# (day, value, whether it holds until the next one, however old)
_Known = Sequence[tuple[date, float, bool]]


@dataclass(frozen=True)
class Valuation:
    """What a Position was worth on one day."""

    quantity: float
    value_eur: float
    price: float | None = None  # None: nothing was held, or nothing is known
    price_day: date | None = None
    fx_rate: float | None = None  # None in EUR
    is_old: bool = False  # a typed price, which no close confirms


@dataclass(frozen=True)
class Missing:
    """A price or an FX rate without which a Position cannot be counted."""

    kind: str  # "price" or "rate"
    name: str
    day: date
    is_typed: bool = False  # nothing can fetch it


@dataclass(frozen=True)
class PositionRow:
    envelope: Envelope
    asset: Asset
    start: Valuation | None  # None: not known
    end: Valuation | None
    bought_eur: float  # at the Market price, without the fees
    sold_eur: float
    rows_without_rate: int  # purchases and Sales in a foreign currency, counted as if in EUR

    @property
    def movement(self) -> PositionYear | None:
        """None: what it is worth on one of both days is not known."""
        if self.start is None or self.end is None:
            return None
        return PositionYear(
            self.start.value_eur, self.end.value_eur, self.bought_eur, self.sold_eur
        )


@dataclass(frozen=True)
class IncomeRow:
    income: Income
    gross_eur: float
    withheld_eur: float
    credit_eur: float  # the part that is deducted: up to the treaty rate, or the Dutch one
    is_dutch: bool  # by its ISIN: the Dutch dividend tax, an advance payment

    @property
    def is_dividend(self) -> bool:
        return self.income.type in tax_report.DIVIDENDS


@dataclass(frozen=True)
class DutchReport:
    country: str
    year: int
    rules: DutchRules
    end_day: date  # 31 December, or today when the year is not over
    is_in_progress: bool
    details: DutchTaxDetailsForm
    wealth: Wealth
    notional: NotionalReturn  # by kind of wealth: the new method, until 2022
    old: OldReturn | None  # by brackets; None since 2023
    actual: ActualReturn
    positions: list[PositionRow]
    income: list[IncomeRow]
    missing: list[Missing]
    rows_without_rate: (
        int  # Income, purchases and Sales in a foreign currency, counted as if in EUR
    )
    home: HomePart | None  # box 1, apart from all the rest, which is box 3. None before 2026

    @property
    def start_day(self) -> date:
        return date(self.year, 1, 1)

    @property
    def has_old_method_only(self) -> bool:
        """2020, once the owner says that nothing was contested: no Actual return either."""
        return _has_old_method_only(self.rules, self.details)

    @property
    def kept_method(self) -> str | None:
        """ "old" or "new", the one that gives the lower tax. None: the year has one method."""
        if self.old is None:
            return None
        if self.has_old_method_only or self.old.tax_eur < self.notional.tax_eur:
            return "old"
        return "new"

    @property
    def kept(self) -> NotionalReturn | OldReturn:
        """The Notional return that counts."""
        return self.old if self.old and self.kept_method == "old" else self.notional

    @property
    def actual_tax_eur(self) -> float:
        return box3.actual_tax(self.actual, self.rules)

    @property
    def lower(self) -> str | None:
        """Which return gives the lower tax: "notional" or "actual". None: the same, or no Actual
        return to compare with."""
        if self.has_old_method_only or self.kept.tax_eur == self.actual_tax_eur:
            return None
        return "notional" if self.kept.tax_eur < self.actual_tax_eur else "actual"

    @property
    def foreign_credit_eur(self) -> float:
        """What the treaties let deduct, before the limit of the tax itself."""
        return max(sum(row.credit_eur for row in self.income if not row.is_dutch), 0.0)

    @property
    def dutch_withheld_eur(self) -> float:
        return sum(row.credit_eur for row in self.income if row.is_dutch)

    @property
    def lacks_treaty_table(self) -> bool:
        """Something was withheld abroad, in a year whose treaty rates were not found."""
        return any(self.is_without_treaty_table(row) for row in self.income)

    def is_without_treaty_table(self, row: IncomeRow) -> bool:
        is_foreign = row.is_dividend and not row.is_dutch and row.withheld_eur > 0
        return self.rules.treaty_rates is None and is_foreign

    @property
    def uncredited_eur(self) -> float:
        """Withheld above the rate of the treaty or of the Dutch tax, or without a known one."""
        amount = sum(row.withheld_eur - row.credit_eur for row in self.income)
        return amount if amount >= HALF_A_CENT else 0.0

    @property
    def notional_due(self) -> tuple[float, float]:
        """The foreign credit that is used, then what is left to pay."""
        return self._due(self.kept.tax_eur)

    @property
    def actual_due(self) -> tuple[float, float]:
        return self._due(self.actual_tax_eur)

    def _due(self, tax_eur: float) -> tuple[float, float]:
        return box3.after_credits(
            tax_eur,
            foreign_credit_eur=self.foreign_credit_eur,
            dutch_withheld_eur=self.dutch_withheld_eur,
        )

    @property
    def missing_details(self) -> list[str]:
        """The fields left empty that matter: a return only when there is something to earn it."""
        details = self.details
        names = [
            name
            for name in ("savings", "other_assets", "debts", "partner")
            if getattr(details, name) is None
        ]
        if self.rules.depends_on_contest and details.contested is None:
            names.append("contested")
        if self.has_old_method_only:
            return names
        for amount, earned in (
            ("savings", "savings_interest"),
            ("other_assets", "other_return"),
            ("debts", "debt_interest"),
        ):
            if getattr(details, amount) and getattr(details, earned) is None:
                names.append(earned)
        return names

    @property
    def is_complete(self) -> bool:
        lacks_home = self.home is not None and self.home.has_missing
        return not (self.missing_details or self.missing or self.rows_without_rate or lacks_home)

    @property
    def refund(self) -> RefundPart | None:
        return RefundPart(self.details, self.home) if self.home else None

    @property
    def saving(self) -> SavingPart | None:
        return SavingPart(self.details, self.home) if self.home else None

    @property
    def has_old_prices(self) -> bool:
        return any(v and v.is_old for row in self.positions for v in (row.start, row.end))

    @property
    def has_espp(self) -> bool:
        """An ESPP purchase of the year, counted at its Market price."""
        return any(
            t.origin == "espp"
            and t.envelope_id == row.envelope.id
            and t.trade_date.year == self.year
            for row in self.positions
            for t in row.asset.transactions
        )

    def envelopes_of(self, *types: str) -> list[Envelope]:
        """Those counted here, by type: the rules do not name the French wrappers."""
        found = {row.envelope.id: row.envelope for row in self.positions}
        return [envelope for envelope in found.values() if envelope.envelope_type in types]


def build(
    session: Session, settings: Settings, country: str, year: int
) -> DutchReport | HomeOnlyReport | None:
    """None: there are no rules for that year."""
    rules = tax_rules.rules_of(country, year)
    if isinstance(rules, HomeRules):
        return dutch_home.build(session, settings, country, year)
    if not isinstance(rules, DutchRules):
        return None
    today = local_today(settings.display_timezone)
    last_day = date(year, 12, 31)
    end_day = min(today, last_day)
    details = tax_report.read_details(session, country, year)
    assert isinstance(details, DutchTaxDetailsForm)

    positions, missing = _positions(session, year, end_day)
    income = [_income_row(row, rules) for row in tax_report.income_of(session, year)]
    wealth = Wealth(
        savings_eur=details.savings or 0.0,
        investments_eur=sum(row.start.value_eur for row in positions if row.start),
        other_eur=details.other_assets or 0.0,
        debts_eur=details.debts or 0.0,
        has_partner=bool(details.partner),
    )
    if _has_old_method_only(rules, details):
        # Only the wealth of 1 January is taxed: what happened since matters for the credits only.
        missing = [one for one in missing if one.day == date(year, 1, 1)]
        rows_without_rate = sum(tax_report.lacks_rate(r.income) for r in income if r.credit_eur)
    else:
        rows_without_rate = sum(tax_report.lacks_rate(row.income) for row in income)
        rows_without_rate += sum(row.rows_without_rate for row in positions)
    return DutchReport(
        country=country,
        year=year,
        rules=rules,
        end_day=end_day,
        is_in_progress=today <= last_day,
        details=details,
        wealth=wealth,
        notional=box3.notional_return(wealth, rules),
        old=box3.old_return(wealth, rules),
        actual=ActualReturn(
            changes_eur=sum(row.movement.change_eur for row in positions if row.movement),
            income_eur=sum(row.gross_eur for row in income),
            savings_interest_eur=details.savings_interest or 0.0,
            other_return_eur=details.other_return or 0.0,
            debt_interest_eur=details.debt_interest or 0.0,
        ),
        positions=positions,
        income=income,
        missing=missing,
        rows_without_rate=rows_without_rate,
        home=dutch_home.home_part(session, year, today, bool(details.partner))
        if year in HOME_RULES
        else None,
    )


def _has_old_method_only(rules: DutchRules, details: DutchTaxDetailsForm) -> bool:
    return rules.depends_on_contest and details.contested == 0


# ---- Positions ---------------------------------------------------------------------------


def _positions(
    session: Session, year: int, end_day: date
) -> tuple[list[PositionRow], list[Missing]]:
    """Those held on 1 January or traded since, by Envelope then by name; and what is not known
    of them, each once."""
    start_day = date(year, 1, 1)
    assets = list(backfill.traded_assets(session).values())
    prices = curves.stored_prices(session, assets)
    rates = curves.stored_rates(session, assets)
    envelopes = {envelope.id: envelope for envelope in session.scalars(select(Envelope))}

    rows: list[PositionRow] = []
    missing: dict[Missing, None] = {}
    for asset in assets:
        is_quoted = pricing.has_api_price(asset)
        known_prices = [
            (day, price, is_typed or not is_quoted)
            for day, price, is_typed in prices.get(asset.id, [])
        ]
        known_rates = [(day, rate, False) for day, rate in rates.get(asset.currency, [])]
        by_envelope: dict[int, list[Transaction]] = {}
        for transaction in asset.transactions:
            by_envelope.setdefault(transaction.envelope_id, []).append(transaction)
        for envelope_id, transactions in by_envelope.items():
            # 1 January at midnight: what was held at the end of the day before, at its close.
            quantities = open_quantities(history.movements(transactions))
            held = _held(quantities, start_day - timedelta(days=1))
            traded = [t for t in transactions if start_day <= t.trade_date <= end_day]
            if not held and not traded:
                continue
            start, lacking = _value(asset, held, start_day, known_prices, known_rates)
            missing |= dict.fromkeys(lacking)
            end, lacking = _value(
                asset, _held(quantities, end_day), end_day, known_prices, known_rates
            )
            missing |= dict.fromkeys(lacking)
            rows.append(
                PositionRow(
                    envelopes[envelope_id],
                    asset,
                    start,
                    end,
                    bought_eur=sum(_amount_eur(t) for t in traded if t.is_lot),
                    sold_eur=sum(_amount_eur(t) for t in traded if t.is_sale),
                    rows_without_rate=sum(tax_report.lacks_rate(t) for t in traded),
                )
            )
    rows.sort(key=lambda row: (name_key(row.envelope.name), name_key(row.asset.name), row.asset.id))
    return rows, list(missing)


def _held(quantities: Series, day: date) -> float:
    held = last_at(quantities, day) or 0.0
    return held if held > QUANTITY_TOLERANCE else 0.0


def _amount_eur(transaction: Transaction) -> float:
    """Without the fees, which the Dutch rules do not deduct. A purchase below the market, in an
    employer's plan, enters at the Market price: its discount was taxed as a salary."""
    price = transaction.unit_price
    if transaction.is_lot:
        price = transaction.market_price or price
    rate = (transaction.fx_rate or 1.0) if transaction.asset.currency != EUR else 1.0
    return transaction.quantity * price / rate


def _value(
    asset: Asset, quantity: float, day: date, prices: _Known, rates: _Known
) -> tuple[Valuation | None, list[Missing]]:
    """On `day`; for 1 January, without trading, at the last close of the year before."""
    if not quantity:
        return Valuation(0.0, 0.0), []
    until = day - timedelta(days=1) if (day.month, day.day) == (1, 1) else day
    price = _last(prices, until)
    is_foreign = asset.currency != EUR
    rate = _last(rates, until) if is_foreign else None
    missing = []
    if price is None:
        missing.append(Missing("price", asset.name, day, not pricing.has_api_price(asset)))
    if is_foreign and rate is None:
        missing.append(Missing("rate", asset.currency, day))
    if price is None or missing:
        return None, missing
    price_day, amount = price
    # That close may date from before a recorded Share split, which the quantity follows.
    amount /= ratio_after(history.split_ratios(asset), price_day, until)
    fx_rate = rate[1] if rate else None
    return (
        Valuation(
            quantity,
            quantity * amount / (fx_rate or 1.0),
            amount,
            price_day,
            fx_rate,
            is_old=until - price_day > OLDEST_CLOSE,
        ),
        [],
    )


def _last(known: _Known, day: date) -> tuple[date, float] | None:
    """The last value by `day`, unless it is too old to stand for it."""
    for known_day, value, holds in reversed(known):
        if known_day <= day:
            return (known_day, value) if holds or day - known_day <= OLDEST_CLOSE else None
    return None


# ---- Income ------------------------------------------------------------------------------


def _income_row(income: Income, rules: DutchRules) -> IncomeRow:
    """Everything received counts, gross, in every Envelope."""
    fx_rate = income.fx_rate or 1.0
    gross_eur, withheld_eur = income.gross / fx_rate, income.withholding / fx_rate
    source = (income.isin or "")[:2]
    is_dividend = income.type in tax_report.DIVIDENDS
    is_dutch = is_dividend and source == countries.NETHERLANDS
    credit_eur = 0.0
    if is_dividend:
        # A company with a Dutch ISIN may be taxed elsewhere: more than the Dutch rate is not Dutch.
        treaty_rate = (rules.treaty_rates or {}).get(source)
        rate = rules.dividend_tax_rate if is_dutch else treaty_rate
        credit_eur = taxation.credit_for_foreign_tax(gross_eur, withheld_eur, treaty_rate=rate)
    return IncomeRow(income, gross_eur, withheld_eur, credit_eur, is_dutch)
