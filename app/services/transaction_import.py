"""Importing purchases, Sales, Share splits and Fees in units: what each row of the file would
become (the plan, shown as a preview, which writes nothing), then saving it. Works like
income_import.py.

An Asset already known keeps its properties: the file only describes the new ones.

A Share split is about an Asset in every Envelope. Nothing says whether the purchases before it
were already corrected by hand: the preview shows the quantities before and after.
"""

import hashlib
import math
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import accumulate
from threading import Lock

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app import calc
from app.calc import EUR
from app.config import Settings
from app.formatting import format_quantity
from app.i18n import name_key, t
from app.models import Asset, Envelope, PriceHistory, RecordedSplit, Transaction, UnitFee
from app.providers.base import FxProvider, FxQuote
from app.services import history, income, lots, pricing, transaction_file
from app.services.csv_file import FileRow
from app.services.fx import rates_for_import
from app.services.transaction_file import Entry, FeeEntry, SplitEntry, TransactionEntry
from app.timeutil import local_today, utc_now

# What becomes of a row.
NEW = "new"
DUPLICATE = "duplicate"  # another row of the file, id included, repeated: only if ticked
KNOWN = "known"  # one of the copies already stored: imported only if ticked
BLOCKED = "blocked"  # its Envelope does not exist
# Invalid, a Sale above the Open quantity, a Fee in units not below it, a split of nothing.
REFUSED = "refused"

ACCEPT_CHOICE = "accept:"  # + line, present when ticked: name of a choice in the preview page

Key = tuple[object, ...]
Listing = tuple[str, str]  # ISIN and exchange


@dataclass(frozen=True)
class QuantityChange:
    """What a Share split or a Fee in units makes of one Position."""

    envelope_name: str
    before: float
    after: float


@dataclass(frozen=True)
class SameDayPurchase:
    """What was bought in one Envelope on the day of a Share split: already in the new unit."""

    envelope_name: str
    quantity: float


@dataclass
class PlannedRow:
    row: FileRow[Entry]
    status: str
    envelope: Envelope | None = None
    asset: Asset | None = None  # None: created by the import
    reason: str | None = None  # why it is blocked or refused
    warnings: list[str] = field(default_factory=list)
    stored_copies: int = 0
    is_copy: bool = False  # it can be ticked, and still is one once refused for being in excess
    is_accepted: bool = False  # a copy that is ticked
    # Of a split that will be imported, by name of Envelope; of such a Fee in units, only one.
    quantities: list[QuantityChange] = field(default_factory=list)
    # Of a split: the shares bought on its day, which it does not multiply.
    bought_that_day: list[SameDayPurchase] = field(default_factory=list)

    @property
    def entry(self) -> Entry | None:
        return self.row.entry

    @property
    def is_split(self) -> bool:
        return isinstance(self.entry, SplitEntry)

    @property
    def is_fee(self) -> bool:
        return isinstance(self.entry, FeeEntry)

    @property
    def is_trade(self) -> bool:
        """A purchase or a Sale."""
        return isinstance(self.entry, TransactionEntry)

    @property
    def is_taken(self) -> bool:
        """It lowers the Open quantity: a Sale or a Fee in units."""
        return self.is_fee or (self.is_trade and self.entry.is_sale)

    @property
    def will_be_imported(self) -> bool:
        return self.status == NEW or (self.status in (DUPLICATE, KNOWN) and self.is_accepted)


@dataclass
class ImportPlan:
    rows: list[PlannedRow]

    def of_status(self, status: str) -> list[PlannedRow]:
        return [row for row in self.rows if row.status == status]

    @property
    def to_import(self) -> list[PlannedRow]:
        return [row for row in self.rows if row.will_be_imported]

    @property
    def signature(self) -> str:
        """Changes with anything that was shown, except what is ticked: that needs no second
        look, unless it changes what becomes of another row. The copies already stored count,
        so that the same confirmation sent twice does not add a ticked row twice. So do the
        quantities around a split or a Fee in units, which ticking a purchase may change."""
        shown = [
            (
                row.row.line,
                row.status,
                row.envelope and row.envelope.id,
                row.asset and row.asset.id,
                row.stored_copies,
                row.quantities,
                row.bought_that_day,
            )
            for row in self.rows
        ]
        return hashlib.sha256(repr(shown).encode()).hexdigest()


# ---- the plan ------------------------------------------------------------------


