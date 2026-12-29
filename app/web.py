"""Shared web plumbing: templates, Jinja filters and FastAPI dependencies."""

from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import SplitResult, parse_qsl, quote, urlencode, urlsplit

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from markupsafe import Markup
from sqlalchemy.orm import Session
from starlette.datastructures import Headers, UploadFile
from starlette.requests import cookie_parser
from starlette.types import ASGIApp, Receive, Scope, Send

from app import APP_NAME, formatting, i18n
from app.calc import EUR
from app.config import Settings
from app.countries import country_name
from app.formatting import format_date, format_input_number
from app.models import Asset, Envelope, Transaction
from app.providers.base import (
    FxProvider,
    PriceProvider,
    is_iso_currency,
    parse_currency_input,
)
from app.services import dividends_page, sales_page
from app.services.csv_file import MAX_FILE_BYTES, decode
from app.services.curves import GAIN_LABELS
from app.services.envelopes import ENVELOPE_TYPE_LABELS
from app.services.errors import FormError
from app.services.income import TYPE_LABELS as INCOME_TYPE_LABELS
from app.services.loans import DUTCH_NAMES, EFFECT_LABELS, REPAYMENT_LABELS, REPAYMENT_NOTES
from app.services.portfolio import (
    ORIGIN_LABELS,
    PortfolioView,
    Selection,
    build_asset_page,
    build_portfolio,
    last_refresh_at,
)
from app.services.properties import CATEGORY_LABELS, USE_LABELS, out_of_pocket
from app.timeutil import utc_now

APP_DIR = Path(__file__).parent
TEMPLATES_DIR = APP_DIR / "templates"
STATIC_DIR = APP_DIR / "static"

# Private mode: chosen in the browser (app.js), read here so that no amount is even sent as text.
PRIVATE_COOKIE = "pecule_private"
# The Interface language, kept like the Private mode. Absent or unknown: French.
LANGUAGE_COOKIE = "pecule_language"
# Sent by app.js with each HTMX request: a fragment is in the language of its page, even if
# the cookie changed in another tab.
LANGUAGE_HEADER = "Pecule-Language"
# Hidden field of the forms: what was typed is read in the language they were shown in.
LANGUAGE_FIELD = "language"
COOKIE_SECONDS = 365 * 24 * 3600
# What was just done, for the page that comes next: see `confirm`.
DONE_COOKIE = "pecule_done"
DONE_SECONDS = 60  # a page never opened must not be confirmed much later
# Set by `render`: a filter does not know the request when used in an imported macro.
_private: ContextVar[bool] = ContextVar("private", default=False)


