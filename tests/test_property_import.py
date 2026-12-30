"""The CSV file of the Properties, with their Acquisition costs and their Works: export, import,
template (GitHub issue #42)."""

import re
from html import unescape

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.web import PRIVATE_COOKIE
from tests.conftest import BASE_URL, Importer, text_of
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
    assert importer.run(text.replace(importer.example, "Appartement")) == 8


def test_paramètres_offers_the_import_and_the_export(client: TestClient) -> None:
    settings = unescape(client.get("/settings").text)
    for address in ("/import/properties", "/import/properties/template.csv"):
        assert f'href="{address}"' in settings
    assert 'href="/export/properties.csv"' in settings
    assert "0 bien" in settings


# ---- the Loans (GitHub issue #43) --------------------------------------------------

LOAN_HEADER = HEADER.rstrip("\n") + ",loan,months,rate_pct,repayment_type,effect\n"
LOAN_ROW = "Appartement,loan,2024-03-01,,1200,,,,,,Prêt,12,0,constant_capital,\n"
RATE_ROW = "Appartement,rate_change,2024-06-01,,,,,,,,Prêt,,3.5,,\n"
EARLY_ROW = "Appartement,early_repayment,2024-05-01,,500,,,,,,Prêt,,,,shorter_term\n"
LOAN_FILE = LOAN_HEADER + FLAT_ROW.replace("\n", ",,,,,\n") + LOAN_ROW + RATE_ROW + EARLY_ROW


def test_loans_are_imported_with_their_changes_in_any_order(
    importer: Importer, client: TestClient
) -> None:
    header, *rows = LOAN_FILE.splitlines(keepends=True)
    assert importer.run(header + "".join(reversed(rows))) == 4
    text = text_of(page(client))
    assert "Prêt Capital constant" in text
    assert "Remboursement anticipé 01/05/2024 · Une durée plus courte 500,00 €" in text
    assert importer.run(LOAN_FILE) == 0
    assert importer.counts(importer.preview(LOAN_FILE))["Déjà présentes"] == 4


def test_the_export_gives_the_loans_back(
    client: TestClient,
    importer: Importer,
    empty: FastAPI,  # noqa: F811
) -> None:
    importer.run(LOAN_FILE)
    exported = client.get("/export/properties.csv").text
    with TestClient(empty, base_url=BASE_URL) as other:
        assert Importer(other, "properties").run(exported) == 4
        assert data_of(other.get("/export/properties.csv").text) == data_of(exported)


@pytest.mark.parametrize(
    ("row", "reason"),
    [
        (LOAN_ROW, "Ce prêt est déjà sur la ligne 3"),
        (LOAN_ROW.replace("Prêt", ""), "loan : Nom requis"),
        (LOAN_ROW.replace("Prêt,12", "B,0"), "months : Un nombre entier de mois"),
        (LOAN_ROW.replace("Appartement", "X"), "Bien inconnu : « X »"),
        (RATE_ROW.replace("Prêt", "B"), "Prêt inconnu : « B »"),
        (RATE_ROW.replace("3.5", "4"), "Un changement de taux existe déjà à cette date"),
        (RATE_ROW.replace("2024-06", "2024-03"), "Entre le début du prêt"),
        (EARLY_ROW.replace("500", "501"), "Dépasse le capital restant dû à cette date"),
        (EARLY_ROW.replace("shorter_term", "gift"), "effect : Valeur invalide"),
    ],
)
def test_a_refused_row_of_a_loan_says_why(importer: Importer, row: str, reason: str) -> None:
    refused = importer.refused(importer.preview(LOAN_FILE + row))
    assert refused.keys() == {6}
    assert reason in refused[6]


def test_a_known_loan_with_other_values_keeps_its_own(
    importer: Importer, client: TestClient
) -> None:
    importer.run(LOAN_FILE)
    text = LOAN_FILE.replace(",1200,", ",2400,") + RATE_ROW.replace("2024-06-01", "2024-07-01")
    refused = importer.refused(importer.preview(text))
    assert "avec d'autres valeurs" in refused[3]
    assert "La ligne de ce prêt est refusée" in refused[6]  # it was meant for another schedule
    assert importer.run(text) == 0


