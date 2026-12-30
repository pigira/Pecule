"""The Provisional refund in the Dutch Tax report, checked against the Home balance. GitHub issue
#100. The fictional home is that of test_dutch_home.py, whose balance is worked out there by hand:
-8 858 in 2026 for the whole Property, -4 430 for the half of its owner."""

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
from app.services.dutch_home import RefundPart
from app.timeutil import freeze_today
from app.web import PRIVATE_COOKIE
from tests.conftest import text_of
from tests.test_confirmations import post
from tests.test_dutch_home import HOME, csv_of, home, page_of, woz  # noqa: F401

DETAILS = "/fiscalite/details?country=nl&year={year}"
OWNER = {"partner": "0", "refund_owner": "1200", "refund_owner_balance": "-4430"}
BOTH = {
    "partner": "1",
    "refund_owner": "1200",
    "refund_owner_balance": "-5000",
    "refund_partner": "900",
    "refund_partner_balance": "-3858",
}


@pytest.fixture(autouse=True)
def _after_the_year(app: FastAPI) -> Iterator[None]:
    freeze_today(date(2027, 2, 1))
    yield


def type_details(client: TestClient, values: dict[str, str], year: int = 2026) -> None:
    assert post(client, DETAILS.format(year=year), values).status_code == 303


def refund_of(session: Session, settings: Settings, year: int = 2026) -> RefundPart:
    session.expire_all()
    report = dutch_report.build(session, settings, "nl", year)
    assert report is not None
    return report.refund


def card_of(client: TestClient, year: int = 2026) -> str:
    page = client.get(page_of(year)).text
    return text_of(page.split('id="tax-refund"')[1].split("</section>")[0])


# ---- the check -------------------------------------------------------------------------


@pytest.mark.usefixtures("home")
def test_a_refund_based_on_part_of_a_year_is_too_low_for_a_full_one(
    client: TestClient,
    session: Session,
    settings: Settings,
) -> None:
    """The letter of 2027 repeats the balance of 2026, from September on: -4 430 against -6 140."""
    woz(client, "2026", "280000")
    type_details(client, OWNER, 2027)
    refund = refund_of(session, settings, 2027)
    assert (refund.letters_balance_eur, refund.computed_balance_eur) == (-4_430, -6_140)
    assert (refund.verdict, refund.difference_eur) == ("too_low", 1_710)
    card = card_of(client, 2027)
    assert "L'avance semble trop basse" in card and "1 710,00 €" in card
    assert "pas un écart d'impôt" in card


@pytest.mark.usefixtures("home")
def test_a_refund_that_deducts_more_is_too_high(
    client: TestClient,
    session: Session,
    settings: Settings,
) -> None:
    type_details(client, {**OWNER, "refund_owner_balance": "-6000,50"})
    refund = refund_of(session, settings)
    assert (refund.verdict, refund.difference_eur) == ("too_high", 1_570.5)
    card = card_of(client)
    assert "L'avance semble trop haute" in card and "à rembourser" in card


@pytest.mark.usefixtures("home")
@pytest.mark.parametrize(
    ("typed", "verdict"),
    [
        ("-4430", "close"),
        ("-4330,01", "close"),
        ("-4529,99", "close"),
        ("-4330", "too_low"),
        ("-4530", "too_high"),
    ],
)
def test_a_difference_below_100_euros_is_not_reported(
    client: TestClient,
    session: Session,
    settings: Settings,
    typed: str,
    verdict: str,
) -> None:
    type_details(client, {**OWNER, "refund_owner_balance": typed})
    assert refund_of(session, settings).verdict == verdict
    card = card_of(client)
    assert ("Écart" in card) == (verdict != "close")
    assert ("Les deux soldes correspondent" in card) == (verdict == "close")


@pytest.mark.usefixtures("home")
def test_the_letters_of_both_partners_are_added_up(
    client: TestClient,
    session: Session,
    settings: Settings,
) -> None:
    """Against the whole balance: 5 000 + 3 858 = 8 858."""
    type_details(client, BOTH)
    refund = refund_of(session, settings)
    assert (refund.letters_balance_eur, refund.computed_balance_eur, refund.verdict) == (
        -8_858,
        -8_858,
        "close",
    )
    card = card_of(client)
    assert "Votre partenaire fiscal" in card and "2 100,00 €" in card  # both refunds


