"""Deleting a recorded Share split, from the page of its Asset. Only an import adds one."""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.orm import Session

from app.db import get_session
from app.formatting import format_date
from app.i18n import t
from app.models import RecordedSplit
from app.services import recorded_splits
from app.services.errors import FormError
from app.web import confirm, is_private, render_current_content

router = APIRouter()


@router.delete("/splits/{split_id}", response_class=HTMLResponse)
def delete_split(
    request: Request, split_id: int, session: Session = Depends(get_session)
) -> Response:
    """HTMX: delete the split and answer with the page it was asked from."""
    split = session.get(RecordedSplit, split_id)
    if split is None:
        raise HTTPException(status_code=404, detail=t("Division introuvable"))
    message = t(
        "Division supprimée : {name}, {date}",
        name=split.asset.name,
        date=format_date(split.split_date),
    )
    try:
        recorded_splits.delete_split(session, split)
    except FormError as exc:
        refusal = exc.private_message if is_private(request) else exc.message
        return render_current_content(request, session, refusal)
    return confirm(render_current_content(request, session), message)
