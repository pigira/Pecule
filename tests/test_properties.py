"""The "Immobilier" page: Properties, their Acquisition costs and their Works (GitHub issue #42)."""

import re
from html import unescape

import pytest
from fastapi.testclient import TestClient

from app.formatting import HIDDEN
from app.web import PRIVATE_COOKIE
from tests.conftest import text_of
from tests.test_confirmations import post, said

FLAT = {
    "name": "Appartement démo",
    "country": "NL",
    "use": "main_home",
    "purchase_date": "01/03/2024",
    "price_eur": "300 000",
    "share_pct": "50",
    "address": "1 rue de l'Exemple",
}
NOTARY = {
    "category": "notary_loan_deed",
    "cost_date": "02/03/2024",
    "amount_eur": "1 500,50",
    "note": "Acte",
}
TAX = {"category": "transfer_tax", "cost_date": "02/03/2024", "amount_eur": "6000"}
KITCHEN = {"category": "kitchen", "cost_date": "10/06/2024", "amount_eur": "12 000", "note": "Pose"}


@pytest.fixture
def flat(client: TestClient) -> None:
    """300,000 € + 1,500.50 € + 6,000 € of Acquisition costs + 12,000 € of Works = 319,500.50 €."""
    assert post(client, "/properties", FLAT).status_code == 303
    for kind, cost in (("acquisition", NOTARY), ("acquisition", TAX), ("works", KITCHEN)):
        assert post(client, f"/properties/1/costs?kind={kind}", cost).status_code == 303


def page(client: TestClient) -> str:
    answer = client.get("/immobilier")
    assert answer.status_code == 200
    return answer.text


def breakdown(markup: str) -> dict[str, list[str]]:
    """The amounts of each line of "Coût total", for the whole Property then for the share."""
    table = markup.split('class="cost-table"')[1].split("</table>")[0]
    rows = re.findall(r"<tr[^>]*>\s*<th scope=\"row\">(.*?)</th>(.*?)</tr>", table, flags=re.S)
    return {
        text_of(name): [text_of(cell) for cell in re.findall(r"<td[^>]*>(.*?)</td>", cells, re.S)]
        for name, cells in rows
    }


# ---- the page and its figures ------------------------------------------------------


def test_the_total_cost_is_the_price_the_costs_and_the_works(
    client: TestClient, flat: None
) -> None:
    assert breakdown(page(client)) == {
        "Prix d'achat": ["300 000,00 €", "150 000,00 €"],
        "Frais d'achat": ["7 500,50 €", "3 750,25 €"],
        "Travaux": ["12 000,00 €", "6 000,00 €"],
        "Coût total": ["319 500,50 €", "159 750,25 €"],
    }


def test_a_property_owned_in_full_shows_its_amounts_once(client: TestClient) -> None:
    post(client, "/properties", {**FLAT, "share_pct": ""})  # 100 % by default
    assert breakdown(page(client))["Coût total"] == ["300 000,00 €"]


def test_the_page_describes_the_property_and_its_rows(client: TestClient, flat: None) -> None:
    text = text_of(page(client))
    for expected in (
        "Appartement démo Résidence principale",
        "Pays-Bas",
        "acheté le 01/03/2024",
        "1 rue de l'Exemple",
        "Notaire",
        "Acte",
        "Cuisine",
        "10/06/2024",
    ):
        assert expected in text, expected


def test_the_page_says_that_it_does_not_know_the_current_value(
    client: TestClient, flat: None
) -> None:
    assert "Pécule ne connaît pas la valeur actuelle" in text_of(page(client))


def test_without_any_property_the_page_explains_what_it_is_for(client: TestClient) -> None:
    text = text_of(page(client))
    assert "Aucun bien enregistré" in text
    assert "séparément de votre portefeuille" in text
    assert "Pécule ne connaît pas la valeur actuelle" in text
    assert 'href="/properties/new"' in page(client)


def test_the_page_is_in_the_navigation(client: TestClient) -> None:
    assert 'href="/immobilier"' in client.get("/").text
    link = page(client).split('href="/immobilier"')[1].split(">")[0]
    assert 'aria-current="page"' in link


def test_several_properties_are_never_added_up(client: TestClient) -> None:
    post(client, "/properties", {**FLAT, "share_pct": "100"})
    post(client, "/properties", {**FLAT, "name": "Studio", "share_pct": "100"})
    text = text_of(page(client))
    assert "Appartement démo" in text and "Studio" in text
    assert "600 000,00" not in text


def test_private_mode_hides_the_amounts(client: TestClient, flat: None) -> None:
    client.cookies.set(PRIVATE_COOKIE, "1")
    markup = page(client)
    assert "€" not in text_of(markup)
    assert breakdown(markup)["Coût total"] == [HIDDEN, HIDDEN]


def test_a_property_changes_nothing_on_the_dashboard(
    client: TestClient, demo_portfolio: None
) -> None:
    def figures() -> str:
        return client.get("/").text

    before = figures()
    post(client, "/properties", FLAT)
    post(client, "/properties/1/costs?kind=works", KITCHEN)
    assert figures() == before


# ---- adding, editing, deleting -----------------------------------------------------


