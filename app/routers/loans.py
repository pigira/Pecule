"""The forms of the Loans of a Property, of their changes of rate and of their early repayments.
The page itself is "Immobilier" (properties.py)."""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import get_session
from app.formatting import format_date, format_input_number
from app.i18n import N_, t
from app.loans import CONSTANT_INSTALMENT, LOWER_INSTALMENT, schedule
from app.models import EARLY_REPAYMENT, LOAN_CHANGE_KINDS, RATE_CHANGE, Loan, LoanChange, Property
from app.routers.properties import back_to, errors_of, property_or_404, validation_context
from app.schemas import LoanChangeForm, LoanForm
from app.services import loans
from app.services.errors import FormError
from app.timeutil import local_today
from app.web import get_settings, page_context, read_form, render

router = APIRouter()

CHANGE_ADDED = {
    RATE_CHANGE: N_("Changement de taux ajouté : {name}, {date}"),
    EARLY_REPAYMENT: N_("Remboursement anticipé ajouté : {name}, {date}"),
}
CHANGE_EDITED = {
    RATE_CHANGE: N_("Changement de taux modifié : {name}, {date}"),
    EARLY_REPAYMENT: N_("Remboursement anticipé modifié : {name}, {date}"),
}
CHANGE_DELETED = {
    RATE_CHANGE: N_("Changement de taux supprimé : {name}, {date}"),
    EARLY_REPAYMENT: N_("Remboursement anticipé supprimé : {name}, {date}"),
}


# ---- a Loan ------------------------------------------------------------------


