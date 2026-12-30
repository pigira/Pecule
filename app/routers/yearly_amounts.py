"""The forms of an amount per year: the WOZ values of a Property, and the interest of a Loan that
the lender gives. Both are for the Dutch Tax report; the page itself is "Immobilier"."""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import get_session
from app.formatting import format_input_number
from app.i18n import t
from app.models import Loan, LoanInterest, Property, WozValue
from app.routers.loans import loan_or_404
from app.routers.properties import back_to, errors_of, property_or_404, validation_context
from app.schemas import LoanInterestForm, WozValueForm
from app.services import loans, properties
from app.services.errors import FormError
from app.web import get_settings, int_or_none, page_context, read_form, render

router = APIRouter()


# ---- WOZ values --------------------------------------------------------------


@router.get("/properties/{property_id}/woz-values/new", response_class=HTMLResponse)
def new_woz_page(
    request: Request, property_id: int, year: str = "", session: Session = Depends(get_session)
) -> HTMLResponse:
    """`year`: the one that a Tax report lacks."""
    stored = property_or_404(session, property_id)
    return _render(request, session, stored, {"year": str(int_or_none(year) or "")})


@router.post("/properties/{property_id}/woz-values", response_class=HTMLResponse)
def create_woz(
    request: Request,
    property_id: int,
    data: dict[str, str] = Depends(read_form),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
):
    stored = property_or_404(session, property_id)
    try:
        form = WozValueForm.model_validate(data, context=validation_context(settings))
        created = properties.create_woz_value(session, stored, form)
    except (ValidationError, FormError) as exc:
        return _render(request, session, stored, data, errors=errors_of(exc))
    return back_to(t("Valeur WOZ ajoutée : {year}", year=created.year), _woz_anchor(stored))


@router.get("/woz-values/{row_id}/edit", response_class=HTMLResponse)
def edit_woz_page(
    request: Request, row_id: int, session: Session = Depends(get_session)
) -> HTMLResponse:
    row = _row_or_404(session, WozValue, row_id)
    return _render(request, session, row.property, _values(row), row=row)


@router.post("/woz-values/{row_id}", response_class=HTMLResponse)
def update_woz(
    request: Request,
    row_id: int,
    data: dict[str, str] = Depends(read_form),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
):
    row = _row_or_404(session, WozValue, row_id)
    try:
        form = WozValueForm.model_validate(data, context=validation_context(settings))
        properties.update_woz_value(session, row, form)
    except (ValidationError, FormError) as exc:
        return _render(request, session, row.property, data, errors=errors_of(exc), row=row)
    return back_to(t("Valeur WOZ modifiée : {year}", year=row.year), _woz_anchor(row.property))


@router.post("/woz-values/{row_id}/delete")
def delete_woz(row_id: int, session: Session = Depends(get_session)) -> RedirectResponse:
    row = _row_or_404(session, WozValue, row_id)
    message, anchor = t("Valeur WOZ supprimée : {year}", year=row.year), _woz_anchor(row.property)
    properties.delete_woz_value(session, row)
    return back_to(message, anchor)


# ---- interest of a Loan ------------------------------------------------------


@router.get("/loans/{loan_id}/interests/new", response_class=HTMLResponse)
def new_interest_page(
    request: Request, loan_id: int, session: Session = Depends(get_session)
) -> HTMLResponse:
    loan = loan_or_404(session, loan_id)
    return _render(request, session, loan.property, {}, loan=loan)


@router.post("/loans/{loan_id}/interests", response_class=HTMLResponse)
def create_interest(
    request: Request,
    loan_id: int,
    data: dict[str, str] = Depends(read_form),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
):
    loan = loan_or_404(session, loan_id)
    try:
        form = LoanInterestForm.model_validate(data, context=validation_context(settings))
        created = loans.create_interest(session, loan, form)
    except (ValidationError, FormError) as exc:
        return _render(request, session, loan.property, data, errors=errors_of(exc), loan=loan)
    message = t("Intérêts ajoutés : {name}, {year}", name=loan.name, year=created.year)
    return back_to(message, f"loan-{loan.id}")


@router.get("/loan-interests/{row_id}/edit", response_class=HTMLResponse)
def edit_interest_page(
    request: Request, row_id: int, session: Session = Depends(get_session)
) -> HTMLResponse:
    row = _row_or_404(session, LoanInterest, row_id)
    return _render(request, session, row.loan.property, _values(row), loan=row.loan, row=row)


@router.post("/loan-interests/{row_id}", response_class=HTMLResponse)
def update_interest(
    request: Request,
    row_id: int,
    data: dict[str, str] = Depends(read_form),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
):
    row = _row_or_404(session, LoanInterest, row_id)
    loan = row.loan
    try:
        form = LoanInterestForm.model_validate(data, context=validation_context(settings))
        loans.update_interest(session, row, form)
    except (ValidationError, FormError) as exc:
        errors = errors_of(exc)
        return _render(request, session, loan.property, data, errors=errors, loan=loan, row=row)
    message = t("Intérêts modifiés : {name}, {year}", name=loan.name, year=row.year)
    return back_to(message, f"loan-{loan.id}")


@router.post("/loan-interests/{row_id}/delete")
def delete_interest(row_id: int, session: Session = Depends(get_session)) -> RedirectResponse:
    row = _row_or_404(session, LoanInterest, row_id)
    message = t("Intérêts supprimés : {name}, {year}", name=row.loan.name, year=row.year)
    anchor = f"loan-{row.loan_id}"
    loans.delete_interest(session, row)
    return back_to(message, anchor)


# ---- helpers -----------------------------------------------------------------


def _woz_anchor(stored: Property) -> str:
    return f"woz-{stored.id}"


def _values(row: WozValue | LoanInterest) -> dict[str, str]:
    return {"year": str(row.year), "amount_eur": format_input_number(row.amount_eur)}


def _row_or_404(session: Session, model: type[WozValue] | type[LoanInterest], row_id: int):
    row = session.get(model, row_id)
    if row is None:
        raise HTTPException(status_code=404, detail=t("Ligne introuvable"))
    return row


def _render(
    request: Request,
    session: Session,
    stored: Property,
    values: dict[str, str],
    *,
    errors: dict[str, str] | None = None,
    loan: Loan | None = None,
    row: WozValue | LoanInterest | None = None,
) -> HTMLResponse:
    """`loan`: the interest of that Loan; without it, a WOZ value."""
    context = page_context(
        request,
        session,
        "properties",
        values=values,
        errors=errors or {},
        property=stored,
        loan=loan,
        row=row,
    )
    return render(request, "yearly_amount_form.html", context, status_code=422 if errors else 200)