@pytest.mark.usefixtures("home")
def test_one_letter_is_compared_with_the_whole_balance_of_two_partners(
    client: TestClient,
    session: Session,
    settings: Settings,
) -> None:
    """The other partner receives nothing, so nothing else is deducted yet."""
    only_partner = {"partner": "1", "refund_partner": "900", "refund_partner_balance": "-3858"}
    type_details(client, only_partner)
    refund = refund_of(session, settings)
    assert (refund.verdict, refund.difference_eur) == ("too_low", 5_000)
    text = "Une seule lettre est comptée"
    assert text in card_of(client)
    type_details(client, BOTH)
    assert text not in card_of(client)
    type_details(client, OWNER)  # without a partner, there is no other letter
    assert text not in card_of(client)


@pytest.mark.usefixtures("home")
def test_a_forgotten_minus_sign_is_pointed_out(client: TestClient) -> None:
    type_details(client, {**OWNER, "refund_owner_balance": "4430"})
    assert "vérifiez son signe" in card_of(client)
    type_details(client, {**OWNER, "refund_owner_balance": "-3000"})
    assert "vérifiez son signe" not in card_of(client)


# ---- what cannot be compared -----------------------------------------------------------


@pytest.mark.usefixtures("home")
@pytest.mark.parametrize(
    ("values", "obstacle", "reason"),
    [
        ({**OWNER, "refund_owner_balance": ""}, "letter_balance", "écrit sur la lettre"),
        ({**BOTH, "refund_partner_balance": ""}, "letter_balance", "écrit sur la lettre"),
        ({**OWNER, "partner": ""}, "partner_unknown", "si vous avez un partenaire fiscal"),
        ({**BOTH, "partner": "0"}, "no_partner", "au nom d'un partenaire fiscal"),
    ],
)
def test_what_was_typed_may_not_be_enough_to_compare(
    client: TestClient,
    session: Session,
    settings: Settings,
    values: dict[str, str],
    obstacle: str,
    reason: str,
) -> None:
    type_details(client, values)
    refund = refund_of(session, settings)
    assert (refund.obstacles, refund.verdict, refund.difference_eur) == ([obstacle], None, None)
    card = card_of(client)
    assert "Pécule ne peut pas comparer" in card and reason in card
    assert "semble trop" not in card


@pytest.mark.usefixtures("home")
def test_an_incomplete_home_balance_is_not_compared(
    client: TestClient,
    session: Session,
    settings: Settings,
) -> None:
    """The WOZ value of 2026 is missing."""
    type_details(client, OWNER, 2027)
    assert refund_of(session, settings, 2027).obstacles == ["home_incomplete"]
    assert "le solde du logement calculé est incomplet" in card_of(client, 2027)


def test_without_one_main_home_there_is_nothing_to_compare_with(
    client: TestClient, session: Session, settings: Settings
) -> None:
    type_details(client, OWNER)
    assert refund_of(session, settings).obstacles == ["no_home"]
    assert "aucune résidence principale" in card_of(client)
    for name in ("Une", "Deux"):
        post(client, "/properties", {**HOME, "name": name})
    woz(client, "2025", "276000")
    post(client, "/properties/2/woz-values", {"year": "2025", "amount_eur": "276000"})
    assert refund_of(session, settings).obstacles == ["several_homes"]


# ---- the page --------------------------------------------------------------------------


@pytest.mark.parametrize("year", [2026, 2027])
def test_without_a_refund_the_report_says_what_it_is(client: TestClient, year: int) -> None:
    card = card_of(client, year)
    assert f"Aucune avance enregistrée pour {year}" in card
    assert "voorlopige aanslag" in card
    assert "ne peut pas comparer" not in card and "semble trop" not in card
    assert "refund_step" not in {row["kind"] for row in csv_of(client, year)}


def test_the_dates_name_the_right_years(client: TestClient) -> None:
    """The income of 2026 is declared in 2027; the refund of 2027 arrives in December 2026."""
    card = card_of(client, 2026)
    assert "Décembre 2026 : l'avance de 2027 arrive" in card
    assert "après le 15 octobre 2026" in card
    assert "Printemps 2027 : la déclaration des revenus de 2026" in card
    assert "avant le 1er mai 2027" in card
    assert "Printemps 2028 : la déclaration des revenus de 2027" in card_of(client, 2027)


