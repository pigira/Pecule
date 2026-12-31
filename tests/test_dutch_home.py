"""The main home in the Dutch Tax report (box 1), on a fictional Property. GitHub issue #44. Every
expected amount is worked out by hand in the comments; the formulas alone: test_box1.py."""

import csv
import re
from collections.abc import Iterator
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings
from app.formatting import HIDDEN, NBSP
from app.models import PropertyCost
from app.services import dutch_report
from app.services.dutch_home import HomeOnlyReport, HomeYear
from app.timeutil import freeze_today
from app.web import PRIVATE_COOKIE
from tests.conftest import text_of
from tests.test_confirmations import post, said

HOME = {
    "name": "Maison démo",
    "country": "NL",
    "use": "main_home",
    "purchase_date": "01/08/2026",
    "price_eur": "300000",
    "share_pct": "50",
    "main_home_since": "15/09/2026",
}
# 1 % a month and 1 000 € of capital: 1 200, 1 190, 1 180 and 1 170 € in 2026, from 15/09.
LOAN = {
    "name": "Prêt démo",
    "amount_eur": "120000",
    "start_date": "15/08/2026",
    "months": "120",
    "rate_pct": "12",
    "repayment_type": "constant_capital",
}
COSTS = {
    "financial_adviser": "2500",
    "valuation": "600",
    "guarantee": "400,50",
    "notary_loan_deed": "900",
    "notary_purchase_deed": "1100",
    "estate_agent": "5000",
    "transfer_tax": "6000",
}


def page_of(year: int) -> str:
    return f"/fiscalite?country=nl&year={year}"


def csv_of(client: TestClient, year: int) -> list[dict[str, str]]:
    text = client.get(f"/fiscalite/rapport.csv?country=nl&year={year}").text
    return list(csv.DictReader(text.splitlines()))


@pytest.fixture(autouse=True)
def _after_the_year(app: FastAPI) -> Iterator[None]:
    freeze_today(date(2027, 2, 1))
    yield


@pytest.fixture
def home(client: TestClient) -> None:
    assert post(client, "/properties", HOME).status_code == 303
    assert post(client, "/properties/1/loans", LOAN).status_code == 303
    for category, amount in COSTS.items():
        cost(client, category, amount)
    woz(client, "2025", "276000")


def cost(client: TestClient, category: str, amount: str, day: str = "10/08/2026") -> None:
    values = {"category": category, "cost_date": day, "amount_eur": amount}
    assert post(client, "/properties/1/costs?kind=acquisition", values).status_code == 303


def woz(client: TestClient, year: str, amount: str) -> None:
    values = {"year": year, "amount_eur": amount}
    assert post(client, "/properties/1/woz-values", values).status_code == 303


def partner(client: TestClient, year: int, value: str) -> None:
    url = f"/fiscalite/details?country=nl&year={year}"
    assert post(client, url, {"partner": value}).status_code == 303


def of_year(session: Session, settings: Settings, year: int = 2026) -> HomeYear:
    session.expire_all()
    report = dutch_report.build(session, settings, "nl", year)
    assert report is not None
    (found,) = report.home.homes
    return found


def parts(balance) -> tuple[int | None, int, int, int | None]:
    return balance.notional_eur, balance.interest_eur, balance.costs_eur, balance.declared_eur


# ---- the amounts -----------------------------------------------------------------------


def test_the_year_of_the_purchase(session: Session, settings: Settings, home: None) -> None:
    """966 x 107 / 365 = 283.18; interest of 4 740; costs of 4 400.50."""
    found = of_year(session, settings)
    assert (found.days, found.days_in_year) == (107, 365)
    assert parts(found.whole) == (283, 4_740, 4_401, -8_858)
    # Half of each before rounding: 141.59, 2 370 and 2 200.25.
    assert parts(found.declared) == (141, 2_370, 2_201, -4_430)


def test_a_full_year_has_no_one_off_cost(
    client: TestClient, session: Session, settings: Settings, home: None
) -> None:
    """0.35 % of 280 000 = 980. Interest of 1 160, 1 150… 1 050: 13 260."""
    woz(client, "2026", "280000")
    found = of_year(session, settings, 2027)
    assert (found.days, found.woz.year) == (365, 2026)
    assert parts(found.whole) == (980, 13_260, 0, -12_280)
    assert parts(found.declared) == (490, 6_630, 0, -6_140)


