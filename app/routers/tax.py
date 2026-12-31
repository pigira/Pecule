"""The "Fiscalité" page: the Tax report of a country and a year, its printable version, its CSV
and the details the owner may add."""

from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import get_session
from app.formatting import format_input_number
from app.schemas import EXPAT_SCHEMES, form_errors
from app.services import dutch_report, dutch_report_file, tax_report, tax_report_file
from app.services.dutch_home import HomeOnlyReport
from app.tax_rules import (
    FRANCE,
    HOME_RULES,
    NETHERLANDS,
    TAX_COUNTRIES,
    DutchRules,
    FrenchRules,
    HomeRules,
    rules_of,
    years_with_rules,
)
from app.taxation import HALF_A_CENT, available
from app.timeutil import local_today
from app.web import (
    COOKIE_SECONDS,
    csv_response,
    get_settings,
    int_or_none,
    page_context,
    read_form,
    render,
)

Report = tax_report.FrenchReport | dutch_report.DutchReport | HomeOnlyReport

router = APIRouter(prefix="/fiscalite")

# The last choice, kept like the Interface language.
COUNTRY_COOKIE = "pecule_tax_country"
YEAR_COOKIE = "pecule_tax_year"


def tax_url(country: str, year: int, page: str = "") -> str:
    return f"/fiscalite{page}?country={country}&year={year}"


def report_partial(report: Report) -> str:
    """The template that shows it."""
    if isinstance(report, HomeOnlyReport):
        return "partials/dutch_home_report.html"
    if isinstance(report, dutch_report.DutchReport):
        return "partials/dutch_report.html"
    return "partials/tax_report.html"


def _build(session: Session, settings: Settings, country: str, year: int) -> Report | None:
    """None when there are no rules for it."""
    module = tax_report if country == FRANCE else dutch_report
    return module.build(session, settings, country, year)


def _chosen(values: Mapping[str, str], country: str, year: str) -> tuple[str | None, int | None]:
    """The country and the year found under these names; None for an unknown one."""
    code, number = values.get(country), int_or_none(values.get(year))
    return code if code in TAX_COUNTRIES else None, number


