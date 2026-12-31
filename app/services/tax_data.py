"""What the Tax reports of every country read from the database: the Income of a year, the FX rate
of a row, the details that the owner typed, and the years that can be chosen."""

from datetime import date

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, joinedload

from app import tax_rules
from app.calc import EUR
from app.config import Settings
from app.models import REINVESTED, Envelope, Income, TaxDetail, Transaction
from app.schemas import DutchTaxDetailsForm, TaxDetailsForm
from app.timeutil import local_today

DIVIDENDS = ("dividende", REINVESTED)
COMPENSATION = "indemnite"


def year_choices(session: Session, settings: Settings, country: str) -> list[int]:
    """The latest first: every year with a transaction, some Income or rules, to this one, or to the
    next one when its rules are known."""
    this_year = local_today(settings.display_timezone).year
    firsts = [
        session.scalar(select(func.min(Transaction.trade_date))),
        session.scalar(select(func.min(Income.pay_date))),
    ]
    known = tax_rules.years_with_rules(country)
    years = [day.year for day in firsts if day] + known
    last = this_year + 1 if this_year + 1 in known else this_year
    return list(range(last, min([this_year - 1, *years]) - 1, -1))


# ---- rows and their FX rate ---------------------------------------------------------------


def income_of(session: Session, year: int, envelope_type: str | None = None) -> list[Income]:
    """Of every Envelope, or of those of one type, by payment date, the oldest first."""
    statement = (
        select(Income)
        .join(Income.envelope)
        .options(joinedload(Income.asset), joinedload(Income.envelope))
        .where(Income.pay_date.between(date(year, 1, 1), date(year, 12, 31)))
        .order_by(Income.pay_date, Income.id)
    )
    if envelope_type:
        statement = statement.where(Envelope.envelope_type == envelope_type)
    return list(session.scalars(statement))


def lacks_rate(row: Income | Transaction) -> bool:
    currency = row.currency if isinstance(row, Income) else row.asset.currency
    return currency != EUR and row.fx_rate is None


def rate_of(transaction: Transaction) -> float:
    """Units of its currency per 1 EUR. 1 when it lacks its rate, which the report says."""
    return (transaction.fx_rate or 1.0) if transaction.asset.currency != EUR else 1.0


def amounts_eur(income: Income) -> tuple[float, float]:
    """The gross amount, and what was withheld."""
    rate = income.fx_rate or 1.0
    return income.gross / rate, income.withholding / rate


# ---- details typed by the owner ----------------------------------------------------------


DetailsForm = TaxDetailsForm | DutchTaxDetailsForm
DETAILS_FORMS: dict[str, type[TaxDetailsForm] | type[DutchTaxDetailsForm]] = {
    tax_rules.FRANCE: TaxDetailsForm,
    tax_rules.NETHERLANDS: DutchTaxDetailsForm,
}


def read_details(session: Session, country: str, year: int) -> DetailsForm:
    rows = session.scalars(
        select(TaxDetail).where(TaxDetail.country == country, TaxDetail.year == year)
    )
    return DETAILS_FORMS[country](**{row.name: row.amount_eur for row in rows})


# What changes little from one year to the next. The income is never proposed: a wrong amount
# would go unnoticed.
HOUSEHOLD_SITUATION = ("household_couple", "household_parts")


def nearest_household(session: Session, year: int) -> tuple[int, dict[str, float]] | None:
    """What `year` lacks of the situation and the parts, from the nearest other year where both are
    filled in, the earlier one when two are as near. None: there is none, or nothing is missing."""
    rows = session.scalars(
        select(TaxDetail).where(
            TaxDetail.country == tax_rules.FRANCE, TaxDetail.name.in_(HOUSEHOLD_SITUATION)
        )
    )
    by_year: dict[int, dict[str, float]] = {}
    for row in rows:
        by_year.setdefault(row.year, {})[row.name] = row.amount_eur
    missing = [name for name in HOUSEHOLD_SITUATION if name not in by_year.get(year, {})]
    filled = [y for y, values in by_year.items() if len(values) == len(HOUSEHOLD_SITUATION)]
    if not missing:
        return None
    nearest = min(filled, key=lambda y: (abs(y - year), y), default=None)
    return (
        None if nearest is None else (nearest, {name: by_year[nearest][name] for name in missing})
    )


def save_details(session: Session, country: str, year: int, form: DetailsForm) -> None:
    session.execute(delete(TaxDetail).where(TaxDetail.country == country, TaxDetail.year == year))
    session.add_all(
        TaxDetail(country=country, year=year, name=name, amount_eur=amount)
        for name, amount in form.model_dump().items()
        if amount is not None
    )
    session.commit()
