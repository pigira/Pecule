"""The CSV file of the Properties, with their Acquisition costs and their Works: export, import,
template (GitHub issue #42)."""

from html import unescape

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.web import PRIVATE_COOKIE
from tests.conftest import BASE_URL, Importer
from tests.test_confirmations import post
from tests.test_properties import FLAT, KITCHEN, NOTARY, breakdown, page
from tests.test_round_trip import data_of, empty  # noqa: F401  (a fixture)

HEADER = "name,type,date,category,amount_eur,note,country,use,share_pct,address\n"
FLAT_ROW = "Appartement,purchase,2024-03-01,,300000,,NL,main_home,50,\n"
NOTARY_ROW = "Appartement,acquisition,2024-03-02,notary,1500.5,Acte,,,,\n"
KITCHEN_ROW = "Appartement,works,2024-06-10,kitchen,12000,,,,,\n"
FILE = HEADER + FLAT_ROW + NOTARY_ROW + KITCHEN_ROW


@pytest.fixture
def importer(client: TestClient) -> Importer:
    return Importer(client, "properties")


def total(client: TestClient) -> str:
    return breakdown(page(client))["Coût total"][0]


def test_a_property_is_imported_with_its_costs(importer: Importer, client: TestClient) -> None:
    preview = importer.preview(FILE)
    assert importer.counts(preview) == {"Nouvelles lignes": 3, "Refusées": 0, "Déjà présentes": 0}
    assert "Aucun bien enregistré" in page(client)  # nothing is written yet
    assert importer.run(FILE) == 3
    assert breakdown(page(client)) == {
        "Prix d'achat": ["300 000,00 €", "150 000,00 €"],
        "Frais d'achat": ["1 500,50 €", "750,25 €"],
        "Travaux": ["12 000,00 €", "6 000,00 €"],
        "Coût total": ["313 500,50 €", "156 750,25 €"],
    }


def test_the_order_of_the_rows_does_not_matter(importer: Importer, client: TestClient) -> None:
    assert importer.run(HEADER + KITCHEN_ROW + FLAT_ROW) == 2
    assert total(client) == "312 000,00 €"


def test_the_same_file_twice_adds_nothing(importer: Importer, client: TestClient) -> None:
    importer.run(FILE)
    assert importer.counts(importer.preview(FILE))["Déjà présentes"] == 3
    assert importer.run(FILE) == 0
    later = "Appartement,works,2025-01-10,outdoor,800,,,,,\n"
    assert importer.run(FILE + later) == 1  # a longer file only adds what is missing
    assert total(client) == "314 300,50 €"


def test_identical_rows_are_counted_and_flagged(importer: Importer, client: TestClient) -> None:
    """As for the transactions: two identical rows may be two real expenses."""
    twice = FILE + KITCHEN_ROW
    assert importer.preview(twice).count("Identique à une autre ligne du fichier") == 1
    assert importer.run(twice) == 4
    assert importer.run(twice) == 0
    assert total(client) == "325 500,50 €"


def test_a_line_break_in_a_cell_becomes_a_space(importer: Importer, client: TestClient) -> None:
    """The browser posts it back as two characters: the same file would no longer be known."""
    text = HEADER + FLAT_ROW + KITCHEN_ROW.replace(",12000,", ',12000,"Plan\nde travail"')
    text = text.replace("Appartement", '"Appartement\nA"')
    assert importer.run(text) == 2
    assert "Plan de travail" in page(client)
    assert importer.counts(importer.preview(text))["Déjà présentes"] == 2


def test_a_text_cut_after_a_space_is_known_again(importer: Importer, client: TestClient) -> None:
    text = HEADER + FLAT_ROW + KITCHEN_ROW.replace(",12000,", f",12000,{'x' * 199} yz")
    text = text.replace("Appartement", "n" * 99 + " zz")
    assert importer.run(text) == 2
    assert importer.run(client.get("/export/properties.csv").text) == 0


def test_a_file_saved_by_a_french_excel(importer: Importer, client: TestClient) -> None:
    text = (
        "name;type;date;category;amount_eur;country;use;share_pct\n"
        "Maison;purchase;01/03/2024;;200000,50;fr;second_home;\n"
    )
    assert importer.run(text) == 1
    assert total(client) == "200 000,50 €"