def test_with_a_tax_partner_the_whole_balance_is_divided(
    client: TestClient, session: Session, settings: Settings, home: None
) -> None:
    partner(client, 2026, "1")
    found = of_year(session, settings)
    assert found.declared == found.whole and found.whole.declared_eur == -8_858
    page = text_of(client.get(page_of(2026)).text)
    assert "vos deux parts doivent faire 100 %" in page
    assert "vous déclarez votre quote-part" not in page
    partner(client, 2026, "0")
    page = text_of(client.get(page_of(2026)).text)
    assert "vous déclarez votre quote-part" in page and "doivent faire 100 %" not in page


def test_a_typed_interest_replaces_the_schedule_for_its_year_only(
    client: TestClient, session: Session, settings: Settings, home: None
) -> None:
    woz(client, "2026", "280000")
    answer = post(client, "/loans/1/interests", {"year": "2026", "amount_eur": "4700,20"})
    assert said(answer) == "Intérêts ajoutés : Prêt démo, 2026"
    assert of_year(session, settings).whole.interest_eur == 4_701
    assert of_year(session, settings, 2027).whole.interest_eur == 13_260
    assert "le montant de la banque que vous avez tapé" in text_of(client.get(page_of(2026)).text)
    assert "l'échéancier calculé par Pécule" in text_of(client.get(page_of(2027)).text)


def test_a_positive_balance_gets_the_deduction_for_a_small_debt(
    client: TestClient, session: Session, settings: Settings
) -> None:
    """Without any Loan, owned in full since long: 966 - 694 (694.24) = 272."""
    post(client, "/properties", {**HOME, "purchase_date": "01/03/2015", "share_pct": "",
                                 "main_home_since": ""})  # fmt: skip
    woz(client, "2025", "276000")
    found = of_year(session, settings)
    assert found.whole.small_debt_deduction_eur == 694
    assert found.declared.declared_eur == 272
    page = text_of(client.get(page_of(2026)).text)
    assert "Déduction pour petite dette" in page and "s'ajoute au revenu imposé" in page


# ---- the dates -------------------------------------------------------------------------


def test_without_a_registration_date_the_purchase_date_counts(
    client: TestClient, session: Session, settings: Settings, home: None
) -> None:
    post(client, "/properties/1", {**HOME, "main_home_since": ""})
    found = of_year(session, settings)
    assert (found.start, found.days) == (date(2026, 8, 1), 152)
    assert "la date d'achat (01/08/2026)" in text_of(client.get(page_of(2026)).text)


def test_a_former_tenant_counts_from_the_purchase(
    client: TestClient, session: Session, settings: Settings, home: None
) -> None:
    post(client, "/properties/1", {**HOME, "main_home_since": "01/01/2015"})
    assert of_year(session, settings).start == date(2026, 8, 1)


def test_what_was_paid_before_moving_in_is_to_be_checked(client: TestClient, home: None) -> None:
    assert "Avant le 15/09/2026" in text_of(client.get(page_of(2026)).text)
    assert "Avant le" not in text_of(client.get(page_of(2027)).text)


def test_a_whole_year_before_moving_in_deducts_nothing(
    client: TestClient, session: Session, settings: Settings, home: None
) -> None:
    """Bought in 2025, lived in from 2027: it may have been let in 2026."""
    post(client, "/properties/1", {**HOME, "purchase_date": "01/08/2025",
                                   "main_home_since": "10/01/2027"})  # fmt: skip
    found = of_year(session, settings)
    assert (found.days, parts(found.whole)) == (0, (0, 0, 0, 0))
    page = text_of(client.get(page_of(2026)).text)
    assert "les 4 740,00 € d'intérêts du prêt « Prêt démo », car ce bien n'était pas encore" in page
    assert "jusqu'à trois ans après l'année d'achat" in page and "Pécule les compte" not in page
    checks = {r["to_check"] for r in csv_of(client, 2026) if r["kind"] == "home_loan_interest"}
    assert checks == {"before_main_home"}


def test_the_year_of_the_purchase_counts_even_without_a_day_lived_in(
    client: TestClient, session: Session, settings: Settings, home: None
) -> None:
    post(client, "/properties/1", {**HOME, "main_home_since": "10/01/2027"})
    assert parts(of_year(session, settings).whole) == (0, 4_740, 4_401, -9_141)
    assert "Pécule les compte : vérifiez-le" in text_of(client.get(page_of(2026)).text)


