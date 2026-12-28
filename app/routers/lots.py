"""Purchase form: add, edit and delete a lot."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.calc import EUR
from app.config import Settings
from app.db import get_session
from app.formatting import format_date, format_input_number
from app.i18n import N_, t
from app.models import Asset, Envelope, Transaction
from app.providers.base import (
    FxProvider,
    PriceProvider,
    quoted_currency_code,
)
from app.schemas import LotForm, check_positive, form_errors, parse_decimal
from app.services import envelopes, lots, pricing
from app.services.errors import FormError
from app.timeutil import local_today
from app.web import (
    confirm,
    fee_schedule,
    from_asset,
    fx_field_context,
    get_fx_provider,
    get_price_provider,
    get_settings,
    is_private,
    page_context,
    read_form,
    redirect_after_save,
    render,
    render_current_content,
    trade_form_state,
    trade_values,
)

router = APIRouter()

# The fields that the line of a known asset stands for.
ASSET_FIELDS = {
    "isin", "name", "asset_type", "currency", "ticker", "exchange", "ongoing_charges_pct",
    "manual_price",
}  # fmt: skip


# ---- pages -------------------------------------------------------------------


@router.get("/lots/new", response_class=HTMLResponse)
def new_lot_page(
    request: Request,
    asset_id: int | None = None,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    """Starts with the choice of a known asset, already made with ?asset_id=..."""
    values = {"trade_date": format_date(local_today(settings.display_timezone)), "currency": EUR}
    asset = session.get(Asset, asset_id) if asset_id is not None else None
    if asset is not None:
        values.update(_asset_values(asset), asset_known="1")
        envelope = envelopes.suggested_envelope(session, asset)
    else:
        envelope = envelopes.last_used_envelope(session)
    values["envelope_id"] = _id_text(envelope)
    return _render_form(request, session, values=values, is_blank=True)


@router.get("/lots/{lot_id}/edit", response_class=HTMLResponse)
def edit_lot_page(
    request: Request, lot_id: int, session: Session = Depends(get_session)
) -> HTMLResponse:
    lot = _get_lot_or_404(session, lot_id)
    if lot.income is not None:
        return _render_split_form(request, session, lot, format_input_number(lot.quantity))
    return _render_form(request, session, values=_lot_values(lot), lot=lot)


# ---- actions -----------------------------------------------------------------


@router.post("/lots", response_class=HTMLResponse)
def create_lot(
    request: Request,
    data: dict[str, str] = Depends(read_form),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    price_provider: PriceProvider = Depends(get_price_provider),
    fx_provider: FxProvider = Depends(get_fx_provider),
):
    try:
        lot = lots.create_lot(session, _validate(data, settings), settings)
    except ValidationError as exc:
        return _render_form(request, session, values=data, errors=form_errors(exc))
    except FormError as exc:
        session.rollback()
        return _render_form(request, session, values=data, errors={exc.field: exc.message})

    # Fetch the price (and FX rate) of a newly added asset right away. Assets
    # refreshed recently are skipped, and a provider failure is not an error here.
    pricing.refresh_all(session, price_provider, fx_provider, settings)
    message = _done(N_("Achat enregistré : {name}, {date}"), lot)
    return confirm(redirect_after_save(request, lot.asset), message)


@router.post("/lots/{lot_id}", response_class=HTMLResponse)
def update_lot(
    request: Request,
    lot_id: int,
    data: dict[str, str] = Depends(read_form),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    price_provider: PriceProvider = Depends(get_price_provider),
    fx_provider: FxProvider = Depends(get_fx_provider),
):
    lot = _get_lot_or_404(session, lot_id)
    if lot.income is not None:
        return _correct_split(request, session, lot, data.get("quantity", ""))
    # The identity of the asset is not editable: ignore whatever the form sent for it.
    data = {**data, **_identity_values(lot.asset)}
    try:
        lots.update_lot(session, lot, _validate(data, settings), settings)
    except ValidationError as exc:
        return _render_form(request, session, values=data, errors=form_errors(exc), lot=lot)
    except FormError as exc:
        session.rollback()
        return _render_form(request, session, values=data, errors={exc.field: exc.message}, lot=lot)

    pricing.refresh_all(session, price_provider, fx_provider, settings)
    return _confirm_edit(request, lot)


@router.delete("/lots/{lot_id}", response_class=HTMLResponse)
def delete_lot(
    request: Request,
    lot_id: int,
    session: Session = Depends(get_session),
) -> Response:
    """HTMX: delete the lot and answer with the page it was asked from."""
    lot = _get_lot_or_404(session, lot_id)
    message = _done(N_("Achat supprimé : {name}, {date}"), lot)
    try:
        lots.delete_lot(session, lot)
    except FormError as exc:
        refusal = exc.private_message if is_private(request) else exc.message
        return render_current_content(request, session, refusal)
    return confirm(render_current_content(request, session), message)


# ---- helpers -----------------------------------------------------------------


def _validate(data: dict[str, str], settings: Settings) -> LotForm:
    """Validate the posted form; "today" is taken in the display time zone."""
    today = local_today(settings.display_timezone)
    return LotForm.model_validate(data, context={"today": today})


def _done(text: str, lot: Transaction) -> str:
    return t(text, name=lot.asset.name, date=format_date(lot.trade_date))


def _confirm_edit(request: Request, lot: Transaction) -> Response:
    message = _done(N_("Achat modifié : {name}, {date}"), lot)
    return confirm(redirect_after_save(request, lot.asset), message)


def _get_lot_or_404(session: Session, lot_id: int) -> Transaction:
    lot = session.get(Transaction, lot_id)
    if lot is None or not lot.is_lot:
        raise HTTPException(status_code=404, detail=t("Achat introuvable"))
    return lot


def _correct_split(request: Request, session: Session, lot: Transaction, typed: str):
    """What the form of a linked Lot posts: a quantity, and nothing else."""
    try:
        quantity = parse_decimal(typed)
        if quantity is None:
            raise ValueError(t("Quantité requise"))
        lots.correct_split(session, lot, check_positive(quantity))
    except ValueError as exc:
        return _render_split_form(request, session, lot, typed, {"quantity": str(exc)})
    except FormError as exc:
        return _render_split_form(request, session, lot, typed, {exc.field: exc.message})
    return _confirm_edit(request, lot)


def _render_split_form(
    request: Request,
    session: Session,
    lot: Transaction,
    typed: str,
    errors: dict[str, str] | None = None,
) -> HTMLResponse:
    context = page_context(
        request,
        session,
        "portfolio",
        lot=lot,
        errors=errors or {},
        from_asset=from_asset(request),
        form_state={"quantity": typed, "cost": lot.quantity * lot.unit_price},
    )
    return render(request, "lot_split_form.html", context, status_code=422 if errors else 200)


def _identity_values(asset: Asset) -> dict[str, str]:
    return {
        "isin": asset.isin,
        "exchange": asset.exchange,
        "currency": quoted_currency_code(asset.currency, asset.price_scale),
    }


def _asset_values(asset: Asset) -> dict[str, str]:
    """Form values describing an existing asset."""
    values = {
        **_identity_values(asset),
        "name": asset.name,
        "asset_type": asset.asset_type,
        "ticker": asset.ticker or "",
        "ongoing_charges_pct": format_input_number(asset.ongoing_charges_pct),
        "espp_discount_pct": format_input_number(asset.espp_discount_pct),
    }
    if asset.manual_price:
        values["manual_price"] = "on"
    return values


def _id_text(envelope: Envelope | None) -> str:
    return str(envelope.id) if envelope else ""


def _lot_values(lot: Transaction) -> dict[str, str]:
    """Form values of an existing lot (edit mode)."""
    return {
        **_asset_values(lot.asset),
        **trade_values(lot),
        "origin": lot.origin,
        "market_price": format_input_number(lot.market_price),
        "envelope_id": str(lot.envelope_id),
    }


def _render_form(
    request: Request,
    session: Session,
    *,
    values: dict[str, str],
    errors: dict[str, str] | None = None,
    lot: Transaction | None = None,
    is_blank: bool = False,
) -> HTMLResponse:
    """`is_blank`: a new form, in which nothing was typed yet."""
    known_assets = [
        {
            **_asset_values(asset),
            "is_held": is_held,
            "envelope_id": _id_text(envelopes.suggested_envelope(session, asset)),
        }
        for asset, is_held in lots.assets_held_first(session)
    ]
    # Three steps: the choice of an asset, the line of a known one, the fields of a new one.
    is_known = lot is not None or values.get("asset_known") == "1"
    is_searching = is_blank and not is_known and bool(known_assets)
    opens_fields = not ASSET_FIELDS.isdisjoint(errors or {})
    focus = ""
    if is_searching:
        focus = "asset-query"
    elif is_blank and is_known:
        focus = "quantity"
    envelope_list = envelopes.all_envelopes(session)
    # Initial state of the Alpine component that drives the form (see app.js).
    form_state: dict[str, Any] = {
        **trade_form_state(values, is_new=lot is None),
        "isin": values.get("isin", ""),
        "name": values.get("name", ""),
        "assetType": values.get("asset_type", "etf"),
        "ticker": values.get("ticker", ""),
        "exchange": values.get("exchange", ""),
        "currency": values.get("currency", EUR),
        "manualPrice": values.get("manual_price") == "on",
        "ongoingCharges": values.get("ongoing_charges_pct", ""),
        "origin": values.get("origin", "standard"),
        "marketPrice": values.get("market_price", ""),
        "esppDiscount": values.get("espp_discount_pct", ""),
        # Unlike the fees, an existing lot without one can get a suggestion, and a new one
        # left empty gets it again: an ESPP lot cannot do without.
        "marketPriceTyped": values.get("market_price", "") != ""
        and values.get("market_price_suggested") != "1",
        "knownAssets": known_assets,
        "isKnown": is_known,
        "isSearching": is_searching,
        "opensFields": opens_fields,
        "focus": focus,
        # Suggested with the asset, until one is chosen by hand. After an error the form says so
        # itself (hidden field envelope_typed), like the fees.
        "envelopeTyped": lot is not None or values.get("envelope_typed") == "1",
        "lastEnvelopeId": _id_text(envelopes.last_used_envelope(session)),
        "envelopeId": values.get("envelope_id", ""),
        "envelopeFees": {str(envelope.id): fee_schedule(envelope) for envelope in envelope_list},
    }
    context = page_context(
        request,
        session,
        "portfolio" if lot else "add",  # which sidebar entry is highlighted
        values=values,
        errors=errors or {},
        from_asset=from_asset(request),
        lot=lot,
        known_assets=known_assets,
        envelopes=envelope_list,
        form_state=form_state,
        is_known=is_known,
        is_searching=is_searching,
        shows_fields=not is_searching and (not is_known or opens_fields),
        loads_fx_rate=is_blank and is_known,
        today_iso=local_today(request.app.state.settings.display_timezone).isoformat(),
        **fx_field_context(values),
    )
    return render(request, "lot_form.html", context, status_code=422 if errors else 200)
