"""Deleting a Fee in units, from the page of its Asset. Only an import adds one."""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.orm import Session

from app.db import get_session
from app.formatting import format_date
from app.i18n import t
from app.models import UnitFee
from app.services import unit_fees
from app.web import confirm, render_current_content

router = APIRouter()


@router.delete("/unit-fees/{fee_id}", response_class=HTMLResponse)
def delete_fee(request: Request, fee_id: int, session: Session = Depends(get_session)) -> Response:
    """HTMX: delete the fee and answer with the page it was asked from."""
    fee = session.get(UnitFee, fee_id)
    if fee is None:
        raise HTTPException(status_code=404, detail=t("Frais en parts introuvables"))
    message = t(
        "Frais en parts supprimés : {name}, {date}",
        name=fee.asset.name,
        date=format_date(fee.fee_date),
    )
    unit_fees.delete_fee(session, fee)
    return confirm(render_current_content(request, session), message)