def plan_import(
    session: Session, settings: Settings, text: str, choices: Mapping[str, str]
) -> ImportPlan:
    """Reads the database, never writes to it nor calls a provider. Raises FormError when the
    file as a whole is refused."""
    file_rows = transaction_file.read(text, local_today(settings.display_timezone))
    envelopes = {envelope.name: envelope for envelope in session.scalars(select(Envelope))}
    assets = {(asset.isin, asset.exchange): asset for asset in session.scalars(select(Asset))}
    # The currency of each listing: as stored, or that of its first valid purchase in the file.
    currencies = {listing: asset.currency for listing, asset in assets.items()}
    for entry in (row.entry for row in file_rows):
        if not isinstance(entry, TransactionEntry) or entry.is_sale:
            continue
        envelope = envelopes.get(entry.envelope_name)
        if envelope is not None and not _is_before_opening(entry, envelope):
            currencies.setdefault(entry.listing, entry.form.currency)
    stored = Counter(
        _key_of_stored(row)
        for row in session.scalars(select(Transaction).options(joinedload(Transaction.asset)))
    )
    stored.update(
        _key_of_stored_fee(fee)
        for fee in session.scalars(select(UnitFee).options(joinedload(UnitFee.asset)))
    )
    copies: dict[Key, list[PlannedRow]] = defaultdict(list)

    planned = []
    for row in file_rows:
        entry = row.entry
        if entry is None:
            planned.append(PlannedRow(row, REFUSED, reason=row.error))
            continue
        if isinstance(entry, SplitEntry):
            planned.append(PlannedRow(row, NEW, asset=assets.get(entry.listing)))
            continue
        envelope = envelopes.get(entry.envelope_name)
        if envelope is None:
            reason = t("Compte inconnu : « {name} »", name=entry.envelope_name)
            planned.append(PlannedRow(row, BLOCKED, reason=reason))
            continue
        plan = PlannedRow(row, NEW, envelope, assets.get(entry.listing))
        planned.append(plan)
        plan.reason = _why_refused(entry, envelope, currencies)
        if plan.reason is not None:
            plan.status = REFUSED
            continue

        plan.is_accepted = f"{ACCEPT_CHOICE}{row.line}" in choices
        plan.warnings = _warnings(plan, currencies)
        copies[_key(envelope.id, entry)].append(plan)
    for key, rows in copies.items():
        _count_copies(rows, stored[key])
    splits = [row for row in planned if row.is_split]
    _recognise_splits(splits)
    positions = _positions(planned)
    _refuse_groupings(splits, positions)
    _refuse_oversold(positions, splits)
    _show_quantities(splits, positions)
    _show_fee_quantities(positions, splits)
    return ImportPlan(planned)


def _count_copies(rows: list[PlannedRow], stored: int) -> None:
    """Rows that are copies of each other, in the order of the file: as many as are stored are
    known, the others are new. A row that repeats the id of another one is not a movement of its
    own: it is counted last, so that it never takes the place of a real one."""
    ids: set[str] = set()
    movements, repeated = [], []
    for row in rows:
        transaction_id = row.entry.transaction_id
        (repeated if transaction_id and transaction_id in ids else movements).append(row)
        ids.add(transaction_id)
    for rank, row in enumerate(movements + repeated):
        row.stored_copies = stored
        if rank < stored:
            row.status = KNOWN
        elif rank >= len(movements):
            row.status = DUPLICATE
        elif rank > 0 and "" in ids:  # different ids say that they are different orders
            row.warnings.append(
                t(
                    "Identique à une autre ligne du fichier : "
                    "vérifiez qu'elle n'a pas été copiée par erreur"
                )
            )
        row.is_copy = row.status != NEW


def _key(envelope_id: int, entry: TransactionEntry | FeeEntry) -> Key:
    """Two rows with the same key are copies of each other. The FX rate does not count: it may
    be left empty in the file."""
    form = entry.form
    if isinstance(entry, FeeEntry):
        fee = (form.trade_date, form.quantity, form.unit_price)
        return (envelope_id, *entry.listing, "fee_units", *_rounded(*fee))
    origin = None if entry.is_sale else form.origin
    trade = (form.trade_date, form.quantity, form.unit_price, form.fees)
    return (envelope_id, *entry.listing, origin, *_rounded(*trade))


