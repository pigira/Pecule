"""The tax that the Home balance saves, in the Dutch Tax report. GitHub issue #101. The fictional
home is that of test_dutch_home.py: -8 858 in 2026 for the whole Property, of which 9 141 of
interest and costs, and -4 430 for the half of its owner. The formulas alone: test_box1_tax.py."""

import re
from collections.abc import Iterator
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings
from app.formatting import HIDDEN, NBSP
from app.services import dutch_report
from app.services.dutch_home import SavingPart
from app.timeutil import freeze_today
from app.web import LANGUAGE_COOKIE, PRIVATE_COOKIE
from tests.conftest import text_of
from tests.test_confirmations import post
from tests.test_dutch_home import HOME, csv_of, home, of_year, page_of, parts, woz  # noqa: F401
from tests.test_dutch_refund import DETAILS, type_details

ALONE = {"partner": "0", "work_owner": "50000"}
BOTH = {"partner": "1", "work_owner": "50000", "work_partner": "120000"}


@pytest.fixture(autouse=True)
def _after_the_year(app: FastAPI) -> Iterator[None]:
    freeze_today(date(2027, 2, 1))
    yield


def saving_of(session: Session, settings: Settings, year: int = 2026) -> SavingPart:
    session.expire_all()
    report = dutch_report.build(session, settings, "nl", year)
    assert report is not None
    return report.saving


def card_of(client: TestClient, year: int = 2026) -> str:
    page = client.get(page_of(year)).text
    return text_of(page.split('id="tax-saving"')[1].split("</section>")[0])


# ---- the estimate ----------------------------------------------------------------------


@pytest.mark.usefixtures("home")
def test_without_a_partner_the_saving_is_that_of_the_ownership_share(
    client: TestClient, session: Session, settings: Settings
) -> None:
    """4 430 x (37.56 % + 6.398 %) = 1 947.34: 45 570 is still in the second bracket."""
    type_details(client, ALONE)
    saving = saving_of(session, settings)
    assert (saving.obstacles, saving.owner_saving_eur, saving.comparison) == ([], 1_947, None)
    card = card_of(client)
    assert "1 947,00 €" in card
    assert "Meilleure répartition" not in card


@pytest.mark.usefixtures("home")
def test_with_a_partner_three_splits_are_compared(
    client: TestClient, session: Session, settings: Settings
) -> None:
    """The owner: 8 858 x 43.958 % = 3 893.80. The partner: 8 858 x 49.50 %, minus 11.94 % of the
    9 141 deducted = 3 293.27."""
    type_details(client, BOTH)
    saving = saving_of(session, settings)
    found = saving.comparison
    assert found is not None and saving.owner_saving_eur is None
    assert (found.all_owner.saving_eur, found.all_partner.saving_eur) == (3_894, 3_293)
    assert (found.best.owner_pct, found.best.saving_eur) == (100, 3_894)
    card = card_of(client)
    assert "3 894,00 €" in card and "3 293,00 €" in card
    assert "Meilleure répartition" in card and "vous 100 %, votre partenaire 0 %" in card
    assert "économise le plus" in card and "pas un conseil" in card
    assert "vraie différence" not in card


@pytest.mark.usefixtures("home")
def test_two_similar_incomes_make_no_real_difference(client: TestClient) -> None:
    type_details(client, {**BOTH, "work_partner": "51000"})
    card = card_of(client)
    assert "vraie différence" in card and "économise le plus" not in card


@pytest.mark.usefixtures("home")
def test_the_annual_statement_replaces_the_gross_amount_and_the_scheme(
    client: TestClient, session: Session, settings: Settings
) -> None:
    gross = {"partner": "0", "work_owner": "100000", "work_owner_scheme": "30"}
    type_details(client, gross)
    (income,) = saving_of(session, settings).incomes
    assert (income.taxable_eur, income.is_estimated) == (70_000, True)
    assert "70 000,00 €" in card_of(client)
    type_details(client, {**gross, "work_owner_statement": "64000"})
    (income,) = saving_of(session, settings).incomes
    assert (income.taxable_eur, income.is_estimated) == (64_000, False)
    card = card_of(client)
    assert "64 000,00 €" in card and "70 000,00 €" not in card
    type_details(client, {"partner": "0", "work_owner_statement": "64000"})
    assert saving_of(session, settings).obstacles == []


@pytest.mark.usefixtures("home")
def test_the_report_of_2027_estimates_it_too(
    client: TestClient, session: Session, settings: Settings
) -> None:
    """6 140 x (38.02 % + 6.34 %) = 2 723.70."""
    woz(client, "2026", "280000")
    type_details(client, ALONE, 2027)
    assert saving_of(session, settings, 2027).owner_saving_eur == 2_724
    assert "2 724,00 €" in card_of(client, 2027)


