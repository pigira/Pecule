"""Importing Properties, their WOZ values, their costs and their Loans: what each row of the file
would become (the plan, shown as a preview, which writes nothing), then saving it. Works like
envelope_import.py for the Properties and the Loans, whose names are unique, and like
transaction_import.py for the rest: identical rows are counted.

One file for every kind of row: `type` tells them apart, `name` is always that of the Property,
and `loan` that of the Loan."""

import hashlib
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from threading import Lock

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.i18n import t
from app.models import (
    COST_CATEGORIES,
    LOAN,
    LOAN_CHANGE_KINDS,
    LOAN_INTEREST,
    NOTARY,
    NOTARY_LOAN,
    NOTARY_PURCHASE,
    PURCHASE,
    RATE_CHANGE,
    WOZ_VALUE,
    Loan,
    LoanChange,
    LoanInterest,
    Property,
    PropertyCost,
    WozValue,
)
from app.schemas import (
    LoanChangeForm,
    LoanForm,
    LoanInterestForm,
    PropertyCostForm,
    PropertyForm,
    WozValueForm,
    loan_name,
    property_name,
)
from app.services.csv_file import Cells, FileRow, read_rows, why_invalid
from app.services.errors import FormError
from app.services.loans import (
    check_changes,
    check_interest,
    new_change,
    new_interest,
    new_loan,
)
from app.services.properties import WITH_ALL_ROWS, new_cost, new_property, new_woz_value
from app.timeutil import local_today

REQUIRED_COLUMNS = ["name", "type", "date", "amount_eur"]
# The columns that do not have the name of their field.
COLUMNS = {
    "purchase_date": "date",
    "cost_date": "date",
    "start_date": "date",
    "change_date": "date",
    "year": "date",
    "price_eur": "amount_eur",
}
LOAN_COLUMNS = {**COLUMNS, "name": "loan"}  # `name` is that of the Property

# What becomes of a row.
NEW = "new"
KNOWN = "known"  # already there
REFUSED = "refused"


@dataclass(frozen=True)
class Entry:
    name: str  # of the Property
    form: (
        PropertyForm
        | PropertyCostForm
        | WozValueForm
        | LoanForm
        | LoanChangeForm
        | LoanInterestForm
    )
    loan: str = ""  # the name of the Loan, for its row and those that depend on it

    @property
    def loan_key(self) -> tuple[str, str]:
        return self.name, self.loan

    @property
    def is_property(self) -> bool:
        return isinstance(self.form, PropertyForm)

    @property
    def is_loan(self) -> bool:
        return isinstance(self.form, LoanForm)

    @property
    def is_loan_change(self) -> bool:
        return isinstance(self.form, LoanChangeForm)

    @property
    def is_woz_value(self) -> bool:
        return isinstance(self.form, WozValueForm)

    @property
    def is_loan_interest(self) -> bool:
        return isinstance(self.form, LoanInterestForm)

    @property
    def is_cost(self) -> bool:
        return isinstance(self.form, PropertyCostForm)


@dataclass
class PlannedRow:
    row: FileRow[Entry]
    status: str
    reason: str | None = None  # of a refusal
    warnings: list[str] = field(default_factory=list)

    @property
    def entry(self) -> Entry | None:
        return self.row.entry


@dataclass(frozen=True)
class ImportPlan:
    rows: list[PlannedRow]

    def of_status(self, status: str) -> list[PlannedRow]:
        return [row for row in self.rows if row.status == status]

    @property
    def to_import(self) -> list[PlannedRow]:
        return self.of_status(NEW)

    @property
    def signature(self) -> str:
        """Changes with anything that was shown."""
        shown = [(row.row.line, row.status, row.reason, row.warnings) for row in self.rows]
        return hashlib.sha256(repr(shown).encode()).hexdigest()


def plan_import(session: Session, settings: Settings, text: str) -> ImportPlan:
    """Never writes. Raises FormError when the file as a whole is refused."""
    today = local_today(settings.display_timezone)
    planned = [
        PlannedRow(row, REFUSED if row.entry is None else NEW, row.error)
        for row in read_rows(text, REQUIRED_COLUMNS, "name", lambda cells: _entry(cells, today))
    ]
    stored = _stored(session)
    valid = [row for row in planned if row.entry is not None]
    _plan_properties([row for row in valid if row.entry.is_property], stored)
    names = stored.keys() | {
        row.entry.name for row in valid if row.entry.is_property and row.status == NEW
    }
    _plan_costs([row for row in valid if row.entry.is_cost], stored, names)
    _plan_woz_values([row for row in valid if row.entry.is_woz_value], stored, names)
    _plan_loans([row for row in valid if row.entry.is_loan], stored, names)
    _plan_loan_changes(valid, stored)
    _plan_loan_interests(valid, stored)
    return ImportPlan(planned)


