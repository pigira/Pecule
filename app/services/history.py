"""The history of a Position: its Lots, its Sales, its Fees in units and the Share splits of its
Asset, as calc.py replays them.

Everything about Sales is derived from it on every read (see docs/adr/0001): which Lots
are still open, and whether a change would leave a Sale or a fee without enough shares.
"""

from collections.abc import Hashable, Iterable
from dataclasses import replace
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import calc
from app.calc import EUR
from app.formatting import format_date, format_quantity
from app.i18n import t
from app.models import Asset, Envelope, RecordedSplit, Transaction, UnitFee
from app.providers.base import ShareSplit
from app.schemas import LotForm, SaleForm
from app.services.errors import FormError


def replay(transactions: Iterable[Transaction], fallback_rate: float = 1.0) -> calc.Allocation:
    """Allocate the Sales of one Asset in one Envelope. `transactions`: all of them, or all until
    some day. The keys of the Lots and of the Sales are transaction ids.

    A foreign transaction always has a rate (the forms require it). `fallback_rate`
    stands in for it should one be missing anyway.
    """
    return calc.allocate(movements(transactions, fallback_rate))


def open_lots(asset: Asset, fallback_rate: float = 1.0) -> list[tuple[Transaction, calc.Lot]]:
    """The Lots of an Asset not sold in full, in every Envelope, oldest first, each with
    what is left of it."""
    remaining: dict[object, calc.Lot] = {}
    for allocation in _replay_envelopes(asset, fallback_rate):
        remaining.update(allocation.open_lots)
    lots = [(row, remaining[row.id]) for row in asset.transactions if row.id in remaining]
    return sorted(lots, key=lambda lot: (lot[0].trade_date, lot[0].id))


def sales(asset: Asset, fallback_rate: float = 1.0) -> list[tuple[Transaction, calc.SaleResult]]:
    """The Sales of an Asset, in every Envelope, each with what it realized."""
    realized: dict[object, calc.SaleResult] = {}
    for allocation in _replay_envelopes(asset, fallback_rate):
        realized.update(allocation.realized)
    return [(row, realized[row.id]) for row in asset.transactions if row.id in realized]


def _replay_envelopes(asset: Asset, fallback_rate: float) -> list[calc.Allocation]:
    """One allocation per Envelope: FIFO never crosses them."""
    by_envelope: dict[int, list[Transaction]] = {}
    for transaction in asset.transactions:
        by_envelope.setdefault(transaction.envelope_id, []).append(transaction)
    return [replay(transactions, fallback_rate) for transactions in by_envelope.values()]


def open_quantities(
    asset: Asset, envelope: Envelope, *, without: Transaction | None = None
) -> list[tuple[date, float]]:
    """The Open quantity of a Position from each date on which it changed, oldest first.
    `without`: a Sale being edited, which must not count as already sold."""
    rows = [
        row for row in asset.transactions if row.envelope_id == envelope.id and row is not without
    ]
    return calc.open_quantities(movements(rows))


# ---- checking a change ------------------------------------------------------------
#
# Every change to a Lot, a Sale or a Share split is first simulated: it is refused (FormError) if
# a Sale would then exceed the Open quantity at its date, or a Fee in units not be below it. Call
# these before touching any object, so that a refusal leaves nothing to undo. Deleting a fee needs
# no check: it only leaves more shares.

# The stored Lots, Sales and Fees in units of an Asset, each kind in order of entry:
# key -> (Envelope id, movement).
_Entries = dict[Hashable, tuple[int, calc.Movement]]
_NEW = None  # the key of a transaction that has no id yet


def check_add(session: Session, asset: Asset, envelope: Envelope, form: LotForm | SaleForm) -> None:
    """Before adding a Lot or a Sale of `asset` in `envelope`."""
    entries = _stored_entries(session, asset)
    entries[_NEW] = (envelope.id, _movement_of_form(_NEW, form))
    _refuse_oversold(entries, split_movements(asset), {envelope.id}, changed=_NEW)