def test_a_property_is_edited(client: TestClient, flat: None) -> None:
    form = unescape(client.get("/properties/1/edit").text)
    assert 'value="Appartement démo"' in form and 'value="300000"' in form
    assert '"01/03/2024"' in form and 'value="50"' in form
    changed = {**FLAT, "name": "Maison", "price_eur": "310000", "use": "rental"}
    assert said(post(client, "/properties/1", changed)) == "Bien modifié : Maison"
    text = text_of(page(client))
    assert "Maison Location" in text and "Appartement démo" not in text
    assert breakdown(page(client))["Coût total"][0] == "329 500,50 €"  # its rows are kept


def test_a_cost_is_edited_and_deleted(client: TestClient, flat: None) -> None:
    form = unescape(client.get("/property-costs/1/edit").text)
    assert 'value="1500,5"' in form and 'value="Acte"' in form
    answer = post(client, "/property-costs/1", {**NOTARY, "amount_eur": "2000"})
    assert said(answer) == "Frais d'achat modifiés : Notaire : acte de prêt, 02/03/2024"
    assert answer.headers["location"] == "/immobilier#acquisition-1"
    assert breakdown(page(client))["Frais d'achat"][0] == "8 000,00 €"

    answer = post(client, "/property-costs/1/delete")
    assert said(answer) == "Frais d'achat supprimés : Notaire : acte de prêt, 02/03/2024"
    assert breakdown(page(client))["Frais d'achat"][0] == "6 000,00 €"


def test_works_are_edited_and_deleted(client: TestClient, flat: None) -> None:
    answer = post(client, "/property-costs/3", {**KITCHEN, "category": "bathroom"})
    assert said(answer) == "Travaux modifiés : Salle de bains, 10/06/2024"
    assert answer.headers["location"] == "/immobilier#works-1"
    assert said(post(client, "/property-costs/3/delete")) == (
        "Travaux supprimés : Salle de bains, 10/06/2024"
    )
    assert breakdown(page(client))["Travaux"][0] == "0,00 €"


def test_what_is_added_is_confirmed_without_its_amount(client: TestClient) -> None:
    assert said(post(client, "/properties", FLAT)) == "Bien ajouté : Appartement démo"
    answer = post(client, "/properties/1/costs?kind=acquisition", NOTARY)
    assert said(answer) == "Frais d'achat ajoutés : Notaire : acte de prêt, 02/03/2024"
    answer = post(client, "/properties/1/costs?kind=works", KITCHEN)
    assert said(answer) == "Travaux ajoutés : Cuisine, 10/06/2024"


def test_deleting_a_property_names_what_goes_with_it(client: TestClient, flat: None) -> None:
    post(client, "/properties", {**FLAT, "name": "Studio"})
    questions = re.findall(r'data-confirm="([^"]*)"', page(client))
    assert (
        "Supprimer le bien « Appartement démo » ? "
        "Seront aussi supprimés : 2 lignes de frais d'achat, 1 ligne de travaux."
    ) in [unescape(question) for question in questions]
    assert "Supprimer le bien « Studio » ?" in [unescape(question) for question in questions]

    assert said(post(client, "/properties/1/delete")) == "Bien supprimé : Appartement démo"
    text = text_of(page(client))
    assert "Appartement démo" not in text and "Studio" in text
    assert client.get("/property-costs/1/edit").status_code == 404


# ---- refused -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("name", " ", "Nom requis"),
        ("country", "", "Pays requis"),
        ("country", "XX", "Pays inconnu"),
        ("use", "castle", "Valeur invalide ou manquante"),
        ("purchase_date", "01/01/2999", "La date d'achat ne peut pas être dans le futur"),
        ("price_eur", "0", "Doit être supérieur à 0"),
        ("price_eur", "", "Valeur invalide ou manquante"),
        ("share_pct", "0", "Doit être supérieur à 0"),
        ("share_pct", "101", "Entre 0 et 100 %"),
    ],
)
def test_an_invalid_property_is_refused(
    client: TestClient, field: str, value: str, message: str
) -> None:
    answer = post(client, "/properties", {**FLAT, field: value})
    assert answer.status_code == 422
    assert message in text_of(answer.text)
    assert f'id="{field}-error"' in answer.text
    assert "Aucun bien enregistré" in text_of(page(client))


def test_two_properties_cannot_have_the_same_name(client: TestClient, flat: None) -> None:
    answer = post(client, "/properties", FLAT)
    assert answer.status_code == 422
    assert "Un bien porte déjà ce nom" in text_of(answer.text)
    assert post(client, "/properties/1", FLAT).status_code == 303  # its own name


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("category", "kitchen", "Catégorie inconnue"),  # one of the Works
        ("cost_date", "01/01/2999", "La date ne peut pas être dans le futur"),
        ("amount_eur", "-5", "Doit être supérieur à 0"),
    ],
)
def test_an_invalid_cost_is_refused(
    client: TestClient, flat: None, field: str, value: str, message: str
) -> None:
    answer = post(client, "/properties/1/costs?kind=acquisition", {**NOTARY, field: value})
    assert answer.status_code == 422
    assert message in text_of(answer.text)
    assert breakdown(page(client))["Frais d'achat"][0] == "7 500,50 €"


def test_what_does_not_exist_is_not_found(client: TestClient, flat: None) -> None:
    for url in (
        "/properties/9/edit",
        "/properties/9/costs/new?kind=works",
        "/properties/1/costs/new?kind=garden",
        "/property-costs/9/edit",
    ):
        assert client.get(url).status_code == 404, url