def test_a_balance_above_zero_is_said_to_add_tax(
    client: TestClient, session: Session, settings: Settings
) -> None:
    """Without a loan: 966 of notional amount, minus 71.867 %: 272 x 43.958 % = 119.57."""
    post(client, "/properties", {**HOME, "purchase_date": "01/08/2020", "main_home_since": "",
                                 "share_pct": "100"})  # fmt: skip
    woz(client, "2025", "276000")
    type_details(client, ALONE)
    assert saving_of(session, settings).owner_saving_eur == -120
    assert "ajoute de l'impôt" in card_of(client)


def test_a_positive_balance_without_tax_adds_none(client: TestClient) -> None:
    post(client, "/properties", {**HOME, "purchase_date": "01/08/2020", "main_home_since": ""})
    woz(client, "2025", "276000")
    type_details(client, {"partner": "0", "work_owner": "0"})
    assert "ajoute de l'impôt" not in card_of(client)


@pytest.mark.usefixtures("home")
def test_splits_that_save_the_same_have_no_single_winner(client: TestClient) -> None:
    type_details(client, {"partner": "1", "work_owner": "85000", "work_partner": "85000"})
    card = card_of(client)
    assert "plusieurs répartitions économisent autant" in card
    assert "économise le plus" not in card
    best = next(r for r in csv_of(client, 2026) if r["name"] == "best")
    assert best["to_check"] == "tied"


# ---- what is missing -------------------------------------------------------------------


@pytest.mark.usefixtures("home")
@pytest.mark.parametrize(
    ("values", "obstacles", "reason"),
    [
        ({**BOTH, "work_partner": ""}, ["partner_income"], "revenu du travail de votre partenaire"),
        ({**BOTH, "work_owner": ""}, ["owner_income"], "votre revenu du travail"),
        ({"partner": "0"}, ["owner_income"], "votre revenu du travail"),
        ({**BOTH, "partner": ""}, ["partner_unknown"], "si vous avez un partenaire fiscal"),
        ({"partner": "1"}, ["owner_income", "partner_income"], "votre revenu du travail"),
    ],
)
def test_what_is_missing_is_named_and_nothing_is_compared(
    client: TestClient,
    session: Session,
    settings: Settings,
    values: dict[str, str],
    obstacles: list[str],
    reason: str,
) -> None:
    type_details(client, values)
    saving = saving_of(session, settings)
    assert saving.obstacles == obstacles
    assert (saving.comparison, saving.owner_saving_eur) == (None, None)
    card = card_of(client)
    assert reason in card and "Meilleure répartition" not in card and "€" not in card


@pytest.mark.usefixtures("home")
def test_a_partner_without_income_counts_as_zero(
    client: TestClient, session: Session, settings: Settings
) -> None:
    """Zero is an answer, unlike an empty field: no tax, so nothing to save."""
    type_details(client, {**BOTH, "work_partner": "0"})
    found = saving_of(session, settings).comparison
    assert found is not None and found.all_partner.saving_eur == 0


@pytest.mark.usefixtures("home")
def test_an_incomplete_home_balance_gives_no_estimate(
    client: TestClient, session: Session, settings: Settings
) -> None:
    type_details(client, ALONE, 2027)
    assert saving_of(session, settings, 2027).obstacles == ["home_incomplete"]


def test_without_a_main_home_nothing_is_shown(client: TestClient) -> None:
    type_details(client, ALONE)
    assert 'id="tax-saving"' not in client.get(page_of(2026)).text
    assert not [r for r in csv_of(client, 2026) if r["kind"].startswith("saving")]


def test_several_main_homes_give_no_estimate(
    client: TestClient, session: Session, settings: Settings
) -> None:
    for name in ("Une", "Deux"):
        post(client, "/properties", {**HOME, "name": name})
    woz(client, "2025", "276000")
    post(client, "/properties/2/woz-values", {"year": "2025", "amount_eur": "276000"})
    type_details(client, ALONE)
    assert saving_of(session, settings).obstacles == ["several_homes"]


# ---- the page --------------------------------------------------------------------------


@pytest.mark.usefixtures("home")
def test_the_page_says_what_the_estimate_leaves_out(client: TestClient) -> None:
    type_details(client, BOTH)
    card = card_of(client)
    for text in ("cotisations de retraite", "autres déductions", "« box 3 »",
                 "âge de la retraite", "chaque déclaration", "avance d'impôt"):  # fmt: skip
        assert text in card


