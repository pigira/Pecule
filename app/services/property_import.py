"""Importing Properties, their Acquisition costs and their Works: what each row of the file would
become (the plan, shown as a preview, which writes nothing), then saving it. Works like
envelope_import.py for the Properties, whose names are unique, and like transaction_import.py
for the rest: identical rows are counted.

One file for the three kinds of row: `type` tells them apart, and `name` is always that of the
Property."""

import hashlib
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from threading import Lock

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.i18n import t
from app.models import COST_CATEGORIES, Property, PropertyCost
from app.schemas import PropertyCostForm, PropertyForm
from app.services.csv_file import Cells, FileRow, read_rows, why_invalid
from app.services.properties import new_cost, new_property
from app.timeutil import local_today

REQUIRED_COLUMNS = ["name", "type", "date", "amount_eur"]
PURCHASE = "purchase"  # the `type` of a Property; those of its costs are their kinds
# The columns that do not have the name of their field.
COLUMNS = {"purchase_date": "date", "cost_date": "date", "price_eur": "amount_eur"}

# What becomes of a row.
NEW = "new"
KNOWN = "known"  # already there
REFUSED = "refused"


@dataclass(frozen=True)
class Entry:
    name: str  # of the Property
    form: PropertyForm | PropertyCostForm

    @property
    def is_property(self) -> bool:
        return isinstance(self.form, PropertyForm)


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
    _plan_costs([row for row in valid if not row.entry.is_property], stored, names)
    return ImportPlan(planned)


def _stored(session: Session) -> dict[str, Property]:
    found = session.scalars(select(Property).options(selectinload(Property.costs)))
    return {row.name: row for row in found}


def _entry(cells: Cells, today: date) -> Entry:
    """Raises ValueError, with a message to show, when the row is invalid."""
    name, kind = cells.text("name"), cells.text("type").lower()
    model: type[PropertyForm] | type[PropertyCostForm]
    if kind == PURCHASE:
        model = PropertyForm
        values = {
            "country": cells.text("country"),
            "use": cells.text("use").lower(),
            "purchase_date": cells.day("date"),
            "price_eur": cells.real("amount_eur"),
            "share_pct": cells.real("share_pct"),
            "address": cells.text("address"),
        }
    elif kind in COST_CATEGORIES:
        model = PropertyCostForm
        values = {
            "kind": kind,
            "category": cells.text("category").lower(),
            "cost_date": cells.day("date"),
            "amount_eur": cells.real("amount_eur"),
            "note": cells.text("note"),
        }
    else:
        raise ValueError(t("Type inconnu : « {type} »", type=kind[:20]))
    try:
        form = model.model_validate({"name": name, **values}, context={"today": today})
    except ValidationError as exc:
        raise ValueError(why_invalid(exc, COLUMNS)) from None
    # As the form keeps it, when it is cut.
    return Entry(form.name if isinstance(form, PropertyForm) else name[:100], form)


def _plan_properties(rows: list[PlannedRow], stored: dict[str, Property]) -> None:
    lines: dict[str, int] = {}  # of the names seen in the file
    for row in rows:
        name = row.entry.name
        known = stored.get(name)
        if name in lines:
            row.status = REFUSED
            row.reason = t("Ce nom est déjà sur la ligne {line}", line=lines[name])
        elif known is not None and _values(known) == _values(row.entry.form):
            row.status = KNOWN
        elif known is not None:
            row.status = REFUSED
            row.reason = t("Un bien porte déjà ce nom, avec d'autres valeurs")
        lines.setdefault(name, row.row.line)


def _plan_costs(rows: list[PlannedRow], stored: dict[str, Property], names: set[str]) -> None:
    """As many identical rows as are stored are already there; the others are new. `names`: of
    the Properties there will be."""
    left = Counter(
        (name, *_cost_key(cost)) for name, owner in stored.items() for cost in owner.costs
    )
    seen: set[tuple] = set()
    for row in rows:
        name = row.entry.name
        if name not in names:
            row.status = REFUSED
            row.reason = t("Bien inconnu : « {name} »", name=name)
            continue
        key = (name, *_cost_key(row.entry.form))
        if left[key] > 0:
            left[key] -= 1
            row.status = KNOWN
        elif key in seen:
            row.warnings.append(
                t(
                    "Identique à une autre ligne du fichier : "
                    "vérifiez qu'elle n'a pas été copiée par erreur"
                )
            )
        seen.add(key)


def _values(row: Property | PropertyForm) -> list[object]:
    return [_rounded(getattr(row, name)) for name in PropertyForm.model_fields]


def _cost_key(row: PropertyCost | PropertyCostForm) -> tuple:
    return tuple(_rounded(getattr(row, name)) for name in PropertyCostForm.model_fields)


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
            owners = _stored(session)
            entries = [row.entry for row in plan.to_import]
            # The Properties first: their costs may come before them in the file.
            for entry in entries:
                if entry.is_property:
                    owners[entry.name] = new_property(entry.form)
                    session.add(owners[entry.name])
            for entry in entries:
                if not entry.is_property:
                    new_cost(owners[entry.name], entry.form)
            session.commit()
        except Exception:
            session.rollback()
            raise
        return plan, True
