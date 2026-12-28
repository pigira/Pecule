"""The Fees in units of the Positions. An import adds them (transaction_import.py), the page of the
Asset deletes them. history.py replays them with the Lots and the Sales."""

from sqlalchemy.orm import Session

from app.models import UnitFee


def delete_fee(session: Session, fee: UnitFee) -> None:
    """The shares it took are held again. Never refused: more shares cannot leave a Sale short."""
    fee.asset.unit_fees.remove(fee)  # deletes it, and the page that follows sees it
    session.commit()