@router.get("", response_class=HTMLResponse)
def tax_page(
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    """The address says which report; without it, the one seen last."""
    country, year = _chosen(request.query_params, "country", "year")
    last_country, last_year = _chosen(request.cookies, COUNTRY_COOKIE, YEAR_COOKIE)
    country = country or last_country
    years = tax_report.year_choices(session, settings, country or "")
    known_years = years_with_rules(country or "")
    this_year = local_today(settings.display_timezone).year
    default = this_year - 1  # the last full one
    if known_years and default not in known_years:
        # The latest that has begun; the next one is only shown when it is asked for.
        default = max((y for y in known_years if y <= this_year), default=known_years[0])
    year = next((y for y in (year, last_year) if y in years), default)

    report = _build(session, settings, country, year) if country else None
    context = page_context(
        request,
        session,
        "tax",
        report=report,
        country=country,
        year=year,
        years=years,
        tax_countries=TAX_COUNTRIES,
        known_years=known_years,
        tax_url=tax_url,
        report_partial=report_partial,
        printed=False,
    )
    response = render(request, "tax.html", context)
    if country:
        for name, value in ((COUNTRY_COOKIE, country), (YEAR_COOKIE, str(year))):
            response.set_cookie(name, value, max_age=COOKIE_SECONDS, samesite="lax")
    return response


@router.get("/imprimer", response_class=HTMLResponse)
def printable_page(
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> Response:
    """The same report, to print or to save as a PDF. It hides nothing, like the exports."""
    report = _report_of(request, session, settings)
    if report is None:
        return _back_to_page(request)
    context: dict[str, Any] = {
        "report": report,
        "tax_countries": TAX_COUNTRIES,
        "tax_url": tax_url,
        "report_partial": report_partial,
        "printed": True,
    }
    return render(request, "tax_print.html", context, hide_amounts=False)


@router.get("/rapport.csv")
def report_csv(
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> Response:
    report = _report_of(request, session, settings)
    if report is None:
        return _back_to_page(request)
    name = f"rapport-fiscal-{report.country}-{report.year}.csv"
    if isinstance(report, HomeOnlyReport):
        return csv_response(name, dutch_report_file.home_csv(report))
    if isinstance(report, dutch_report.DutchReport):
        return csv_response(name, dutch_report_file.report_csv(report))
    return csv_response(name, tax_report_file.report_csv(report))


@router.get("/details", response_class=HTMLResponse)
def details_page(
    request: Request,
    session: Session = Depends(get_session),
) -> Response:
    country, year = _chosen(request.query_params, "country", "year")
    if country is None or year is None or rules_of(country, year) is None:
        return _back_to_page(request)
    details = tax_report.read_details(session, country, year)
    typed = details.model_dump()
    household_year = None
    if country == FRANCE and (nearest := tax_report.nearest_household(session, year)):
        household_year, situation = nearest
        typed |= situation
    values = {name: format_input_number(v) for name, v in typed.items()}
    return _render_details(request, session, country, year, values, household_year=household_year)


@router.post("/details", response_class=HTMLResponse)
def save_details(
    request: Request,
    data: dict[str, str] = Depends(read_form),
    session: Session = Depends(get_session),
) -> Response:
    country, year = _chosen(request.query_params, "country", "year")
    if country is None or year is None or rules_of(country, year) is None:
        return _back_to_page(request)
    try:
        form = tax_report.DETAILS_FORMS[country].model_validate(data)
    except ValidationError as exc:
        return _render_details(request, session, country, year, data, form_errors(exc))
    tax_report.save_details(session, country, year, form)
    return RedirectResponse(tax_url(country, year), status_code=303)


def _report_of(request: Request, session: Session, settings: Settings) -> Report | None:
    """The one the address asks for; None when there are no rules for it."""
    country, year = _chosen(request.query_params, "country", "year")
    if country is None or year is None:
        return None
    return _build(session, settings, country, year)


def _back_to_page(request: Request) -> RedirectResponse:
    """The page says why there is nothing."""
    country, year = _chosen(request.query_params, "country", "year")
    known = country is not None and year is not None
    return RedirectResponse(tax_url(country, year) if known else "/fiscalite", status_code=303)


def _render_details(
    request: Request,
    session: Session,
    country: str,
    year: int,
    values: dict[str, str],
    errors: dict[str, str] | None = None,
    household_year: int | None = None,
) -> HTMLResponse:
    """`household_year`: the year that its situation and its parts were taken from, if any."""
    rules = rules_of(country, year)
    context = page_context(
        request,
        session,
        "tax",
        values=values,
        errors=errors or {},
        country=country,
        year=year,
        expat_schemes=EXPAT_SCHEMES,
        # For a year with the main home only, nothing on box 3 is asked.
        is_home_only=isinstance(rules, HomeRules),
        has_home_rules=country == NETHERLANDS and year in HOME_RULES,
        depends_on_contest=isinstance(rules, DutchRules) and rules.depends_on_contest,
        has_scale=isinstance(rules, FrenchRules) and rules.scale is not None,
        household_year=household_year,
        counts_own_use=isinstance(rules, DutchRules) and rules.counts_own_use,
        **(_computed_losses(session, year) if country == FRANCE else {}),
        action=tax_url(country, year, "/details"),
        back_url=tax_url(country, year),
    )
    return render(request, "tax_details.html", context, status_code=422 if errors else 200)


def _computed_losses(session: Session, year: int) -> dict[str, Any]:
    """What is written beside the field of the Carried-forward losses."""
    losses = tax_report.computed_losses(session, year)
    amount_eur = available(losses)
    return {
        "computed_losses_eur": amount_eur if amount_eur >= HALF_A_CENT else None,
        "typed_losses_year": next((loss.year for loss in losses if loss.is_typed), None),
        "first_loss_year": tax_report.first_loss_year(),
    }