@pytest.mark.usefixtures("home")
def test_it_changes_no_other_figure(
    client: TestClient,
    session: Session,
    settings: Settings,
) -> None:
    def rest():
        session.expire_all()
        report = dutch_report.build(session, settings, "nl", 2026)
        pages = [text_of(client.get(url).text) for url in ("/", "/dividendes", "/ventes")]
        return report.wealth, report.notional, report.actual, report.missing_details, pages

    type_details(client, {"partner": "1"})
    before = rest()
    type_details(client, BOTH)
    assert rest() == before


@pytest.mark.usefixtures("home")
def test_the_printable_page_and_the_csv_hold_it(
    client: TestClient,
) -> None:
    type_details(client, {**OWNER, "refund_owner_balance": "-3000"})
    printed = client.get(page_of(2026).replace("?", "/imprimer?")).text
    assert "L'avance semble trop basse" in text_of(printed)
    assert "/fiscalite/details" not in printed
    rows = csv_of(client, 2026)
    typed = {r["name"]: float(r["amount_eur"]) for r in rows
             if r["kind"] == "detail" and r["name"].startswith("refund")}  # fmt: skip
    assert typed == {"refund_owner": 1_200, "refund_owner_balance": -3_000}
    steps = {r["name"]: (float(r["amount_eur"]), r["to_check"]) for r in rows
             if r["kind"] == "refund_step"}  # fmt: skip
    assert steps == {
        "letters_home_balance": (-3_000, ""),
        "computed_home_balance": (-4_430, ""),
        "difference": (1_430, "too_low"),
    }
    type_details(client, {**OWNER, "refund_owner_balance": ""})
    found = [r["name"] for r in csv_of(client, 2026) if r["kind"] == "refund_not_comparable"]
    assert found == ["letter_balance"]


@pytest.mark.usefixtures("home")
@pytest.mark.parametrize("balance", ["-3000", "-4430", ""])
def test_private_mode_hides_its_amounts(
    client: TestClient,
    balance: str,
) -> None:
    type_details(client, {**OWNER, "refund_owner_balance": balance})
    client.cookies.set(PRIVATE_COOKIE, "1")
    page = client.get(page_of(2026)).text.split('id="tax-refund"')[1]
    assert HIDDEN in page and re.findall(rf"\d[ {NBSP}]€", page) == []


# ---- what is typed ---------------------------------------------------------------------


def test_a_corrected_letter_replaces_the_one_before(
    client: TestClient, session: Session, settings: Settings
) -> None:
    type_details(client, OWNER)
    form = client.get(DETAILS.format(year=2026)).text
    assert re.search(r'name="refund_owner_balance" value="-4430"', form)
    type_details(client, {**OWNER, "refund_owner": "1500"})
    (letter,) = refund_of(session, settings).letters
    assert (letter.person, letter.amount_eur, letter.balance_eur) == ("owner", 1_500, -4_430)
    type_details(client, {"partner": "0"})
    assert refund_of(session, settings).letters == []
    assert refund_of(session, settings, 2027).letters == []


@pytest.mark.parametrize(
    ("values", "reason"),
    [
        ({"refund_owner": "0"}, "supérieur à 0"),
        ({"refund_partner": "-5"}, "supérieur à 0"),
        ({"refund_owner_balance": "-4430"}, "Indiquez aussi le montant de l'avance"),
        ({"refund_partner_balance": "-4430"}, "Indiquez aussi le montant de l'avance"),
        ({"refund_owner": "abc", "refund_owner_balance": "-4430"}, "Nombre invalide"),
    ],
)
def test_an_invalid_letter_is_refused(
    client: TestClient, values: dict[str, str], reason: str
) -> None:
    for year in (2026, 2027):
        answer = post(client, DETAILS.format(year=year), values)
        assert answer.status_code == 422 and reason in text_of(answer.text)
        assert text_of(answer.text).count("Indiquez aussi") == (1 if "aussi" in reason else 0)