def test_an_identical_early_repayment_is_flagged(importer: Importer) -> None:
    text = (LOAN_FILE + EARLY_ROW).replace(",500,", ",50,")
    assert importer.preview(text).count("Identique à une autre ligne du fichier") == 1
    assert importer.run(text) == 5


# ---- the main home in the Dutch Tax report (GitHub issue #44) --------------------------

WOZ_ROW = "Appartement,woz_value,2025-01-01,,310000,,,,,\n"


def test_the_export_gives_back_what_the_dutch_report_needs(
    client: TestClient,
    empty: FastAPI,  # noqa: F811
) -> None:
    post(client, "/properties", {**FLAT, "main_home_since": "15/04/2024"})
    post(client, "/properties/1/woz-values", {"year": "2025", "amount_eur": "310000"})
    loan = {"name": "Ancien", "amount_eur": "1000", "start_date": "01/03/2024", "months": "120",
            "rate_pct": "3", "repayment_type": "interest_only"}  # fmt: skip
    for name, answer in (("Ancien", "yes"), ("Privé", "no"), ("Autre", "")):
        post(client, "/properties/1/loans", {**loan, "name": name, "interest_deductible": answer})
    post(client, "/loans/1/interests", {"year": "2025", "amount_eur": "30.5"})
    text = client.get("/export/properties.csv").text
    rows = data_of(text)
    assert [r["interest_deductible"] for r in rows if r["type"] == "loan"] == ["yes", "no", ""]
    yearly = ("woz_value", "loan_interest")
    assert [(r["type"], r["date"]) for r in rows if r["type"] in yearly] == [
        ("woz_value", "2025-01-01"),
        ("loan_interest", "2025-12-31"),
    ]  # fmt: skip
    with TestClient(empty, base_url=BASE_URL) as other:
        importer = Importer(other, "properties")
        assert importer.run(text) == 6
        assert data_of(other.get("/export/properties.csv").text) == rows
        assert importer.counts(importer.preview(text))["Déjà présentes"] == 6


def test_an_older_file_is_still_known_once_completed(
    importer: Importer, client: TestClient
) -> None:
    """Its notary cost does not say which deed it paid for, and it has no registration date."""
    assert importer.run(FILE) == 3
    post(client, "/property-costs/1", {**NOTARY, "category": "notary_purchase_deed"})
    post(client, "/properties/1", {**FLAT, "name": "Appartement", "address": "",
                                   "main_home_since": "15/04/2024"})  # fmt: skip
    assert importer.counts(importer.preview(FILE))["Déjà présentes"] == 3
    assert importer.run(FILE) == 0


@pytest.mark.parametrize(
    ("row", "reason"),
    [
        (WOZ_ROW, "Cette année est déjà sur la ligne 3"),
        (WOZ_ROW.replace("01-01", "06-01"), "Une valeur WOZ est celle d'un 1er janvier"),
        (WOZ_ROW.replace("2025", "2099"), "date : L'année ne peut pas être dans le futur"),
        (WOZ_ROW.replace("Appartement", "Maison"), "Bien inconnu : « Maison »"),
        (WOZ_ROW.replace("woz_value", "loan_interest"), "Prêt inconnu : « »"),
    ],
)
def test_a_refused_yearly_amount_says_why(importer: Importer, row: str, reason: str) -> None:
    preview = importer.preview(HEADER + FLAT_ROW + WOZ_ROW + row)
    (refused,) = importer.refused(preview).values()
    assert re.sub(r"\s+", " ", refused) == reason


def test_another_woz_value_for_a_known_year_is_refused(importer: Importer) -> None:
    importer.run(HEADER + FLAT_ROW + WOZ_ROW)
    preview = importer.preview(HEADER + FLAT_ROW + WOZ_ROW.replace("310000", "320000"))
    assert importer.counts(preview) == {"Nouvelles lignes": 0, "Refusées": 1, "Déjà présentes": 1}


def test_the_interest_of_a_loan_that_differs_is_refused(importer: Importer) -> None:
    importer.run(LOAN_FILE)
    interest = "Appartement,loan_interest,2024-12-31,,30,,,,,,Prêt,,,,\n"
    assert importer.refused(importer.preview(LOAN_FILE + interest)) == {}
    refused = importer.refused(importer.preview(LOAN_FILE.replace(",1200,", ",2400,") + interest))
    assert "La ligne de ce prêt est refusée" in refused[6]