def _key_of_stored(row: Transaction) -> Key:
    origin = None if row.is_sale else row.origin
    trade = (row.trade_date, row.quantity, row.unit_price, row.fees)
    return (row.envelope_id, row.asset.isin, row.asset.exchange, origin, *_rounded(*trade))


def _key_of_stored_fee(fee: UnitFee) -> Key:
    own = (fee.fee_date, fee.quantity, fee.unit_price)
    return (fee.envelope_id, fee.asset.isin, fee.asset.exchange, "fee_units", *_rounded(*own))


def _rounded(day: date, *numbers: float | None) -> Key:
    """A spreadsheet drops the last digits of a number. None: not given."""
    return (day, *(None if number is None else round(number, 8) for number in numbers))


def _is_before_opening(entry: TransactionEntry, envelope: Envelope) -> bool:
    """A purchase dated before its Envelope was opened."""
    opened_on = envelope.opening_date
    return not entry.is_sale and opened_on is not None and entry.form.trade_date < opened_on


def _why_refused(
    entry: TransactionEntry | FeeEntry, envelope: Envelope, currencies: dict[Listing, str]
) -> str | None:
    form = entry.form
    if isinstance(entry, FeeEntry):
        if form.unit_price is None:
            return None  # nothing is in its currency
    elif _is_before_opening(entry, envelope):
        return t("Date antérieure à l'ouverture du compte")
    currency = currencies.get(entry.listing, form.currency)
    if currency != form.currency:
        return lots.other_currency_message(form.exchange, currency)
    return None


def _warnings(plan: PlannedRow, currencies: dict[Listing, str]) -> list[str]:
    isin, exchange = plan.entry.listing
    others = [other for other in currencies if other[0] == isin and other[1] != exchange]
    if plan.asset is None and others:
        return [
            t("Cet ISIN est déjà connu sur une autre place de cotation : un autre actif sera créé")
        ]
    return []


# ---- what the rows do to each Position ------------------------------------------


@dataclass
class _Position:
    """One Asset in one Envelope: what is stored of it, and the rows of the file about it."""

    envelope: Envelope
    stored: list[calc.Movement]  # with the recorded splits of the Asset
    rows: list[PlannedRow] = field(default_factory=list)  # purchases, Sales and Fees in units

    def movements(
        self, splits: list[PlannedRow], *, with_new_taken: bool = True
    ) -> list[calc.Movement]:
        """Once the rows that will be imported are. `splits`: those of the Asset.
        `with_new_taken`: with the new Sales and Fees in units too."""
        rows = [row for row in self.rows if with_new_taken or not row.is_taken]
        added = [_movement(row) for row in splits + rows if row.will_be_imported]
        return self.stored + added


_Positions = dict[Listing, dict[int, _Position]]  # by id of Envelope


def _positions(planned: list[PlannedRow]) -> _Positions:
    """Those of every Asset that the file is about, in every Envelope."""
    positions: _Positions = defaultdict(dict)
    listed = [row for row in planned if row.is_split or row.envelope is not None]
    for listing, asset in {row.entry.listing: row.asset for row in listed if row.asset}.items():
        splits = history.split_movements(asset)
        by_envelope: dict[Envelope, list[Transaction]] = defaultdict(list)
        for transaction in asset.transactions:
            by_envelope[transaction.envelope].append(transaction)
        for envelope in {**by_envelope, **{r.envelope: [] for r in listed if r.envelope}}:
            trades = history.trade_movements(by_envelope.get(envelope, []))
            fees = history.fee_movements(asset, envelope.id)
            positions[listing][envelope.id] = _Position(envelope, splits + fees + trades)
    for row in listed:
        if row.envelope is not None:
            new = _Position(row.envelope, [])
            positions[row.entry.listing].setdefault(row.envelope.id, new).rows.append(row)
    return positions


def _recognise_splits(splits: list[PlannedRow]) -> None:
    """An Asset has one split a day: the same one again is a duplicate, never imported, and
    another ratio is refused."""
    known: dict[tuple[Listing, date], tuple[float, str]] = {}  # ratio, and what a copy of it is
    for row in splits:
        for split in row.asset.recorded_splits if row.asset else []:
            known[row.entry.listing, split.split_date] = split.ratio, KNOWN
    for row in splits:
        form = row.entry.form
        key = row.entry.listing, form.trade_date
        if key not in known:
            known[key] = form.ratio, DUPLICATE
            continue
        ratio, status = known[key]
        if round(ratio, 8) == round(form.ratio, 8):
            row.status = status
        else:
            row.status = REFUSED
            row.reason = t(
                "Une division avec un autre ratio est déjà connue à cette date : {ratio}",
                ratio=format_quantity(ratio),
            )