def check_edit(
    session: Session, transaction: Transaction, envelope: Envelope, form: LotForm | SaleForm
) -> None:
    """Before `transaction` becomes what the form says, in `envelope` (another one than
    its own when a Lot is moved)."""
    entries = _stored_entries(session, transaction.asset)
    touched = {transaction.envelope_id, envelope.id}
    # Same key, so it keeps its place in the order of entry.
    entries[transaction.id] = (envelope.id, _movement_of_form(transaction.id, form))
    splits = split_movements(transaction.asset)
    _refuse_oversold(entries, splits, touched, changed=transaction.id)


def check_quantity(session: Session, transaction: Transaction, quantity: float) -> None:
    """Before only the quantity of a Lot changes."""
    entries = _stored_entries(session, transaction.asset)
    envelope_id, movement = entries[transaction.id]
    content = replace(movement.content, quantity=quantity)
    entries[transaction.id] = (envelope_id, replace(movement, content=content))
    splits = split_movements(transaction.asset)
    _refuse_oversold(entries, splits, {envelope_id}, changed=transaction.id)


def check_delete(session: Session, transaction: Transaction) -> None:
    """Before deleting a Lot or a Sale."""
    entries = _stored_entries(session, transaction.asset)
    del entries[transaction.id]
    splits = split_movements(transaction.asset)
    _refuse_oversold(entries, splits, {transaction.envelope_id}, changed=transaction.id)


def check_delete_split(session: Session, split: RecordedSplit) -> None:
    """Before deleting a Share split, in every Envelope: a Sale of the new shares may need it."""
    entries = _stored_entries(session, split.asset)
    others = [move for move in split_movements(split.asset) if move.key != _split_key(split)]
    envelope_ids = {envelope_id for envelope_id, _ in entries.values()}
    _refuse_oversold(entries, others, envelope_ids, changed=_split_key(split))


def _stored_entries(session: Session, asset: Asset) -> _Entries:
    rows = session.scalars(
        select(Transaction).where(Transaction.asset_id == asset.id).order_by(Transaction.id)
    )
    entries: _Entries = {row.id: (row.envelope_id, _movement(row)) for row in rows}
    fees = session.scalars(select(UnitFee).where(UnitFee.asset_id == asset.id).order_by(UnitFee.id))
    return entries | {_fee_key(fee): (fee.envelope_id, _fee_movement(fee)) for fee in fees}


def _refuse_oversold(
    entries: _Entries, splits: list[calc.Movement], envelope_ids: set[int], changed: Hashable
) -> None:
    """Replay these Envelopes. `changed`: the key of what the user is changing, whose own
    excess is an error of its quantity field."""
    oversold: list[calc.Movement] = []
    for envelope_id in envelope_ids:
        history = [movement for owner_id, movement in entries.values() if owner_id == envelope_id]
        oversold += calc.allocate(splits + history).oversold
    if not oversold:
        return

    raise oversold_error(oversold, changed)


def oversold_error(oversold: list[calc.Movement], changed: Hashable) -> FormError:
    """What to say of a change, of the movement `changed`, that leaves these Sales or Fees in units
    `oversold`."""
    first = min(oversold, key=lambda movement: movement.trade_date)
    if isinstance(first.content, calc.UnitFee):
        return _fee_error(first, is_new=first.key == changed)
    if first.key == changed:
        return FormError("quantity", t("Quantité supérieure à la position ouverte à cette date"))
    day = format_date(first.trade_date)
    return FormError(
        "form",
        t(
            "Modification refusée : la vente du {date} (quantité {quantity}) "
            "dépasserait la position ouverte à cette date",
            date=day,
            quantity=format_quantity(first.content.quantity),
        ),
        private_message=t(
            "Modification refusée : la vente du {date} dépasserait la position ouverte "
            "à cette date",
            date=day,
        ),
    )