def test_a_loan_without_an_instalment_yet_still_gives_its_costs(
    client: TestClient, session: Session, settings: Settings, home: None
) -> None:
    """Signed in December: the first instalment falls the year after, the costs do not."""
    post(client, "/loans/1", {**LOAN, "start_date": "15/12/2026"})
    found = of_year(session, settings)
    assert (found.whole.interest_eur, found.whole.costs_eur) == (0, 4_401)


# ---- what is missing or not counted ----------------------------------------------------


def test_a_missing_woz_value_is_named(
    client: TestClient, session: Session, settings: Settings, home: None
) -> None:
    """That of another year does not stand for it, nor does the price."""
    found = of_year(session, settings, 2027)
    assert parts(found.whole) == (None, 13_260, 0, None)
    page = client.get(page_of(2027)).text
    assert "Incomplet" in page and "non calculable" in page
    assert "la valeur WOZ de Maison démo au 1er janvier 2026" in text_of(page)
    assert "/properties/1/woz-values/new?year=2026" in page
    assert 'value="2026"' in client.get("/properties/1/woz-values/new?year=2026").text
    rows = csv_of(client, 2027)
    assert [r["date"] for r in rows if r["kind"] == "missing_woz_value"] == ["2026-01-01"]


def test_an_unspecified_notary_cost_is_named_and_not_counted(
    client: TestClient, session: Session, settings: Settings, home: None
) -> None:
    session.add(PropertyCost(property_id=1, kind="acquisition", category="notary",
                             cost_date=date(2026, 8, 20), amount_eur=1_500))  # fmt: skip
    session.commit()
    assert of_year(session, settings).whole.costs_eur == 4_401
    page = client.get(page_of(2026)).text
    assert "l'acte que paient des frais de notaire de Maison démo" in text_of(page)
    assert "précisez lequel des deux actes a été payé" in text_of(page)
    # The form offers the old category only to a row that has it.
    link = re.search(r'href="(/property-costs/\d+/edit)">.*?Préciser', page, re.S)[1]
    assert 'value="notary" selected' in client.get(link).text
    assert 'value="notary"' not in client.get("/properties/1/costs/new?kind=acquisition").text


def test_another_cost_is_to_be_checked(client: TestClient, home: None) -> None:
    cost(client, "other", "150")
    page = text_of(client.get(page_of(2026)).text)
    assert "Non compté, à vérifier : Autre (10/08/2026, 150,00 €)" in page


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"repayment_type": "interest_only"}, "car il est in fine"),
        ({"months": "361"}, "car il dure plus de 360 mois"),
        ({"interest_deductible": "no"}, "que vous avez indiqué comme non déductible"),
    ],
)
def test_a_loan_without_the_right_to_deduct_is_named(
    client: TestClient,
    session: Session,
    settings: Settings,
    home: None,
    changes: dict[str, str],
    reason: str,
) -> None:
    post(client, "/loans/1", {**LOAN, **changes})
    found = of_year(session, settings)
    # Its costs served to obtain it: they do not count either.
    assert (found.whole.interest_eur, found.whole.costs_eur) == (0, 0)
    page = text_of(client.get(page_of(2026)).text)
    assert reason in page and "aucun prêt de ce bien ne donne droit à la déduction" in page


def test_the_costs_are_to_be_checked_beside_a_loan_without_the_right(
    client: TestClient, home: None
) -> None:
    text = "Un autre prêt de ce bien ne donne pas ce droit"
    assert text not in text_of(client.get(page_of(2026)).text)
    other = {**LOAN, "name": "Prêt familial", "repayment_type": "interest_only"}
    post(client, "/properties/1/loans", other)
    assert text in text_of(client.get(page_of(2026)).text)


def test_the_costs_that_never_count_are_listed(client: TestClient, home: None) -> None:
    page = text_of(client.get(page_of(2026)).text)
    listed = page.split("Jamais déductible : ")[1].split("€).")[0]
    for label in ("Notaire : acte d'achat", "Agent immobilier (makelaar)", "Taxe d'achat"):
        assert label in listed, listed


def test_the_user_can_say_that_an_old_loan_keeps_the_right(
    client: TestClient, session: Session, settings: Settings, home: None
) -> None:
    changes = {"repayment_type": "interest_only", "interest_deductible": "yes"}
    post(client, "/loans/1", {**LOAN, **changes})
    assert of_year(session, settings).whole.interest_eur == 4_800  # 4 x 1 200
    assert "Vous l'avez indiqué comme déductible" in text_of(client.get(page_of(2026)).text)
    assert re.search(r'value="yes" selected', client.get("/loans/1/edit").text)