@router.get("/properties/{property_id}/loans/new", response_class=HTMLResponse)
def new_loan_page(
    request: Request,
    property_id: int,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    stored = property_or_404(session, property_id)
    values = {"repayment_type": CONSTANT_INSTALMENT}
    return _render_loan(request, session, settings, stored, values)


@router.post("/properties/{property_id}/loans", response_class=HTMLResponse)
def create_loan(
    request: Request,
    property_id: int,
    data: dict[str, str] = Depends(read_form),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
):
    stored = property_or_404(session, property_id)
    try:
        form = LoanForm.model_validate(data, context=validation_context(settings))
        created = loans.create_loan(session, stored, form)
    except (ValidationError, FormError) as exc:
        return _render_loan(request, session, settings, stored, data, errors=errors_of(exc))
    return back_to(t("Prêt ajouté : {name}", name=created.name), _anchor(created))


@router.get("/loans/{loan_id}/edit", response_class=HTMLResponse)
def edit_loan_page(
    request: Request,
    loan_id: int,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    loan = loan_or_404(session, loan_id)
    values = {
        "name": loan.name,
        "amount_eur": format_input_number(loan.amount_eur),
        "start_date": format_date(loan.start_date),
        "months": str(loan.months),
        "rate_pct": format_input_number(loan.rate_pct),
        "repayment_type": loan.repayment_type,
        "interest_deductible": {None: "", True: "yes", False: "no"}[loan.interest_deductible],
    }
    return _render_loan(request, session, settings, loan.property, values, loan=loan)


@router.post("/loans/{loan_id}", response_class=HTMLResponse)
def update_loan(
    request: Request,
    loan_id: int,
    data: dict[str, str] = Depends(read_form),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
):
    loan = loan_or_404(session, loan_id)
    try:
        form = LoanForm.model_validate(data, context=validation_context(settings))
        loans.update_loan(session, loan, form)
    except (ValidationError, FormError) as exc:
        errors = errors_of(exc)
        return _render_loan(
            request, session, settings, loan.property, data, errors=errors, loan=loan
        )
    return back_to(t("Prêt modifié : {name}", name=loan.name), _anchor(loan))


@router.post("/loans/{loan_id}/delete")
def delete_loan(loan_id: int, session: Session = Depends(get_session)) -> RedirectResponse:
    """The page has asked for a confirmation."""
    loan = loan_or_404(session, loan_id)
    message, anchor = t("Prêt supprimé : {name}", name=loan.name), f"loans-{loan.property_id}"
    loans.delete_loan(session, loan)
    return back_to(message, anchor)


# ---- its changes of rate and its early repayments ----------------------------


@router.get("/loans/{loan_id}/changes/new", response_class=HTMLResponse)
def new_change_page(
    request: Request, loan_id: int, kind: str = "", session: Session = Depends(get_session)
) -> HTMLResponse:
    loan = loan_or_404(session, loan_id)
    values = {"effect": LOWER_INSTALMENT}
    return _render_change(request, session, loan, _known_kind(kind), values)


@router.post("/loans/{loan_id}/changes", response_class=HTMLResponse)
def create_change(
    request: Request,
    loan_id: int,
    kind: str = "",
    data: dict[str, str] = Depends(read_form),
    session: Session = Depends(get_session),
):
    loan = loan_or_404(session, loan_id)
    values = {**data, "kind": _known_kind(kind)}
    try:
        created = loans.create_change(session, loan, LoanChangeForm.model_validate(values))
    except (ValidationError, FormError) as exc:
        return _render_change(request, session, loan, kind, data, errors=errors_of(exc))
    return back_to(_change_message(CHANGE_ADDED, created), _anchor(loan))


@router.get("/loan-changes/{change_id}/edit", response_class=HTMLResponse)
def edit_change_page(
    request: Request, change_id: int, session: Session = Depends(get_session)
) -> HTMLResponse:
    change = _change_or_404(session, change_id)
    values = {
        "change_date": format_date(change.change_date),
        "rate_pct": format_input_number(change.rate_pct),
        "amount_eur": format_input_number(change.amount_eur),
        "effect": change.effect or "",
    }
    return _render_change(request, session, change.loan, change.kind, values, change=change)


@router.post("/loan-changes/{change_id}", response_class=HTMLResponse)
def update_change(
    request: Request,
    change_id: int,
    data: dict[str, str] = Depends(read_form),
    session: Session = Depends(get_session),
):
    change = _change_or_404(session, change_id)
    try:
        form = LoanChangeForm.model_validate({**data, "kind": change.kind})
        loans.update_change(session, change, form)
    except (ValidationError, FormError) as exc:
        errors = errors_of(exc)
        return _render_change(
            request, session, change.loan, change.kind, data, errors=errors, change=change
        )
    return back_to(_change_message(CHANGE_EDITED, change), _anchor(change.loan))


@router.post("/loan-changes/{change_id}/delete")
def delete_change(change_id: int, session: Session = Depends(get_session)) -> RedirectResponse:
    change = _change_or_404(session, change_id)
    message, anchor = _change_message(CHANGE_DELETED, change), _anchor(change.loan)
    try:
        loans.delete_change(session, change)
    except FormError as exc:
        message = t("Rien n'a été supprimé. {reason}.", reason=exc.message)
    return back_to(message, anchor)


# ---- helpers -----------------------------------------------------------------


def _anchor(loan: Loan) -> str:
    return f"loan-{loan.id}"


def _change_message(texts: dict[str, str], change: LoanChange) -> str:
    date_text = format_date(change.change_date)
    return t(texts[change.kind], name=change.loan.name, date=date_text)


def _known_kind(kind: str) -> str:
    if kind not in LOAN_CHANGE_KINDS:
        raise HTTPException(status_code=404, detail=t("Page introuvable"))
    return kind


def loan_or_404(session: Session, loan_id: int) -> Loan:
    loan = session.get(Loan, loan_id)
    if loan is None:
        raise HTTPException(status_code=404, detail=t("Prêt introuvable"))
    return loan


def _change_or_404(session: Session, change_id: int) -> LoanChange:
    change = session.get(LoanChange, change_id)
    if change is None:
        raise HTTPException(status_code=404, detail=t("Ligne introuvable"))
    return change


def _render_loan(
    request: Request,
    session: Session,
    settings: Settings,
    stored: Property,
    values: dict[str, str],
    *,
    errors: dict[str, str] | None = None,
    loan: Loan | None = None,
) -> HTMLResponse:
    context = page_context(
        request,
        session,
        "properties",
        values=values,
        errors=errors or {},
        property=stored,
        loan=loan,
        today_iso=local_today(settings.display_timezone).isoformat(),
    )
    return render(request, "loan_form.html", context, status_code=422 if errors else 200)


def _render_change(
    request: Request,
    session: Session,
    loan: Loan,
    kind: str,
    values: dict[str, str],
    *,
    errors: dict[str, str] | None = None,
    change: LoanChange | None = None,
) -> HTMLResponse:
    context = page_context(
        request,
        session,
        "properties",
        values=values,
        errors=errors or {},
        loan=loan,
        kind=kind,
        change=change,
        # The calendar goes on to the end of the Loan: a change may be planned.
        last_iso=schedule(loans.terms_of(loan, []))[-1].day.isoformat(),
    )
    return render(request, "loan_change_form.html", context, status_code=422 if errors else 200)