def _fee_error(fee: calc.Movement, is_new: bool) -> FormError:
    if is_new:
        return FormError(
            "quantity",
            t("Les parts prélevées doivent rester inférieures à la position ouverte à cette date"),
        )
    day = format_date(fee.trade_date)
    return FormError(
        "form",
        t(
            "Modification refusée : les frais en parts du {date} (quantité {quantity}) "
            "ne seraient plus inférieurs à la position ouverte à cette date",
            date=day,
            quantity=format_quantity(fee.content.quantity),
        ),
        private_message=t(
            "Modification refusée : les frais en parts du {date} ne seraient plus inférieurs "
            "à la position ouverte à cette date",
            date=day,
        ),
    )


def movements(
    transactions: Iterable[Transaction], fallback_rate: float = 1.0
) -> list[calc.Movement]:
    """The Lots and Sales of one Asset in one Envelope, in order of entry as calc.py expects
    them, with the Fees in units of the Position and the Share splits of the Asset."""
    rows = list(transactions)
    if not rows:
        return []
    asset, envelope_id = rows[0].asset, rows[0].envelope_id
    others = split_movements(asset) + fee_movements(asset, envelope_id)
    return others + trade_movements(rows, fallback_rate)


def trade_movements(
    transactions: Iterable[Transaction], fallback_rate: float = 1.0
) -> list[calc.Movement]:
    """The Lots and Sales alone."""
    in_entry_order = sorted(transactions, key=lambda transaction: transaction.id)
    return [_movement(row, fallback_rate) for row in in_entry_order]


def split_movements(asset: Asset) -> list[calc.Movement]:
    """The recorded Share splits, which every Envelope that holds the Asset follows."""
    return [
        calc.Movement(_split_key(split), split.split_date, calc.Split(split.ratio))
        for split in asset.recorded_splits
    ]


def _split_key(split: RecordedSplit) -> Hashable:
    return "split", split.id  # an id alone is that of a transaction


def fee_movements(asset: Asset, envelope_id: int) -> list[calc.Movement]:
    """The Fees in units of one Position, in order of entry."""
    own = [fee for fee in asset.unit_fees if fee.envelope_id == envelope_id]
    return [_fee_movement(fee) for fee in sorted(own, key=lambda fee: fee.id)]


def _fee_movement(fee: UnitFee) -> calc.Movement:
    return calc.Movement(_fee_key(fee), fee.fee_date, calc.UnitFee(fee.quantity))


def _fee_key(fee: UnitFee) -> Hashable:
    return "fee", fee.id


def split_ratios(asset: Asset) -> calc.Splits:
    """The same splits, to convert a quantity or a price from one day to another."""
    return [(split.split_date, split.ratio) for split in asset.recorded_splits]


def recorded_splits(asset: Asset) -> list[ShareSplit]:
    """The same, to compare them with those of the provider (app/splits.py)."""
    return [ShareSplit(split.split_date, split.ratio) for split in asset.recorded_splits]


def _movement(transaction: Transaction, fallback_rate: float = 1.0) -> calc.Movement:
    is_foreign = transaction.asset.currency != EUR
    fx_rate = (transaction.fx_rate or fallback_rate) if is_foreign else 1.0
    content: calc.Lot | calc.Sale
    if transaction.is_sale:
        content = calc.Sale(
            quantity=transaction.quantity,
            unit_price=transaction.unit_price,
            fees=transaction.fees,
            fx_rate=fx_rate,
        )
    else:
        content = calc.Lot(
            quantity=transaction.quantity,
            unit_price=transaction.unit_price,
            fees=transaction.fees,
            fx_rate_buy=fx_rate,
            market_price=transaction.market_price,
        )
    return calc.Movement(transaction.id, transaction.trade_date, content)


def _movement_of_form(key: int | None, form: LotForm | SaleForm) -> calc.Movement:
    return movement_of_form(key, form, calc.Sale if isinstance(form, SaleForm) else calc.Lot)


def movement_of_form(
    key: Hashable, form: LotForm | SaleForm, kind: type[calc.Lot] | type[calc.Sale]
) -> calc.Movement:
    """What the form would save, as far as the Open quantity goes: rates play no part."""
    return calc.Movement(key, form.trade_date, kind(form.quantity, form.unit_price, form.fees, 1.0))