class LanguageMiddleware:
    """Speaks the language of the request while it is answered: every text, format and typed
    number follows it."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        cookies = cookie_parser(headers.get("cookie", ""))
        chosen = headers.get(LANGUAGE_HEADER) or cookies.get(LANGUAGE_COOKIE, "")
        with i18n.speaking(chosen):
            await self.app(scope, receive, send)


def _template_text(text: str, /, **values: object) -> Markup:
    """`t` in a template. The texts are ours and may hold entities or tags; the values are
    escaped, whatever they are."""
    found = Markup(i18n.translation(text))
    return found.format(**values) if values else found


def _template_plural(
    count: float, one: str, many: str, /, zero: str | None = None, **values: object
) -> Markup:
    return _template_text(i18n.plural_of(count, one, many, zero), count=count, **values)


def _script_texts() -> dict[str, str]:
    """What app.js needs to translate its own texts."""
    return i18n.ENGLISH if i18n.is_english() else {}


def build_templates(settings: Settings) -> Jinja2Templates:
    """Create the Jinja environment and register the formatting filters."""
    templates = Jinja2Templates(directory=TEMPLATES_DIR)
    tz_name = settings.display_timezone

    templates.env.filters.update(
        money=_money,
        price=formatting.format_money,  # of one share: says nothing of how many are held
        pct=formatting.format_percent,
        qty=_quantity,
        rate=formatting.format_rate,
        date_fr=formatting.format_date,
        month_fr=formatting.format_month,
        datetime_fr=lambda value: formatting.format_datetime(value, tz_name),
        short_datetime=lambda value: formatting.format_short_datetime(value, tz_name, utc_now()),
        input_number=formatting.format_input_number,
        plain=formatting.format_quantity,  # a figure that says nothing of what is held
        trend=formatting.trend,
        pct_trend=formatting.percent_trend,
    )
    templates.env.globals.update(
        t=_template_text,
        N_=i18n.N_,
        tn=_template_plural,
        language=i18n.language,
        script_texts=_script_texts,
        app_name=APP_NAME,
        private_mode=_private.get,
        settings=settings,
        envelope_type_labels=ENVELOPE_TYPE_LABELS,
        origin_labels=ORIGIN_LABELS,
        gain_labels=GAIN_LABELS,
        income_type_labels=INCOME_TYPE_LABELS,
        country_name=country_name,
        property_use_labels=USE_LABELS,
        cost_category_labels=CATEGORY_LABELS,
        repayment_labels=REPAYMENT_LABELS,
        repayment_notes=REPAYMENT_NOTES,
        dutch_names=DUTCH_NAMES,
        effect_labels=EFFECT_LABELS,
        out_of_pocket=out_of_pocket,
        dashboard_url=dashboard_url,
        asset_url=asset_url,
        coming_from=coming_from,
        way_back=way_back,
        filtered_url=filtered_url,
        AssetPage=AssetPage,
        SalesPage=SalesPage,
        # Changes whenever a static file changes, so browsers never serve a stale copy.
        static_version=_static_version(),
    )
    return templates


def is_private(request: Request) -> bool:
    return request.cookies.get(PRIVATE_COOKIE) == "1"


def _money(value: float, currency: str = EUR, signed: bool = False) -> str:
    return formatting.HIDDEN if _private.get() else formatting.format_money(value, currency, signed)


def _quantity(value: float) -> str:
    return formatting.HIDDEN if _private.get() else formatting.format_quantity(value)


def _static_version() -> str:
    newest = max(
        (path.stat().st_mtime for path in STATIC_DIR.rglob("*") if path.is_file()), default=0
    )
    return str(int(newest))


def render(
    request: Request,
    template_name: str,
    context: dict[str, Any],
    status_code: int = 200,
    *,
    hide_amounts: bool = True,
) -> HTMLResponse:
    """`hide_amounts`: False for a page that is a download, and hides nothing in Private mode."""
    templates: Jinja2Templates = request.app.state.templates
    private = is_private(request)
    token = _private.set(private and hide_amounts)
    try:
        response = templates.TemplateResponse(
            request, template_name, context, status_code=status_code
        )
    finally:
        _private.reset(token)
    # Safari forgets after 7 days a cookie set by a script, but not one set by a server.
    if private:
        response.set_cookie(PRIVATE_COOKIE, "1", max_age=COOKIE_SECONDS, samesite="lax")
    # The choice, not the language of this answer, which may be that of an older form. Only with
    # a full page: a refresh takes seconds, and would undo a choice made meanwhile.
    if "HX-Request" not in request.headers:
        remember_language(response, request.cookies.get(LANGUAGE_COOKIE))
    return response


def remember_language(response: Response, code: str | None) -> None:
    """For the next pages, and for a year. An unknown language is ignored."""
    if code in i18n.LANGUAGES:
        response.set_cookie(LANGUAGE_COOKIE, code, max_age=COOKIE_SECONDS, samesite="lax")


AnyResponse = TypeVar("AnyResponse", bound=Response)


def confirm(response: AnyResponse, message: str) -> AnyResponse:
    """`message`, what was done, is shown once by the page that `response` gives or leads to:
    app.js reads the cookie and deletes it. It is not in the page itself, which a reload or the
    Back button would show again. Never an amount nor a quantity: Private mode hides none here."""
    response.set_cookie(DONE_COOKIE, quote(message, safe=""), max_age=DONE_SECONDS, samesite="lax")
    return response


def page_context(
    request: Request, session: Session, active_page: str, **extra: Any
) -> dict[str, Any]:
    """Context needed by base.html (sidebar highlight, top bar) plus page-specific values."""
    settings: Settings = request.app.state.settings
    return {
        "active_page": active_page,
        "last_refresh_at": last_refresh_at(session, settings.display_timezone),
        **extra,
    }


def render_current_content(
    request: Request, session: Session, flash_error: str | None = None
) -> Response:
    """For the HTMX requests that change something: the page they come from, without its
    frame. When it is about an Asset that has no transaction left, go to the dashboard."""
    address = current_address(request)
    listed = LISTS.get(address.path)
    if listed:
        context = listed(request, session, dict(parse_qsl(address.query)))
    else:
        context = current_content(request, session)
    if context is None:
        return Response(headers={"HX-Redirect": "/"})
    return render(request, context["content_template"], {**context, "flash_error": flash_error})


def current_address(request: Request) -> SplitResult:
    """Of the page an HTMX request comes from (HTMX sends it)."""
    return urlsplit(request.headers.get("HX-Current-URL", "/"))


def current_content(request: Request, session: Session) -> dict[str, Any] | None:
    """What the page an HTMX request comes from shows: the dashboard as selected, or the page
    of an Asset: the pages that new prices change. None for any other one."""
    address = current_address(request)
    if address.path == "/":
        view = view_of(request, session, dict(parse_qsl(address.query)))
        return {"content_template": "partials/portfolio_content.html", "view": view}
    prefix, _, asset_id = address.path.rpartition("/")
    if prefix == "/assets":
        return asset_content(request, session, asset_id)
    return None


def asset_content(request: Request, session: Session, asset_id: str) -> dict[str, Any] | None:
    """The page of an Asset; None when it does not exist."""
    known_id = int_or_none(asset_id)
    if known_id is None:
        return None
    page = build_asset_page(session, request.app.state.settings, known_id)
    if page is None:
        return None
    return {
        "content_template": "partials/asset_content.html",
        "page": page,
        "view": page.view,
        "sales_years": sales_page.sales_by_year(page.view.sales),
        "income_years": dividends_page.income_by_year(page.view.income),
    }


def sales_content(request: Request, session: Session, query: Mapping[str, str]) -> dict[str, Any]:
    """The "Ventes" page for the filters of its address."""
    view = sales_page.build(
        session,
        envelope_id=int_or_none(query.get("envelope")),
        asset_id=int_or_none(query.get("asset")),
    )
    return {"content_template": "partials/sales_content.html", "view": view}


def dividends_content(
    request: Request, session: Session, query: Mapping[str, str]
) -> dict[str, Any]:
    """The "Dividendes" page. The parameters are the filters of its history."""
    view = dividends_page.build(
        session,
        request.app.state.settings,
        envelope_id=int_or_none(query.get("envelope")),
        asset_id=int_or_none(query.get("asset")),
        year=int_or_none(query.get("year")),
    )
    return {"content_template": "partials/dividends_content.html", "view": view}


# The pages whose filters are in their address.
LISTS = {"/ventes": sales_content, "/dividendes": dividends_content}


def asset_url(asset: Asset) -> str:
    return f"/assets/{asset.id}"


def filtered_url(path: str, *, envelope_id: int | None = None, asset_id: int | None = None) -> str:
    """The address of one of these pages with its filters: /ventes?envelope=2&asset=1."""
    parameters = _filter_parameters(envelope_id, asset_id)
    return f"{path}?{parameters}" if parameters else path


def _filter_parameters(envelope_id: int | None, asset_id: int | None) -> str:
    query = {"envelope": envelope_id, "asset": asset_id}
    return urlencode({name: value for name, value in query.items() if value is not None})


# ---- forms opened from another page than the dashboard ----------------------------------
# From the page of an Asset (/lots/3/edit?from_asset=1), or from "Ventes" with its filters
# (/sales/5/edit?from_sales=1&envelope=2). They go back there once saved or cancelled. Ids, not
# an address: nobody can make a form lead to another site.


@dataclass(frozen=True)
class AssetPage:
    """The page of an Asset."""

    asset_id: int

    @property
    def parameters(self) -> str:
        """Those of the forms it opens."""
        return f"from_asset={self.asset_id}"

    @property
    def address(self) -> str:
        return f"/assets/{self.asset_id}"


@dataclass(frozen=True)
class SalesPage:
    """ "Ventes", with its filters."""

    envelope_id: int | None = None
    asset_id: int | None = None

    @property
    def parameters(self) -> str:
        filters = _filter_parameters(self.envelope_id, self.asset_id)
        return "from_sales=1" + (f"&{filters}" if filters else "")

    @property
    def address(self) -> str:
        return filtered_url("/ventes", envelope_id=self.envelope_id, asset_id=self.asset_id)


OpenedFrom = AssetPage | SalesPage | None  # None: the dashboard


def coming_from(url: str, opened_from: OpenedFrom) -> str:
    """`url`, of a form or of what it posts to, opened from that page."""
    if opened_from is None:
        return url
    return f"{url}{'&' if '?' in url else '?'}{opened_from.parameters}"


def opened_from(request: Request) -> OpenedFrom:
    query = request.query_params
    if "from_sales" in query:
        return SalesPage(int_or_none(query.get("envelope")), int_or_none(query.get("asset")))
    asset_id = int_or_none(query.get("from_asset"))
    return None if asset_id is None else AssetPage(asset_id)


def way_back(opened_from: OpenedFrom) -> str:
    """Where such a form leads."""
    return "/" if opened_from is None else opened_from.address


def redirect_after_save(request: Request, asset: Asset) -> RedirectResponse:
    """`asset`: of the Lot or the Sale just saved. It may be another one than the page the
    purchase form was opened from."""
    page = opened_from(request)
    if isinstance(page, AssetPage):
        page = AssetPage(asset.id)
    return RedirectResponse(way_back(page), status_code=303)


# ---- the selection, kept in the address: /?envelope=2&asset=1&origin=rsu ---------------


def dashboard_url(selection: Selection, **changes: Any) -> str:
    """The address of a selection, or of the same one with some `changes`:
    dashboard_url(view.selection, asset=None)."""
    selection = replace(selection, **changes)
    query = {
        "envelope": selection.envelope and selection.envelope.id,
        "asset": selection.asset and selection.asset.id,
        "origin": selection.origin,
    }
    parameters = urlencode({name: value for name, value in query.items() if value is not None})
    return f"/?{parameters}" if parameters else "/"


def view_of(request: Request, session: Session, query: Mapping[str, str]) -> PortfolioView:
    """The dashboard for the parameters of such an address. Anything unknown is ignored."""
    origin = query.get("origin")
    return build_portfolio(
        session,
        request.app.state.settings,
        envelope_id=int_or_none(query.get("envelope")),
        asset_id=int_or_none(query.get("asset")),
        origin=origin if origin in ORIGIN_LABELS else None,
    )


def int_or_none(value: str | None) -> int | None:
    try:
        return int(value or "")
    except ValueError:
        return None


# ---- what the purchase form and the Sale form share ----------------------------
# (as `tradeForm` in app.js and the field macros in macros.html)


def trade_values(transaction: Transaction) -> dict[str, str]:
    """Form values of an existing Lot or Sale (edit mode)."""
    return {
        "trade_date": format_date(transaction.trade_date),
        "quantity": format_input_number(transaction.quantity),
        "unit_price": format_input_number(transaction.unit_price),
        "fees": format_input_number(transaction.fees),
        "fx_rate": format_input_number(transaction.fx_rate),
        "fx_source": transaction.fx_source or "",
    }


def trade_message(text: str, transaction: Transaction) -> str:
    """What `confirm` says of a Lot or a Sale. `text`: names its {name} and its {date}."""
    return i18n.t(text, name=transaction.asset.name, date=format_date(transaction.trade_date))


def trade_form_state(values: dict[str, str], *, is_new: bool) -> dict[str, Any]:
    """The part of the Alpine state that `tradeForm` reads."""
    return {
        "tradeDate": values.get("trade_date", ""),
        "quantity": values.get("quantity", ""),
        "unitPrice": values.get("unit_price", ""),
        "fees": values.get("fees", ""),
        "fxRate": values.get("fx_rate", ""),
        "fxSource": values.get("fx_source", ""),
        # Fees are suggested on a new Lot or Sale, until typed. After a validation error
        # the form says so itself (hidden field fees_typed): empty fees may have been
        # cleared by the user, or still wait for a suggestion.
        "feesTyped": not is_new or values.get("fees_typed") == "1",
    }


def fee_schedule(envelope: Envelope, *, sale: bool = False) -> dict[str, float]:
    """What `tradeForm` suggests the fees from. The entry fee is for purchases only."""
    return {
        "orderPct": envelope.order_fee_pct or 0,
        "orderMinEur": envelope.order_fee_min_eur or 0,
        "entryPct": 0 if sale else envelope.entry_fee_pct or 0,
    }


def fx_field_context(values: dict[str, str], sale: bool = False) -> dict[str, Any]:
    """What partials/fx_field.html needs when it is rendered with a form."""
    iso_currency, _scale = parse_currency_input(values.get("currency", EUR))
    if not is_iso_currency(iso_currency) or iso_currency == EUR:
        return {"fx_currency": None}

    source = values.get("fx_source") or "manual"
    if source == "manual":
        message = i18n.t("Indiquez le taux appliqué par votre courtier.")
    elif sale:
        message = i18n.t(
            "Taux de référence du jour de vente. "
            "Modifiable : indiquez le taux réel de votre courtier."
        )
    else:
        message = i18n.t(
            "Taux de référence du jour d'achat. "
            "Modifiable : indiquez le taux réel de votre courtier."
        )
    return {
        "fx_currency": iso_currency,
        "fx_value": values.get("fx_rate", ""),
        "fx_source": source,
        "fx_message": message,
        "fx_of_sale": sale,
    }


# ---- dependencies ------------------------------------------------------------


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_price_provider(request: Request) -> PriceProvider:
    return request.app.state.price_provider


def get_fx_provider(request: Request) -> FxProvider:
    return request.app.state.fx_provider


async def read_form(request: Request) -> dict[str, str]:
    """The posted form as a plain dict of strings (uploaded files are ignored). From here on
    the request speaks the language the form was shown in."""
    form = await request.form()
    data = {key: value for key, value in form.items() if isinstance(value, str)}
    i18n.switch(data.get(LANGUAGE_FIELD, ""))
    return data


# ---- CSV files -----------------------------------------------------------------


async def read_upload(request: Request) -> tuple[str, bytes] | None:
    """The CSV file, when the form holds one: its name and its content."""
    upload = (await request.form()).get("file")
    if not isinstance(upload, UploadFile) or not upload.filename:
        return None
    # One byte more than allowed is enough to refuse it.
    return upload.filename, await upload.read(MAX_FILE_BYTES + 1)


def posted_file(upload: tuple[str, bytes] | None, data: dict[str, str]) -> dict[str, str]:
    """The form a preview works on: the file just uploaded, or `data` when the preview itself
    was sent again, with the content of the file and the choices made so far. Raises FormError
    without a usable file."""
    if upload is not None:
        return {"file_name": upload[0], "content": decode(upload[1])}
    if not data.get("content"):
        raise FormError("file", i18n.t("Choisissez un fichier CSV"))
    return data


def csv_response(file_name: str, content: str) -> Response:
    """A CSV file to save."""
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{file_name}"'},
    )


def why_not_done(plan: Any, signature: str) -> str:
    """After a confirmation that imported nothing. `signature`: of the preview confirmed."""
    if plan.signature == signature:
        return i18n.t("Aucune ligne à importer.")
    return i18n.t("L'aperçu a changé : vérifiez-le, puis importez.")