@pytest.mark.usefixtures("home")
def test_it_changes_no_other_figure(
    client: TestClient, session: Session, settings: Settings
) -> None:
    def rest():
        session.expire_all()
        report = dutch_report.build(session, settings, "nl", 2026)
        found = of_year(session, settings)
        pages = [text_of(client.get(url).text) for url in ("/", "/dividendes", "/ventes")]
        return (
            parts(found.whole), parts(found.declared), report.wealth, report.notional,
            report.actual, report.missing_details, report.refund.verdict, pages,
        )  # fmt: skip

    type_details(client, {"partner": "1"})
    before = rest()
    type_details(client, BOTH)
    assert rest() == before


@pytest.mark.usefixtures("home")
def test_the_printable_page_and_the_csv_hold_it(client: TestClient) -> None:
    type_details(client, {**BOTH, "work_owner_scheme": "30", "work_partner_statement": "110000"})
    printed = client.get(page_of(2026).replace("?", "/imprimer?")).text
    assert "Meilleure répartition" in text_of(printed)
    assert "/fiscalite/details" not in printed
    rows = csv_of(client, 2026)
    scheme = next(r for r in rows if r["name"] == "work_owner_scheme")
    assert (scheme["kind"], scheme["rate"], scheme["amount_eur"]) == ("detail", "0.3", "")
    incomes = {r["name"]: (float(r["amount_eur"]), r["to_check"]) for r in rows
               if r["kind"] == "saving_income"}  # fmt: skip
    assert incomes == {"owner": (35_000, "estimate"), "partner": (110_000, "annual_statement")}
    splits = [r for r in rows if r["kind"] == "saving_split"]
    assert [(r["name"], r["rate"]) for r in splits[:2]] == [
        ("all_owner", "1.0"),
        ("all_partner", "0.0"),
    ]
    assert splits[2]["name"] == "best"
    type_details(client, {**BOTH, "work_partner": "51000"})
    best = next(r for r in csv_of(client, 2026) if r["name"] == "best")
    assert best["to_check"] == "no_real_difference"
    type_details(client, {**BOTH, "work_partner": ""})
    rows = csv_of(client, 2026)
    assert [r["name"] for r in rows if r["kind"] == "saving_not_estimated"] == ["partner_income"]
    type_details(client, ALONE)
    (row,) = [r for r in csv_of(client, 2026) if r["kind"] == "saving_step"]
    assert (row["name"], float(row["amount_eur"])) == ("owner_share", 1_947)


@pytest.mark.usefixtures("home")
@pytest.mark.parametrize("values", [ALONE, BOTH, {**BOTH, "work_partner": "51000"}])
def test_private_mode_hides_its_amounts(client: TestClient, values: dict[str, str]) -> None:
    type_details(client, values)
    client.cookies.set(PRIVATE_COOKIE, "1")
    page = client.get(page_of(2026)).text.split('id="tax-saving"')[1].split("</section>")[0]
    assert HIDDEN in page and re.findall(rf"\d[ {NBSP}]€", page) == []


# ---- what is typed ---------------------------------------------------------------------


def test_what_was_typed_comes_back_in_the_form(client: TestClient) -> None:
    type_details(client, {**BOTH, "work_owner_scheme": "27", "work_partner_statement": "110000,5"})
    form = client.get(DETAILS.format(year=2026)).text
    assert re.search(r'name="work_owner" value="50000"', form)
    assert re.search(r'name="work_partner_statement" value="110000,5"', form)
    assert re.search(r'<option value="27" selected>', form)


@pytest.mark.parametrize(
    ("values", "reason"),
    [
        ({"work_owner": "-1"}, "Ne peut pas être négatif"),
        ({"work_partner_statement": "-1"}, "Ne peut pas être négatif"),
        ({"work_owner_scheme": "35"}, "Valeur invalide"),
        ({"work_partner": "abc"}, "Nombre invalide"),
    ],
)
def test_an_invalid_income_is_refused(
    client: TestClient, values: dict[str, str], reason: str
) -> None:
    answer = post(client, DETAILS.format(year=2027), values)
    assert answer.status_code == 422 and reason in text_of(answer.text)


@pytest.mark.usefixtures("home")
def test_it_exists_in_english(client: TestClient) -> None:
    type_details(client, {**BOTH, "work_owner_scheme": "30"})
    client.cookies.set(LANGUAGE_COOKIE, "en")
    card = card_of(client)
    assert "Tax saved thanks to the home" in card and "Best partner split" in card
    assert "less 30%, expat scheme" in card
    assert "partenaire" not in card and "impôt" not in card
    page = client.get(DETAILS.format(year=2026)).text
    form = text_of(page.split('id="work"')[1].split("</section>")[0])
    assert "Your gross salary for the year" in form and "Votre" not in form