def _refuse_groupings(splits: list[PlannedRow], positions: _Positions) -> None:
    """Refuse a split that would leave a stored Sale or Fee in units without enough shares, as one
    that groups them can."""
    accepted: dict[Listing, list[PlannedRow]] = defaultdict(list)
    for row in _by_date(splits):
        of_asset = accepted[row.entry.listing]
        for position in positions[row.entry.listing].values():
            movements = position.movements([*of_asset, row], with_new_taken=False)
            oversold = calc.allocate(movements).oversold
            if oversold:
                row.status = REFUSED
                error = history.oversold_error(oversold, _movement(row).key)
                row.reason = error.private_message
                break
        else:
            of_asset.append(row)


def _show_quantities(splits: list[PlannedRow], positions: _Positions) -> None:
    """What each new split makes of the shares held the day before, in each Envelope, and those
    bought on its day, which stay as they are. Refuse one that finds neither: it changes nothing,
    so that no other row depended on it."""
    for row in _by_date(splits):
        form = row.entry.form
        own = [other for other in splits if other.entry.listing == row.entry.listing]
        for position in positions[row.entry.listing].values():
            name, movements = position.envelope.name, position.movements(own)
            quantities = calc.open_quantities(movements)
            before = calc.last_at(quantities, form.trade_date - timedelta(days=1))
            if before:
                after = before * form.ratio
                row.quantities.append(QuantityChange(name, before, after))
            bought = sum(
                move.content.quantity
                for move in movements
                if isinstance(move.content, calc.Lot) and move.trade_date == form.trade_date
            )
            if bought:
                row.bought_that_day.append(SameDayPurchase(name, bought))
        row.quantities.sort(key=lambda quantity: name_key(quantity.envelope_name))
        row.bought_that_day.sort(key=lambda purchase: name_key(purchase.envelope_name))
        if not row.quantities and not row.bought_that_day:
            row.status = REFUSED
            row.reason = t("Cet actif n'était détenu ni la veille ni le jour de cette division")


def _show_fee_quantities(positions: _Positions, splits: list[PlannedRow]) -> None:
    """What was held just before and just after each Fee in units to import, in the unit of its
    day."""
    for listing, by_envelope in positions.items():
        own_splits = [row for row in splits if row.entry.listing == listing]
        for position in by_envelope.values():
            fees = [row for row in position.rows if row.is_fee and row.will_be_imported]
            if fees:
                found = calc.allocate(position.movements(own_splits)).fee_quantities
                for row in fees:
                    change = QuantityChange(position.envelope.name, *found[_movement(row).key])
                    row.quantities.append(change)


def _by_date(splits: list[PlannedRow]) -> list[PlannedRow]:
    """Those that would be imported, the oldest first."""
    new = [row for row in splits if row.will_be_imported]
    return sorted(new, key=lambda row: row.entry.form.trade_date)


def _refuse_oversold(positions: _Positions, splits: list[PlannedRow]) -> None:
    """Refuse the Sales that would exceed the Open quantity at their date and the Fees in units that
    would not be below it, or those that would do so to a stored one. The rows to import are judged
    together with what is stored."""
    for listing, by_envelope in positions.items():
        own_splits = [row for row in splits if row.entry.listing == listing]
        for position in by_envelope.values():
            taken = [row for row in position.rows if row.is_taken and row.will_be_imported]
            if not taken:
                continue
            room = _Room(position.movements(own_splits, with_new_taken=False))
            # One by one, in the order of the replay: only those in excess are refused.
            for row in sorted(taken, key=lambda row: calc.fifo_rank(_movement(row))):
                movement = _movement(row)
                oversold = room.take(movement)
                if oversold is not None:
                    row.status = REFUSED
                    error = history.oversold_error([oversold], movement.key)
                    row.reason = error.private_message