def _stored(session: Session) -> dict[str, Property]:
    found = session.scalars(
        select(Property).options(
            *WITH_ALL_ROWS,
        )
    )
    return {row.name: row for row in found}


def _entry(cells: Cells, today: date) -> Entry:
    """Raises ValueError, with a message to show, when the row is invalid."""
    name, kind = property_name(cells.text("name")), cells.text("type").lower()
    loan, columns = "", COLUMNS
    if kind == PURCHASE:
        model = PropertyForm
        values = {
            "country": cells.text("country"),
            "use": cells.text("use").lower(),
            "purchase_date": cells.day("date"),
            "price_eur": cells.real("amount_eur"),
            "share_pct": cells.real("share_pct"),
            "address": cells.text("address"),
            "main_home_since": cells.day("main_home_since"),
        }
    elif kind == WOZ_VALUE:
        model = WozValueForm
        day = cells.day("date")
        if day is not None and (day.month, day.day) != (1, 1):
            raise ValueError(t("Une valeur WOZ est celle d'un 1er janvier"))
        values = {"year": day and day.year, "amount_eur": cells.real("amount_eur")}
    elif kind in COST_CATEGORIES:
        model = PropertyCostForm
        values = {
            "kind": kind,
            "category": cells.text("category").lower(),
            "cost_date": cells.day("date"),
            "amount_eur": cells.real("amount_eur"),
            "note": cells.text("note"),
        }
    elif kind == LOAN:
        model, columns = LoanForm, LOAN_COLUMNS
        loan = loan_name(cells.text("loan"))
        values = {
            "name": loan,
            "amount_eur": cells.real("amount_eur"),
            "start_date": cells.day("date"),
            "months": cells.real("months"),
            "rate_pct": cells.real("rate_pct"),
            "repayment_type": cells.text("repayment_type").lower(),
            "interest_deductible": cells.text("interest_deductible"),
        }
    elif kind == LOAN_INTEREST:
        model = LoanInterestForm
        loan = loan_name(cells.text("loan"))
        day = cells.day("date")  # any day of the year
        values = {"year": day and day.year, "amount_eur": cells.real("amount_eur")}
    elif kind in LOAN_CHANGE_KINDS:
        model = LoanChangeForm
        loan = loan_name(cells.text("loan"))
        values = {
            "kind": kind,
            "change_date": cells.day("date"),
            "rate_pct": cells.real("rate_pct"),
            "amount_eur": cells.real("amount_eur"),
            "effect": cells.text("effect").lower(),
        }
    else:
        raise ValueError(t("Type inconnu : « {type} »", type=kind[:20]))
    try:
        form = model.model_validate({"name": name, **values}, context={"today": today})
    except ValidationError as exc:
        raise ValueError(why_invalid(exc, columns)) from None
    return Entry(name, form, loan)


def _plan_properties(rows: list[PlannedRow], stored: dict[str, Property]) -> None:
    lines: dict[str, int] = {}  # of the names seen in the file
    for row in rows:
        name = row.entry.name
        known = stored.get(name)
        if name in lines:
            row.status = REFUSED
            row.reason = t("Ce nom est déjà sur la ligne {line}", line=lines[name])
        elif known is not None and _is_same(known, row.entry.form):
            row.status = KNOWN
        elif known is not None:
            row.status = REFUSED
            row.reason = t("Un bien porte déjà ce nom, avec d'autres valeurs")
        lines.setdefault(name, row.row.line)


def _plan_costs(rows: list[PlannedRow], stored: dict[str, Property], names: set[str]) -> None:
    """As many identical rows as are stored are already there; the others are new. `names`: of
    the Properties there will be."""
    left = Counter(
        (name, *_cost_key(cost)) for name, known in stored.items() for cost in known.costs
    )
    seen: set[tuple] = set()
    # The notary costs that do not say which deed they paid for come last: see below.
    for row in sorted(rows, key=lambda row: row.entry.form.category == NOTARY):
        name = row.entry.name
        if name not in names:
            row.status = REFUSED
            row.reason = t("Bien inconnu : « {name} »", name=name)
            continue
        key = (name, *_cost_key(row.entry.form))
        if row.entry.form.category == NOTARY and not left[key]:
            # An older file: the stored row may have been specified since.
            specified = [
                (name, *_cost_key(row.entry.form.model_copy(update={"category": category})))
                for category in (NOTARY_LOAN, NOTARY_PURCHASE)
            ]
            key = next((other for other in specified if left[other]), key)
        if left[key] > 0:
            left[key] -= 1
            row.status = KNOWN
        elif key in seen:
            row.warnings.append(_copy_warning())
        seen.add(key)