@pytest.mark.parametrize("changes", [{"country": "FR"}, {"use": "rental"}, {"use": "second_home"}])
def test_only_a_main_home_in_the_netherlands_counts(
    client: TestClient, home: None, changes: dict[str, str]
) -> None:
    post(client, "/properties/1", {**HOME, **changes})
    page = text_of(client.get(page_of(2026)).text)
    assert "Aucune résidence principale aux Pays-Bas" in page and "Maison démo" not in page


def test_a_home_bought_later_is_not_in_the_report(client: TestClient) -> None:
    post(client, "/properties", {**HOME, "purchase_date": "10/01/2027", "main_home_since": ""})
    assert "Maison démo" not in client.get(page_of(2026)).text
    assert "Maison démo" in client.get(page_of(2027)).text
    cost(client, "valuation", "600", "20/12/2026")  # paid before the purchase
    assert "Maison démo" in client.get(page_of(2026)).text


# ---- the page, the printable page, the CSV ---------------------------------------------


def test_2027_shows_the_home_only(
    client: TestClient, session: Session, settings: Settings, home: None
) -> None:
    woz(client, "2026", "280000")
    partner(client, 2027, "0")
    report = dutch_report.build(session, settings, "nl", 2027)
    assert isinstance(report, HomeOnlyReport) and report.is_complete
    for url in (page_of(2027), page_of(2027).replace("?", "/imprimer?")):
        page = text_of(client.get(url).text)
        assert "Revenus 2027, à déclarer en 2028" in page
        assert "Vos placements (« box 3 ») ne le sont pas encore" in page
        assert "−6 140,00 €" in page
        assert "Rendement fictif" not in page and "Incomplet" not in page
    form = client.get("/fiscalite/details?country=nl&year=2027").text
    assert 'name="partner"' in form and 'name="savings"' not in form


def test_the_home_changes_nothing_in_box_3(
    client: TestClient, session: Session, settings: Settings
) -> None:
    def box3():
        session.expire_all()
        report = dutch_report.build(session, settings, "nl", 2026)
        return report.wealth, report.notional, report.actual, report.notional_due

    before, dashboard = box3(), text_of(client.get("/").text)
    french = text_of(client.get("/fiscalite?country=fr&year=2025").text)
    post(client, "/properties", HOME)
    post(client, "/properties/1/loans", LOAN)
    woz(client, "2025", "276000")
    assert box3() == before
    assert text_of(client.get("/").text) == dashboard
    assert text_of(client.get("/fiscalite?country=fr&year=2025").text) == french


def test_the_csv_holds_the_home(client: TestClient, home: None) -> None:
    for year in (2026, 2027):
        rows = [r for r in csv_of(client, year) if r["property"]]
        assert {r["property"] for r in rows} == {"Maison démo"}
    rows = csv_of(client, 2026)
    steps = {r["name"]: (r["amount_eur"], r["declared_eur"]) for r in rows
             if r["kind"] == "home_step"}  # fmt: skip
    assert {name: tuple(map(float, both)) for name, both in steps.items()} == {
        "notional_amount": (283, 141),
        "loan_interest": (-4_740, -2_370),
        "deductible_costs": (-4_401, -2_201),
        "home_balance": (-8_858, -4_430),
        "small_debt_deduction": (0, 0),
        "to_declare": (-8_858, -4_430),
    }
    checks = {r["name"]: r["to_check"] for r in rows if r["kind"] == "home_cost"}
    assert checks == {
        "financial_adviser": "deducted",
        "valuation": "deducted",
        "guarantee": "deducted",
        "notary_loan_deed": "deducted",
        "notary_purchase_deed": "not_deductible",
        "estate_agent": "not_deductible",
        "transfer_tax": "not_deductible",
    }


def test_private_mode_hides_the_amounts_of_the_home(client: TestClient, home: None) -> None:
    woz(client, "2026", "280000")
    printed = client.get("/fiscalite/imprimer?country=nl&year=2027").text
    client.cookies.set(PRIVATE_COOKIE, "1")
    page = client.get(page_of(2027)).text
    assert HIDDEN in page and re.findall(rf"\d{NBSP}€", page) == []
    assert re.findall(rf"\d{NBSP}€", client.get("/immobilier").text) == []
    assert client.get("/fiscalite/imprimer?country=nl&year=2027").text == printed
    assert HIDDEN not in printed


