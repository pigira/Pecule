"""The "Immobilier" page, and the forms of a Property, of its Acquisition costs and of its
Works."""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.config import Settings
from app.countries import country_choices
from app.db import get_session
from app.formatting import format_date, format_input_number
from app.i18n import N_, t
from app.models import ACQUISITION, COST_CATEGORIES, WORKS, Property, PropertyCost
from app.schemas import PropertyCostForm, PropertyForm, form_errors
from app.services import properties
from app.services.errors import FormError
from app.timeutil import local_today
from app.web import confirm, get_settings, page_context, read_form, render

router = APIRouter()

COST_ADDED = {
    ACQUISITION: N_("Frais d'achat ajoutés : {category}, {date}"),
    WORKS: N_("Travaux ajoutés : {category}, {date}"),
}
COST_EDITED = {
    ACQUISITION: N_("Frais d'achat modifiés : {category}, {date}"),
    WORKS: N_("Travaux modifiés : {category}, {date}"),
}
COST_DELETED = {
    ACQUISITION: N_("Frais d'achat supprimés : {category}, {date}"),
    WORKS: N_("Travaux supprimés : {category}, {date}"),
}


@router.get("/immobilier", response_class=HTMLResponse)
def properties_page(
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    views = properties.all_properties(session, local_today(settings.display_timezone))
    context = page_context(request, session, "properties", views=views)
    return render(request, "properties.html", context)


# ---- a Property --------------------------------------------------------------


@router.get("/properties/new", response_class=HTMLResponse)
def new_property_page(
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    return _render_property(request, session, settings, {"share_pct": "100"})


@router.post("/properties", response_class=HTMLResponse)
def create_property(
    request: Request,
    data: dict[str, str] = Depends(read_form),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
):
    try:
        form = PropertyForm.model_validate(data, context=validation_context(settings))
        created = properties.create_property(session, form)
    except (ValidationError, FormError) as exc:
        return _render_property(request, session, settings, data, errors=errors_of(exc))
    return back_to(t("Bien ajouté : {name}", name=created.name), f"property-{created.id}")


@router.get("/properties/{property_id}/edit", response_class=HTMLResponse)
def edit_property_page(
    request: Request,
    property_id: int,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    stored = property_or_404(session, property_id)
    values = {
        "name": stored.name,
        "country": stored.country,
        "use": stored.use,
        "purchase_date": format_date(stored.purchase_date),
        "price_eur": format_input_number(stored.price_eur),
        "share_pct": format_input_number(stored.share_pct),
        "address": stored.address or "",
        "main_home_since": format_date(stored.main_home_since) if stored.main_home_since else "",
    }
    return _render_property(request, session, settings, values, stored=stored)


@router.post("/properties/{property_id}", response_class=HTMLResponse)
def update_property(
    request: Request,
    property_id: int,
    data: dict[str, str] = Depends(read_form),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
):
    stored = property_or_404(session, property_id)
    try:
        form = PropertyForm.model_validate(data, context=validation_context(settings))
        properties.update_property(session, stored, form)
    except (ValidationError, FormError) as exc:
        return _render_property(
            request, session, settings, data, errors=errors_of(exc), stored=stored
        )
    return back_to(t("Bien modifié : {name}", name=stored.name), f"property-{stored.id}")


@router.post("/properties/{property_id}/delete")
def delete_property(property_id: int, session: Session = Depends(get_session)) -> RedirectResponse:
    """The page has asked for a confirmation, which names what goes with it."""
    stored = property_or_404(session, property_id)
    message = t("Bien supprimé : {name}", name=stored.name)
    properties.delete_property(session, stored)
    return back_to(message)


# ---- its Acquisition costs and its Works -------------------------------------


@router.get("/properties/{property_id}/costs/new", response_class=HTMLResponse)
def new_cost_page(
    request: Request,
    property_id: int,
    kind: str = "",
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    stored = property_or_404(session, property_id)
    return _render_cost(request, session, settings, stored, _known_kind(kind), {})


@router.post("/properties/{property_id}/costs", response_class=HTMLResponse)
def create_cost(
    request: Request,
    property_id: int,
    kind: str = "",
    data: dict[str, str] = Depends(read_form),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
):
    stored = property_or_404(session, property_id)
    values = {**data, "kind": _known_kind(kind)}
    try:
        form = PropertyCostForm.model_validate(values, context=validation_context(settings))
    except ValidationError as exc:
        return _render_cost(request, session, settings, stored, kind, data, errors=errors_of(exc))
    created = properties.create_cost(session, stored, form)
    return back_to(_cost_message(COST_ADDED, created), _list_of(created))


@router.get("/property-costs/{cost_id}/edit", response_class=HTMLResponse)
def edit_cost_page(
    request: Request,
    cost_id: int,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    cost = _cost_or_404(session, cost_id)
    values = {
        "category": cost.category,
        "cost_date": format_date(cost.cost_date),
        "amount_eur": format_input_number(cost.amount_eur),
        "note": cost.note or "",
    }
    return _render_cost(request, session, settings, cost.property, cost.kind, values, cost=cost)


@router.post("/property-costs/{cost_id}", response_class=HTMLResponse)
def update_cost(
    request: Request,
    cost_id: int,
    data: dict[str, str] = Depends(read_form),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
):
    cost = _cost_or_404(session, cost_id)
    try:
        values = {**data, "kind": cost.kind}
        form = PropertyCostForm.model_validate(values, context=validation_context(settings))
    except ValidationError as exc:
        return _render_cost(
            request,
            session,
            settings,
            cost.property,
            cost.kind,
            data,
            errors=errors_of(exc),
            cost=cost,
        )
    properties.update_cost(session, cost, form)
    return back_to(_cost_message(COST_EDITED, cost), _list_of(cost))


@router.post("/property-costs/{cost_id}/delete")
def delete_cost(cost_id: int, session: Session = Depends(get_session)) -> RedirectResponse:
    cost = _cost_or_404(session, cost_id)
    message, anchor = _cost_message(COST_DELETED, cost), _list_of(cost)
    properties.delete_cost(session, cost)
    return back_to(message, anchor)


# ---- helpers -----------------------------------------------------------------


def validation_context(settings: Settings) -> dict[str, object]:
    """The validation context: "today" is taken in the display time zone."""
    return {"today": local_today(settings.display_timezone)}


def errors_of(error: ValidationError | FormError) -> dict[str, str]:
    if isinstance(error, FormError):
        return {error.field: error.message}
    return form_errors(error)


def back_to(message: str, anchor: str = "") -> RedirectResponse:
    """To the page, where `anchor` was, after a change that `message` confirms. app.js unfolds
    the list that an anchor names."""
    address = f"/immobilier#{anchor}" if anchor else "/immobilier"
    return confirm(RedirectResponse(address, status_code=303), message)


def _list_of(cost: PropertyCost) -> str:
    return f"{cost.kind}-{cost.property_id}"


def _cost_message(texts: dict[str, str], cost: PropertyCost) -> str:
    category = t(properties.CATEGORY_LABELS[cost.kind][cost.category])
    return t(texts[cost.kind], category=category, date=format_date(cost.cost_date))


def _known_kind(kind: str) -> str:
    if kind not in COST_CATEGORIES:
        raise HTTPException(status_code=404, detail=t("Page introuvable"))
    return kind


def property_or_404(session: Session, property_id: int) -> Property:
    stored = session.get(Property, property_id)
    if stored is None:
        raise HTTPException(status_code=404, detail=t("Bien introuvable"))
    return stored


def _cost_or_404(session: Session, cost_id: int) -> PropertyCost:
    cost = session.get(PropertyCost, cost_id)
    if cost is None:
        raise HTTPException(status_code=404, detail=t("Ligne introuvable"))
    return cost


def _render_property(
    request: Request,
    session: Session,
    settings: Settings,
    values: dict[str, str],
    *,
    errors: dict[str, str] | None = None,
    stored: Property | None = None,
) -> HTMLResponse:
    context = page_context(
        request,
        session,
        "properties",
        values=values,
        errors=errors or {},
        property=stored,
        countries=country_choices(),
        today_iso=local_today(settings.display_timezone).isoformat(),
    )
    return render(request, "property_form.html", context, status_code=422 if errors else 200)


def _render_cost(
    request: Request,
    session: Session,
    settings: Settings,
    stored: Property,
    kind: str,
    values: dict[str, str],
    *,
    errors: dict[str, str] | None = None,
    cost: PropertyCost | None = None,
) -> HTMLResponse:
    context = page_context(
        request,
        session,
        "properties",
        values=values,
        errors=errors or {},
        property=stored,
        kind=kind,
        cost=cost,
        today_iso=local_today(settings.display_timezone).isoformat(),
    )
    return render(request, "property_cost_form.html", context, status_code=422 if errors else 200)