def _plan_woz_values(rows: list[PlannedRow], stored: dict[str, Property], names: set[str]) -> None:
    """One per Property and per year."""
    known = {(name, woz.year): woz for name, row in stored.items() for woz in row.woz_values}
    lines: dict[tuple[str, int], int] = {}
    for row in rows:
        if row.entry.name not in names:
            row.status = REFUSED
            row.reason = t("Bien inconnu : « {name} »", name=row.entry.name)
            continue
        key = (row.entry.name, row.entry.form.year)
        _plan_yearly(row, known.get(key), lines.get(key))
        lines.setdefault(key, row.row.line)


def _plan_loan_interests(valid: list[PlannedRow], stored: dict[str, Property]) -> None:
    """One per Loan and per year."""
    loans: dict[tuple[str, str], Loan | LoanForm] = {
        row.entry.loan_key: row.entry.form
        for row in valid
        if row.entry.is_loan and row.status == NEW
    }
    known: dict[tuple[tuple[str, str], int], LoanInterest] = {}
    for name, parent in stored.items():
        for loan in parent.loans:
            loans[name, loan.name] = loan
            known |= {((name, loan.name), row.year): row for row in loan.interests}
    # Meant for another Loan than the one stored, as for the changes.
    differing = {
        row.entry.loan_key
        for row in valid
        if row.entry.is_loan
        and row.status == REFUSED
        and row.entry.loan_key in loans
        and not _is_same(loans[row.entry.loan_key], row.entry.form)
    }
    lines: dict[tuple[tuple[str, str], int], int] = {}
    for row in valid:
        entry = row.entry
        if not entry.is_loan_interest:
            continue
        loan = loans.get(entry.loan_key)
        if loan is None:
            row.status = REFUSED
            row.reason = t("Prêt inconnu : « {name} »", name=entry.loan)
            continue
        key = (entry.loan_key, entry.form.year)
        _plan_yearly(row, known.get(key), lines.get(key))
        lines.setdefault(key, row.row.line)
        if row.status == NEW and entry.loan_key in differing:
            row.status, row.reason = REFUSED, t("La ligne de ce prêt est refusée")
        elif row.status == NEW:
            try:
                check_interest(loan, [], entry.form)
            except FormError as exc:
                row.status, row.reason = REFUSED, exc.message


def _plan_yearly(row: PlannedRow, known: WozValue | LoanInterest | None, line: int | None) -> None:
    """`line`: that of the same year in the file."""
    if line is not None:
        row.status = REFUSED
        row.reason = t("Cette année est déjà sur la ligne {line}", line=line)
    elif known is not None and _rounded(known.amount_eur) == _rounded(row.entry.form.amount_eur):
        row.status = KNOWN
    elif known is not None:
        row.status = REFUSED
        row.reason = t("Un autre montant est déjà enregistré pour cette année")


def _plan_loans(rows: list[PlannedRow], stored: dict[str, Property], names: set[str]) -> None:
    """As the Properties, within each of them."""
    lines: dict[tuple[str, str], int] = {}  # of the Loans seen in the file
    for row in rows:
        entry = row.entry
        key = entry.loan_key
        known = _stored_loan(stored, entry)
        if entry.name not in names:
            row.status = REFUSED
            row.reason = t("Bien inconnu : « {name} »", name=entry.name)
            continue
        if key in lines:
            row.status = REFUSED
            row.reason = t("Ce prêt est déjà sur la ligne {line}", line=lines[key])
        elif known is not None and _is_same(known, entry.form):
            row.status = KNOWN
        elif known is not None:
            row.status = REFUSED
            row.reason = t("Un prêt de ce bien porte déjà ce nom, avec d'autres valeurs")
        lines.setdefault(key, row.row.line)