class _Room:
    """What can still be taken from a Position, by Sales and Fees in units added in the order of the
    replay. The same answer as calc.allocate, without replaying the whole Position for each of them.

    A fee is shared between the Lots, but only its quantity counts here. Unlike a Sale, it must
    leave something.

    A Share split between two Sales changes the unit of their quantities. Everything here is in
    the last unit, the one that every split leads to, so that they can be added up."""

    def __init__(self, movements: list[calc.Movement]) -> None:
        self._movements = calc.in_fifo_order(movements)
        self._ranks = [calc.fifo_rank(movement) for movement in self._movements]
        self._splits = [
            (movement.trade_date, movement.content.ratio)
            for movement in self._movements
            if isinstance(movement.content, calc.Split)
        ]
        # After each movement: what is held, then how much more can be taken before it. Only a Sale
        # or a fee can lack shares.
        self._held: list[float] = []
        self._spare: list[float] = []
        held = 0.0
        for movement in self._movements:
            content, unit = movement.content, self._unit(movement.trade_date)
            if isinstance(content, calc.Lot):
                held += content.quantity * unit
            elif not isinstance(content, calc.Split):
                held -= content.quantity * unit
            is_taken = isinstance(content, calc.Sale | calc.UnitFee)
            if abs(held) <= calc.QUANTITY_TOLERANCE * unit:
                held = 0.0  # drops float residues
            self._held.append(held)
            self._spare.append(held + self._tolerance(movement) if is_taken else math.inf)
        # The least that can be taken from each movement on.
        self._least = list(accumulate(reversed(self._spare), min))[::-1]
        self._taken = 0.0  # by what was added so far: none is later than the next one

    def _unit(self, day: date) -> float:
        """What one share of `day` has become in the last unit."""
        return calc.ratio_after(self._splits, day)

    def _tolerance(self, movement: calc.Movement) -> float:
        """That of a quantity on its day. A Sale may exceed what is held by it; a fee must leave
        more than it."""
        tolerance = calc.QUANTITY_TOLERANCE * self._unit(movement.trade_date)
        return -tolerance if isinstance(movement.content, calc.UnitFee) else tolerance

    def take(self, movement: calc.Movement) -> calc.Movement | None:
        """Add this Sale or fee; or, when there is not enough for it, the first one left without
        enough shares: this one, or a stored one that comes after it."""
        taken = self._taken + movement.content.quantity * self._unit(movement.trade_date)
        after = bisect_right(self._ranks, calc.fifo_rank(movement))
        if not after or self._held[after - 1] + self._tolerance(movement) < taken:
            return movement
        if after < len(self._least) and self._least[after] < taken:
            later = range(after, len(self._spare))
            return self._movements[next(n for n in later if self._spare[n] < taken)]
        self._taken = taken
        return None


def _movement(row: PlannedRow) -> calc.Movement:
    key, entry = ("line", row.row.line), row.entry
    if isinstance(entry, SplitEntry):
        return calc.Movement(key, entry.form.trade_date, calc.Split(entry.form.ratio))
    if isinstance(entry, FeeEntry):
        return calc.Movement(key, entry.form.trade_date, calc.UnitFee(entry.form.quantity))
    return history.movement_of_form(key, entry.form, calc.Sale if entry.is_sale else calc.Lot)


# ---- saving --------------------------------------------------------------------

# Two confirmations at once would both find that nothing was imported yet.
_import_lock = Lock()


def run_import(
    session: Session,
    fx_provider: FxProvider,
    settings: Settings,
    text: str,
    choices: Mapping[str, str],
    *,
    previewed: str,
) -> tuple[ImportPlan, bool]:
    """Save what the plan imports, all of it or nothing. The boolean says whether it did: not
    when the plan is no longer the one shown (`previewed`, its signature), nor when there is
    nothing to import. Raises FormError when a rate is missing."""
    with _import_lock:
        plan = plan_import(session, settings, text, choices)
        if plan.signature != previewed or not plan.to_import:
            return plan, False
        needed = {
            (row.entry.form.currency, row.entry.form.trade_date)
            for row in plan.to_import
            if not row.is_split and row.entry.needs_rate
        }
        # First every rate: looking one up commits it to the cache.
        rates = rates_for_import(session, fx_provider, settings, needed)
        try:
            _save(session, plan, rates)
            session.commit()
        except Exception:
            session.rollback()
            raise
        return plan, True