@pytest.mark.parametrize(
    ("row", "reason"),
    [
        (",purchase,2024-01-01,,1,,NL,rental,,", "name : Nom requis"),
        ("X,purchase,2024-01-01,,1,,,rental,,", "country : Pays requis"),
        ("X,purchase,2999-01-01,,1,,NL,rental,,", "date : La date d'achat ne peut pas être"),
        ("X,purchase,2024-01-01,,0,,NL,rental,,", "amount_eur : Doit être supérieur à 0"),
        ("X,purchase,2024-01-01,,1,,NL,rental,150,", "share_pct : Entre 0 et 100 %"),
        ("X,gift,2024-01-01,,1,,NL,rental,,", "Type inconnu : « gift »"),
        ("X,works,2024-01-01,kitchen,1,,,,,", "Bien inconnu : « X »"),
        ("Appartement,works,2024-01-01,notary,1,,,,,", "category : Catégorie inconnue"),
        ("Appartement,works,,kitchen,1,,,,,", "date : "),
        ("Appartement,purchase,2024-03-01,,5,,NL,rental,,", "Ce nom est déjà sur la ligne 2"),
    ],
)
def test_a_refused_row_says_why_with_its_line(importer: Importer, row: str, reason: str) -> None:
    text = HEADER + FLAT_ROW + row + "\n"
    refused = importer.refused(importer.preview(text))
    assert refused.keys() == {3}
    assert reason in refused[3]
    assert importer.run(text) == 1


def test_a_known_name_with_other_values_is_refused(importer: Importer, client: TestClient) -> None:
    """The stored Property stays as it is, and still receives the rows it lacks."""
    importer.run(HEADER + FLAT_ROW)
    text = HEADER + FLAT_ROW.replace("300000", "310000") + NOTARY_ROW
    assert (
        "Un bien porte déjà ce nom, avec d'autres valeurs"
        in (importer.refused(importer.preview(text))[2])
    )
    assert importer.run(text) == 1
    assert total(client) == "301 500,50 €"


def test_the_costs_of_a_refused_property_are_refused(importer: Importer) -> None:
    text = HEADER + FLAT_ROW.replace("NL", "") + NOTARY_ROW
    assert importer.refused(importer.preview(text)).keys() == {2, 3}


def test_private_mode_hides_the_amounts_of_the_preview(
    importer: Importer, client: TestClient
) -> None:
    client.cookies.set(PRIVATE_COOKIE, "1")
    preview = importer.preview(FILE).split('<dl class="facts">')[1]
    assert "€" not in preview and "•••" in preview


def test_the_export_rebuilds_everything_in_an_empty_database(
    client: TestClient,
    empty: FastAPI,  # noqa: F811
) -> None:
    post(client, "/properties", {**FLAT, "name": 'Maison, "démo"'})
    post(client, "/properties/1/costs?kind=acquisition", NOTARY)
    for _ in range(2):
        post(client, "/properties/1/costs?kind=works", KITCHEN)
    post(client, "/properties", {**FLAT, "name": "Studio", "share_pct": "", "address": ""})
    answer = client.get("/export/properties.csv")
    assert 'filename="biens-' in answer.headers["content-disposition"]
    with TestClient(empty, base_url=BASE_URL) as other:
        importer = Importer(other, "properties")
        assert importer.run(answer.text) == 5
        assert data_of(other.get("/export/properties.csv").text) == data_of(answer.text)
        assert breakdown(page(other)) == breakdown(page(client))


def test_the_template_is_not_imported_until_filled_in(
    importer: Importer, client: TestClient
) -> None:
    text = importer.template()
    preview = importer.preview(text)
    assert importer.counts(preview)["Nouvelles lignes"] == 0
    assert set(importer.refused(preview).values()) == {"Ligne d'exemple du modèle"}
    assert importer.run(text) == 0
    assert importer.run(text.replace(importer.example, "Appartement")) == 3


def test_paramètres_offers_the_import_and_the_export(client: TestClient) -> None:
    settings = unescape(client.get("/settings").text)
    for address in ("/import/properties", "/import/properties/template.csv"):
        assert f'href="{address}"' in settings
    assert 'href="/export/properties.csv"' in settings
    assert "0 bien" in settings