def _plan_loan_changes(valid: list[PlannedRow], stored: dict[str, Property]) -> None:
    """Counted as the costs, then checked against the schedule, the oldest first: an early
    repayment depends on those before it."""
    loans: dict[tuple[str, str], Loan | LoanForm] = {
        (name, loan.name): loan for name, known in stored.items() for loan in known.loans
    }
    changes: dict[tuple[str, str], list[LoanChange | LoanChangeForm]] = {
        key: list(loan.changes) for key, loan in loans.items()
    }
    # Their changes were meant for another schedule than the one stored.
    differing: set[tuple[str, str]] = set()
    for row in valid:
        key = row.entry.loan_key
        if row.entry.is_loan and row.status == NEW:
            loans[key], changes[key] = row.entry.form, []
        elif row.entry.is_loan and row.status == REFUSED and key in loans:
            stored_loan = loans[key]
            if not _is_same(stored_loan, row.entry.form):
                differing.add(key)
    left = Counter((*key, *_change_key(row)) for key, rows in changes.items() for row in rows)
    seen: set[tuple] = set()
    rows = [row for row in valid if row.entry.is_loan_change]
    for row in sorted(rows, key=lambda row: (row.entry.form.change_date, not _is_rate(row))):
        entry = row.entry
        key = entry.loan_key
        if key not in loans:
            row.status = REFUSED
            row.reason = t("Prêt inconnu : « {name} »", name=entry.loan)
            continue
        change_key = (*key, *_change_key(entry.form))
        if left[change_key] > 0:
            left[change_key] -= 1
            row.status = KNOWN
        elif key in differing:
            row.status = REFUSED
            row.reason = t("La ligne de ce prêt est refusée")
            continue
        else:
            try:
                check_changes(loans[key], changes[key], entry.form)
            except FormError as exc:
                row.status, row.reason = REFUSED, exc.message
                if exc.field == "amount_eur":  # without the amount: the Private mode hides it
                    row.reason = t("Dépasse le capital restant dû à cette date")
                continue
            changes[key].append(entry.form)
            if change_key in seen:
                row.warnings.append(_copy_warning())
        seen.add(change_key)


def _is_rate(row: PlannedRow) -> bool:
    return row.entry.form.kind == RATE_CHANGE


def _copy_warning() -> str:
    return t(
        "Identique à une autre ligne du fichier : vérifiez qu'elle n'a pas été copiée par erreur"
    )


def _stored_loan(stored: dict[str, Property], entry: Entry) -> Loan | None:
    known = stored.get(entry.name)
    loans = known.loans if known else []
    return next((loan for loan in loans if loan.name == entry.loan), None)


# Added after the first files: one that leaves them empty says nothing about them.
LATER_FIELDS = ("main_home_since", "interest_deductible")


def _is_same(stored: Property | Loan, form: PropertyForm | LoanForm) -> bool:
    return all(
        _rounded(getattr(stored, name)) == _rounded(getattr(form, name))
        for name in type(form).model_fields
        if name not in LATER_FIELDS or getattr(form, name) is not None
    )


def _cost_key(row: PropertyCost | PropertyCostForm) -> tuple:
    return tuple(_rounded(getattr(row, name)) for name in PropertyCostForm.model_fields)


def _change_key(row: LoanChange | LoanChangeForm) -> tuple:
    return tuple(_rounded(getattr(row, name)) for name in LoanChangeForm.model_fields)


def _rounded(value: object) -> object:
    """A spreadsheet drops the last digits of a number."""
    return round(value, 8) if isinstance(value, float) else value


# Two confirmations at once would both find that nothing was imported yet.
_import_lock = Lock()


def run_import(
    session: Session, settings: Settings, text: str, *, previewed: str
) -> tuple[ImportPlan, bool]:
    """Save what the plan imports, all of it or nothing. The boolean says whether it did: not
    when the plan is no longer the one shown (`previewed`, its signature), nor when there is
    nothing to import."""
    with _import_lock:
        plan = plan_import(session, settings, text)
        if plan.signature != previewed or not plan.to_import:
            return plan, False
        try:
            properties = _stored(session)
            entries = [row.entry for row in plan.to_import]
            # The Properties first, then the Loans: their rows may come before them in the file.
            for entry in entries:
                if entry.is_property:
                    properties[entry.name] = new_property(entry.form)
                    session.add(properties[entry.name])
            loans = {
                (name, loan.name): loan
                for name, known in properties.items()
                for loan in known.loans
            }
            for entry in entries:
                if entry.is_loan:
                    loans[entry.loan_key] = new_loan(properties[entry.name], entry.form)
            for entry in entries:
                if entry.is_cost:
                    new_cost(properties[entry.name], entry.form)
                elif entry.is_loan_change:
                    new_change(loans[entry.loan_key], entry.form)
                elif entry.is_loan_interest:
                    new_interest(loans[entry.loan_key], entry.form)
                elif entry.is_woz_value:
                    new_woz_value(properties[entry.name], entry.form)
            session.commit()
        except Exception:
            session.rollback()
            raise
        return plan, True