def _save(
    session: Session,
    plan: ImportPlan,
    rates: dict[tuple[str, date], FxQuote],
) -> None:
    rows = [row for row in plan.to_import if row.is_trade]
    created = _create_assets(session, rows)
    _store_typed_prices(session, plan, created)
    # In the order of the file, which breaks the ties of a day.
    for row in rows:
        asset = row.asset or created[row.entry.listing]
        session.add(_transaction(row, asset, rates))
    for row in plan.to_import:
        if row.is_split:
            asset, form = row.asset or created[row.entry.listing], row.entry.form
            session.add(RecordedSplit(asset=asset, split_date=form.trade_date, ratio=form.ratio))
        elif row.is_fee:
            session.add(_unit_fee(row, row.asset or created[row.entry.listing], rates))
    positions = {
        (asset.id, row.envelope.id): (asset, row.envelope)
        for row in rows
        if not row.entry.is_sale
        for asset in [row.asset or created[row.entry.listing]]
    }
    for asset, envelope in positions.values():
        income.attach_to_asset(session, asset, envelope)


def _rate_of(
    row: PlannedRow, rates: dict[tuple[str, date], FxQuote]
) -> tuple[float | None, str | None]:
    """The FX rate of a row and its source: as typed, or the one looked up for its date."""
    form = row.entry.form
    if row.entry.needs_rate:
        quote = rates[form.currency, form.trade_date]
        return quote.rate, quote.source
    return form.fx_rate, form.fx_source


def _unit_fee(row: PlannedRow, asset: Asset, rates: dict[tuple[str, date], FxQuote]) -> UnitFee:
    form = row.entry.form
    rate, source = _rate_of(row, rates)
    return UnitFee(
        asset=asset,
        envelope=row.envelope,
        fee_date=form.trade_date,
        quantity=form.quantity,
        unit_price=form.unit_price,
        fx_rate=rate,
        fx_source=source,
    )


def _create_assets(session: Session, rows: list[PlannedRow]) -> dict[Listing, Asset]:
    """The new Assets, each described by its first row with a ticker, or by its first row; what
    that one leaves empty may be on another."""
    by_listing: dict[Listing, list[TransactionEntry]] = defaultdict(list)
    for row in rows:
        if row.asset is None:
            by_listing[row.entry.listing].append(row.entry)
    created = {}
    for listing, entries in by_listing.items():
        form = next((entry.form for entry in entries if entry.form.ticker), entries[0].form)
        charges = (entry.form.ongoing_charges_pct for entry in entries)
        discounts = (entry.espp_discount_pct for entry in entries)
        asset = Asset(
            isin=form.isin,
            exchange=form.exchange,
            currency=form.currency,
            price_scale=form.price_scale,
            name=form.name,
            asset_type=form.asset_type,
            ticker=form.ticker or None,
            manual_price=form.manual_price,
            ongoing_charges_pct=_first(charges),
            espp_discount_pct=_first(discounts),
        )
        session.add(asset)
        created[listing] = asset
    session.flush()  # the prices need the ids
    return created


def _store_typed_prices(session: Session, plan: ImportPlan, created: dict[Listing, Asset]) -> None:
    """The typed prices of the Assets the import is about. An export writes them on a single row,
    which may itself be left out: they are read from every valid one. A known Asset only gains
    the days it lacks."""
    assets = created | {row.entry.listing: row.asset for row in plan.to_import if row.asset}
    typed: dict[Listing, dict[date, float]] = defaultdict(dict)
    for entry in (row.entry for row in plan.rows):
        if isinstance(entry, TransactionEntry) and entry.typed_prices:
            typed[entry.listing].update(entry.typed_prices)
    for listing, asset in assets.items():
        if not asset.manual_price or listing not in typed:
            continue
        of_asset = select(PriceHistory.price_date).where(PriceHistory.asset_id == asset.id)
        known_days = set(session.scalars(of_asset))
        for day, price in typed[listing].items():
            if day not in known_days:
                raw_price = price / asset.price_scale
                pricing.store_price(session, asset.id, day, raw_price, "manual", utc_now())


def _first(values):
    """The first one that is filled in."""
    return next((value for value in values if value is not None), None)


def _transaction(
    row: PlannedRow, asset: Asset, rates: dict[tuple[str, date], FxQuote]
) -> Transaction:
    form = row.entry.form
    rate, source = _rate_of(row, rates)
    return Transaction(
        asset=asset,
        envelope=row.envelope,
        type="sell" if row.entry.is_sale else "buy",
        origin=form.origin,
        trade_date=form.trade_date,
        quantity=form.quantity,
        unit_price=form.unit_price,
        market_price=form.market_price,
        fees=form.fees,
        fx_rate=None if asset.currency == EUR else rate,
        fx_source=None if asset.currency == EUR else source,
    )