def test_the_next_year_can_be_chosen_but_is_not_the_first_shown(client: TestClient) -> None:
    freeze_today(date(2026, 12, 30))
    page = client.get("/fiscalite?country=nl").text
    # The last full year, which has its rules like the others.
    assert re.search(r'<option value="2025" selected>', page)
    assert '<option value="2026">' in page
    assert '<option value="2027">' in page
    assert '<option value="2027"' not in client.get("/fiscalite?country=fr").text


def test_two_main_homes_are_pointed_out(client: TestClient, home: None) -> None:
    post(client, "/properties", {**HOME, "name": "Autre maison"})
    assert "Un seul peut l'être à la fois" in text_of(client.get(page_of(2026)).text)


# ---- what is typed ---------------------------------------------------------------------


def test_a_woz_value_is_added_edited_and_deleted(client: TestClient, home: None) -> None:
    listed = text_of(client.get("/immobilier").text)
    assert "Au 1er janvier 2025 276 000,00 €" in listed
    assert "résidence principale depuis le 15/09/2026" in listed
    assert 'value="276000"' in client.get("/woz-values/1/edit").text
    answer = post(client, "/woz-values/1", {"year": "2026", "amount_eur": "280000"})
    assert said(answer) == "Valeur WOZ modifiée : 2026"
    assert answer.headers["location"] == "/immobilier#woz-1"
    assert "1 valeur WOZ" in client.get("/immobilier").text  # what goes with the Property
    assert said(post(client, "/woz-values/1/delete")) == "Valeur WOZ supprimée : 2026"
    assert "Aucune valeur WOZ" in client.get("/immobilier").text


def test_the_interest_of_a_year_is_edited_and_deleted(client: TestClient, home: None) -> None:
    post(client, "/loans/1/interests", {"year": "2026", "amount_eur": "4700"})
    assert "Intérêts de 2026, selon la banque 4 700,00 €" in text_of(client.get("/immobilier").text)
    answer = post(client, "/loan-interests/1", {"year": "2026", "amount_eur": "0"})
    assert said(answer) == "Intérêts modifiés : Prêt démo, 2026"
    assert 'value="0"' in client.get("/loan-interests/1/edit").text
    answer = post(client, "/loan-interests/1/delete")
    assert said(answer) == "Intérêts supprimés : Prêt démo, 2026"


def test_a_loan_cannot_start_after_its_typed_interest(client: TestClient, home: None) -> None:
    """Its export would otherwise be refused."""
    post(client, "/loans/1/interests", {"year": "2026", "amount_eur": "4700"})
    answer = post(client, "/loans/1", {**LOAN, "start_date": "15/01/2027"})
    assert answer.status_code == 422
    assert "Des intérêts sont enregistrés pour 2026" in text_of(answer.text)


@pytest.mark.parametrize(
    ("url", "values", "reason"),
    [
        ("/properties/1/woz-values", {"year": "2025", "amount_eur": "1"}, "déjà un montant"),
        ("/properties/1/woz-values", {"year": "2028", "amount_eur": "1"}, "dans le futur"),
        ("/properties/1/woz-values", {"year": "25", "amount_eur": "1"}, "Année invalide"),
        ("/properties/1/woz-values", {"year": "", "amount_eur": "1"}, "Valeur invalide"),
        ("/properties/1/woz-values", {"year": "2026", "amount_eur": "0"}, "supérieur à 0"),
        ("/loans/1/interests", {"year": "2025", "amount_eur": "1"}, "ne commence qu'en 2026"),
        ("/loans/1/interests", {"year": "2026", "amount_eur": "-1"}, "être négatif"),
        ("/loans/1/interests", {"year": "2026", "amount_eur": ""}, "Valeur invalide"),
        ("/properties/1", {**HOME, "main_home_since": "01/01/2028"}, "dans le futur"),
        ("/loans/1", {**LOAN, "interest_deductible": "maybe"}, "Valeur invalide"),
    ],
)
def test_an_invalid_amount_is_refused(
    client: TestClient, home: None, url: str, values: dict[str, str], reason: str
) -> None:
    answer = post(client, url, values)
    assert answer.status_code == 422 and reason in text_of(answer.text)


def test_what_does_not_exist_is_not_found(client: TestClient, home: None) -> None:
    for url in ("/woz-values/9/edit", "/loan-interests/9/edit", "/loans/9/interests/new",
                "/properties/9/woz-values/new"):  # fmt: skip
        assert client.get(url).status_code == 404
