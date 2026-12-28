"""What every history list shares (Sales and Income): its groups by year and its filters."""

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Generic, TypeVar

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.i18n import name_key
from app.models import Asset, Envelope
from app.services import envelopes
from app.services.portfolio import distinct_label

MAX_FLAT_ROWS = 10  # a longer list is grouped by year

Row = TypeVar("Row")


@dataclass(frozen=True)
class YearGroup(Generic[Row]):
    year: int
    rows: list[Row]
    total_eur: float


def by_year(
    rows: Sequence[Row], day: Callable[[Row], date], amount_eur: Callable[[Row], float]
) -> list[YearGroup[Row]]:
    """The groups of `rows`, the most recent year first; empty when the list is short enough
    to be shown in full. The rows keep their order."""
    if len(rows) <= MAX_FLAT_ROWS:
        return []
    years: dict[int, list[Row]] = {}
    for row in rows:
        years.setdefault(day(row).year, []).append(row)
    return [
        YearGroup(year, years[year], sum(amount_eur(row) for row in years[year]))
        for year in sorted(years, reverse=True)
    ]


@dataclass(frozen=True)
class Filter:
    """A menu above a list."""

    choices: list[tuple[int, str]]  # value and label
    chosen: int | None  # None: no filter


def envelope_filter(session: Session, listed: Collection[Envelope], chosen: int | None) -> Filter:
    """Only the Envelopes that have rows, and the chosen one: its last row may just have been
    deleted. An unknown one filters nothing."""
    choices = [
        (envelope.id, envelope.name)
        for envelope in envelopes.all_envelopes(session)
        if envelope in listed or envelope.id == chosen
    ]
    return _filter(choices, chosen)


def asset_filter(session: Session, listed: Collection[Asset], chosen: int | None) -> Filter:
    """The same for the Assets."""
    assets = [
        asset for asset in session.scalars(select(Asset)) if asset in listed or asset.id == chosen
    ]
    assets.sort(key=lambda asset: name_key(asset.name))
    return _filter([(asset.id, distinct_label(asset, assets)) for asset in assets], chosen)


def year_filter(listed: Collection[int], chosen: int | None) -> Filter:
    if chosen is not None and not date.min.year <= chosen <= date.max.year:
        chosen = None
    years = sorted({*listed} | ({chosen} if chosen else set()), reverse=True)
    return _filter([(year, str(year)) for year in years], chosen)


def _filter(choices: list[tuple[int, str]], chosen: int | None) -> Filter:
    return Filter(choices, chosen if chosen in dict(choices) else None)
