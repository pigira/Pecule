"""The Share splits recorded by the owner. An import adds them (transaction_import.py), the page of
the Asset deletes them. history.py replays them with the Lots and the Sales."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import RecordedSplit, Transaction
from app.services import history


def delete_split(session: Session, split: RecordedSplit) -> None:
    """The quantities go back to what was typed, in every Envelope. FormError if a Sale would then
    exceed the Open quantity."""
    history.check_delete_split(session, split)
    split.asset.recorded_splits.remove(split)  # deletes it, and the page that follows sees it
    session.commit()


def forget_without(session: Session, transaction: Transaction) -> None:
    """Before `transaction` is deleted: the splits go with the last one of the Asset. Its page goes
    too, so that nobody could see them any more, but a later purchase would follow them. The caller
    commits."""
    # Asked to the database: loading asset.transactions here would leave the one deleted in it.
    others = select(Transaction.id).where(
        Transaction.asset_id == transaction.asset_id, Transaction.id != transaction.id
    )
    if session.scalar(others.limit(1)) is None:
        transaction.asset.recorded_splits.clear()
