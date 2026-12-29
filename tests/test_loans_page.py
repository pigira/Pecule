"""The Loans on the "Immobilier" page (GitHub issue #43). The schedule itself: test_loans.py."""

import json
import re
from collections.abc import Iterator
from datetime import date
from html import unescape

import pytest
from fastapi.testclient import TestClient

from app.formatting import HIDDEN
from app.timeutil import freeze_today
from app.web import PRIVATE_COOKIE
from tests.conftest import text_of
from tests.test_confirmations import post, said
from tests.test_properties import FLAT, page

# 1 % a month: 412, 408 and 404 € on 15/02, 15/03 and 15/04.
SMALL = {
    "name": "Prêt démo",
    "amount_eur": "1 200",
    "start_date": "15/01/2026",
    "months": "3",
    "rate_pct": "12",
    "repayment_type": "constant_capital",
}
RATE = {"change_date": "15/03/2026", "rate_pct": "24"}
EARLY = {"change_date": "15/02/2026", "amount_eur": "400", "effect": "lower_instalment"}


@pytest.fixture
def flat(client: TestClient) -> Iterator[None]:
    """300,000 €, half of it owned, seen on 20/03/2026: two instalments of SMALL are paid."""
    post(client, "/properties", FLAT)
    freeze_today(date(2026, 3, 20))
    yield
    freeze_today(None)


@pytest.fixture
def small(client: TestClient, flat: None) -> None:
    assert post(client, "/properties/1/loans", SMALL).status_code == 303


def table(markup: str, name: str) -> dict[str, list[str]]:
    """The amounts of each line, for the whole Property then for the share."""
    found = markup.split(f'class="cost-table {name}"')[1].split("</table>")[0]
    rows = re.findall(r"<tr[^>]*>\s*<th scope=\"row\">(.*?)</th>(.*?)</tr>", found, flags=re.S)
    return {
        text_of(label): [text_of(cell) for cell in re.findall(r"<td[^>]*>(.*?)</td>", cells, re.S)]
        for label, cells in rows
    }


def schedule(markup: str) -> list[list[str]]:
    body = markup.split("loan-schedule")[1].split("<tbody>")[1].split("</tbody>")[0]
    return [
        [text_of(cell) for cell in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row, re.S)]
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S)
    ]


def chart(markup: str) -> dict:
    return json.loads(re.search(r'x-ref="data">(.*?)</script>', markup, re.S)[1])


# ---- the figures -------------------------------------------------------------------


def test_what_has_been_repaid_for_the_whole_and_for_the_share(
    client: TestClient, small: None
) -> None:
    assert table(page(client), "loans-table") == {
        "Capital restant dû": ["400,00 €", "200,00 €"],
        "Capital remboursé": ["800,00 €", "400,00 €"],
        "Intérêts payés": ["20,00 €", "10,00 €"],
        "Prochaine échéance le 15/04/2026": ["404,00 €", "202,00 €"],
    }


def test_out_of_pocket_leaves_the_interest_beside(client: TestClient, small: None) -> None:
    assert table(page(client), "pocket-table") == {
        "Coût total": ["300 000,00 €", "150 000,00 €"],
        "Argent emprunté": ["−1 200,00 €", "−600,00 €"],
        "Capital remboursé": ["+800,00 €", "+400,00 €"],
        "Mis de votre poche": ["299 600,00 €", "149 800,00 €"],
        "Intérêts payés, en plus": ["20,00 €", "10,00 €"],
    }
    assert "Ce montant est négatif" not in text_of(page(client))


def test_two_loans_add_up(client: TestClient, small: None) -> None:
    other = {**SMALL, "name": "Second", "start_date": "01/03/2026", "rate_pct": "0"}
    post(client, "/properties/1/loans", {**other, "repayment_type": "interest_only"})
    figures = table(page(client), "loans-table")
    assert figures["Capital restant dû"][0] == "1 600,00 €"
    assert figures["Capital remboursé"][0] == "800,00 €"
    assert figures["Intérêts payés"][0] == "20,00 €"
    # The next instalment of the second one is of 0 €: only interest, at 0 %.
    assert figures["Prochaine échéance de chaque prêt, du 01/04/2026 au 15/04/2026"][0] == (
        "404,00 €"
    )
    assert table(page(client), "pocket-table")["Mis de votre poche"][0] == "298 400,00 €"


def test_a_loan_larger_than_the_total_cost_is_explained(client: TestClient, flat: None) -> None:
    loan = {**SMALL, "amount_eur": "330 000", "rate_pct": "0", "months": "330"}
    assert post(client, "/properties/1/loans", loan).status_code == 303
    markup = page(client)
    assert table(markup, "pocket-table")["Mis de votre poche"] == ["−28 000,00 €", "−14 000,00 €"]
    assert "Ce montant est négatif : vous devez encore 28 000,00 € de plus" in text_of(markup)


def test_the_chart_and_its_figures_say_the_same(client: TestClient, small: None) -> None:
    markup = page(client)
    data = chart(markup)
    assert [amount for _day, amount in data["points"]] == [1200, 800, 400, 400, 0]  # with today
    assert data["share_ratio"] == 0.5
    assert data["today"] == data["points"][3][0]
    figures = markup.split("Capital restant dû à la fin de chaque année")[1].split("</table>")[0]
    assert "15/01/2026 1 200,00 € 600,00 € 15/04/2026 0,00 € 0,00 €" in text_of(figures)
    assert "400,00 € aujourd'hui, zéro à la fin" in unescape(markup).replace("\u00a0", " ")


def test_a_repaid_loan_has_no_next_instalment(client: TestClient, small: None) -> None:
    freeze_today(date(2026, 4, 15))  # the last one is paid today
    markup = page(client)
    assert "Remboursé depuis le 15/04/2026" in text_of(markup)
    assert table(markup, "loans-table")["Prochaine échéance"][0] == "0,00 €"
    assert table(markup, "loans-table")["Intérêts payés"][0] == "24,00 €"


def test_a_property_owned_in_full_shows_its_loans_once(client: TestClient, small: None) -> None:
    post(client, "/properties/1", {**FLAT, "share_pct": "100"})
    markup = page(client)
    assert table(markup, "loans-table")["Capital restant dû"] == ["400,00 €"]
    assert table(markup, "pocket-table")["Mis de votre poche"] == ["299 600,00 €"]


def test_the_full_schedule_with_its_changes(client: TestClient, small: None) -> None:
    post(client, "/loans/1/changes?kind=early_repayment", EARLY)
    post(client, "/loans/1/changes?kind=rate_change", RATE)
    assert schedule(page(client)) == [
        ["15/02/2026", "412,00 €", "12,00 €", "400,00 €", "800,00 €"],
        ["15/02/2026 Remboursement anticipé", "400,00 €", "0,00 €", "400,00 €", "400,00 €"],
        ["15/03/2026", "204,00 €", "4,00 €", "200,00 €", "200,00 €"],
        ["15/04/2026", "204,00 €", "4,00 €", "200,00 €", "0,00 €"],
    ]
    assert "taux actuel : 24 %" in text_of(page(client))


def test_without_any_loan_nothing_is_worked_out(client: TestClient, flat: None) -> None:
    text = text_of(page(client))
    assert "Aucun prêt pour l'instant." in text
    assert "Mis de votre poche" not in text and "Capital restant dû" not in text


def test_private_mode_hides_the_amounts_of_the_loans(client: TestClient, small: None) -> None:
    post(client, "/loans/1/changes?kind=early_repayment", EARLY)
    post(client, "/properties/1/loans", {**SMALL, "name": "Grand", "amount_eur": "900000"})
    client.cookies.set(PRIVATE_COOKIE, "1")
    markup = page(client)
    seen = re.sub(r"<script.*?</script>", "", unescape(markup), flags=re.S)
    assert "€" not in seen  # the attributes too
    assert table(markup, "loans-table")["Capital restant dû"] == [HIDDEN, HIDDEN]
    assert "12 %" in text_of(markup)


def test_a_loan_changes_nothing_on_the_dashboard(client: TestClient, demo_portfolio: None) -> None:
    post(client, "/properties", FLAT)
    before = client.get("/").text
    post(client, "/properties/1/loans", SMALL)
    assert client.get("/").text == before


# ---- adding, editing, deleting -----------------------------------------------------


def test_the_form_explains_each_repayment_type(client: TestClient, flat: None) -> None:
    form = client.get("/properties/1/loans/new").text
    text = text_of(form)
    for name in (
        "Mensualités constantes annuïteit",
        "Capital constant lineair",
        "In fine aflossingsvrij",
    ):
        assert name in text
    assert re.search(r'value="constant_instalment" checked', form)


def test_a_loan_is_added_edited_and_deleted(client: TestClient, flat: None) -> None:
    answer = post(client, "/properties/1/loans", SMALL)
    assert said(answer) == "Prêt ajouté : Prêt démo"
    assert answer.headers["location"] == "/immobilier#loan-1"

    form = unescape(client.get("/loans/1/edit").text)
    for value in ('value="Prêt démo"', 'value="1200"', 'value="3"', 'value="12"', '"15/01/2026"'):
        assert value in form
    assert re.search(r'value="constant_capital" checked', form)
    answer = post(client, "/loans/1", {**SMALL, "amount_eur": "2400"})
    assert said(answer) == "Prêt modifié : Prêt démo"
    assert table(page(client), "loans-table")["Capital restant dû"][0] == "800,00 €"

    answer = post(client, "/loans/1/delete")
    assert said(answer) == "Prêt supprimé : Prêt démo"
    assert answer.headers["location"] == "/immobilier#loans-1"
    assert "Aucun prêt pour l'instant." in text_of(page(client))


@pytest.mark.parametrize(
    ("kind", "values", "name"),
    [("rate_change", RATE, "Changement de taux"), ("early_repayment", EARLY, "Remboursement")],
)
def test_a_change_is_added_edited_and_deleted(
    client: TestClient, small: None, kind: str, values: dict[str, str], name: str
) -> None:
    answer = post(client, f"/loans/1/changes?kind={kind}", values)
    assert said(answer).startswith(name) and "ajouté : Prêt démo" in said(answer)
    assert answer.headers["location"] == "/immobilier#loan-1"
    assert f'"{values["change_date"]}"' in unescape(client.get("/loan-changes/1/edit").text)
    answer = post(client, "/loan-changes/1", {**values, "change_date": "16/03/2026"})
    assert "modifié : Prêt démo, 16/03/2026" in said(answer)
    answer = post(client, "/loan-changes/1/delete")
    assert "supprimé : Prêt démo, 16/03/2026" in said(answer)
    assert client.get("/loan-changes/1/edit").status_code == 404


def test_deleting_a_property_names_its_loans_and_deletes_them(
    client: TestClient, small: None
) -> None:
    post(client, "/loans/1/changes?kind=rate_change", RATE)
    questions = unescape(" ".join(re.findall(r'data-confirm="([^"]*)"', page(client))))
    assert "Seront aussi supprimés : 1 prêt." in questions
    assert "Supprimer le prêt « Prêt démo » ? Ses changements de taux" in questions
    assert post(client, "/properties/1/delete").status_code == 303
    assert client.get("/loans/1/edit").status_code == 404
    assert client.get("/loan-changes/1/edit").status_code == 404


def test_an_interest_only_loan_offers_no_choice_after_a_repayment(
    client: TestClient, flat: None
) -> None:
    post(client, "/properties/1/loans", {**SMALL, "repayment_type": "interest_only"})
    form = client.get("/loans/1/changes/new?kind=early_repayment").text
    assert 'name="effect"' not in form and "Ce prêt est in fine" in form
    without = {name: value for name, value in EARLY.items() if name != "effect"}
    assert post(client, "/loans/1/changes?kind=early_repayment", without).status_code == 303


# ---- refused -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("name", " ", "Nom requis"),
        ("amount_eur", "0,001", "Doit être supérieur à 0"),
        ("start_date", "01/01/2999", "La date ne peut pas être dans le futur"),
        ("months", "0", "Un nombre entier de mois, de 1 à 600"),
        ("months", "12,5", "Un nombre entier de mois, de 1 à 600"),
        ("months", "601", "Un nombre entier de mois, de 1 à 600"),
        ("months", "", "Valeur invalide ou manquante"),
        ("rate_pct", "-1", "Entre 0 et 100 %"),
        ("rate_pct", "", "Valeur invalide ou manquante"),
        ("repayment_type", "never", "Valeur invalide ou manquante"),
    ],
)
def test_an_invalid_loan_is_refused(
    client: TestClient, flat: None, field: str, value: str, message: str
) -> None:
    answer = post(client, "/properties/1/loans", {**SMALL, field: value})
    assert answer.status_code == 422
    assert message in text_of(answer.text)
    assert f'id="{field}-error"' in answer.text
    assert "Aucun prêt" in text_of(page(client))


@pytest.mark.parametrize(
    ("kind", "values", "field", "message"),
    [
        ("rate_change", {**RATE, "rate_pct": ""}, "rate_pct", "Valeur invalide ou manquante"),
        ("rate_change", {**RATE, "rate_pct": "101"}, "rate_pct", "Entre 0 et 100 %"),
        (
            "rate_change",
            {**RATE, "change_date": "15/01/2026"},
            "change_date",
            "Entre le début du prêt (15/01/2026) et sa fin (15/04/2026), non compris",
        ),
        ("early_repayment", {**EARLY, "amount_eur": ""}, "amount_eur", "Valeur invalide"),
        ("early_repayment", {**EARLY, "effect": "none"}, "effect", "Valeur invalide"),
        (
            "early_repayment",
            {**EARLY, "amount_eur": "800,01"},
            "amount_eur",
            "Dépasse le capital restant dû à cette date (800,00 €)",
        ),
    ],
)
def test_an_invalid_change_is_refused(
    client: TestClient, small: None, kind: str, values: dict[str, str], field: str, message: str
) -> None:
    answer = post(client, f"/loans/1/changes?kind={kind}", values)
    assert answer.status_code == 422
    assert message in text_of(answer.text)
    assert f'id="{field}-error"' in answer.text


def test_two_changes_of_rate_cannot_have_the_same_date(client: TestClient, small: None) -> None:
    post(client, "/loans/1/changes?kind=rate_change", RATE)
    answer = post(client, "/loans/1/changes?kind=rate_change", {**RATE, "rate_pct": "5"})
    assert "Un changement de taux existe déjà à cette date" in text_of(answer.text)
    assert post(client, "/loan-changes/1", {**RATE, "rate_pct": "5"}).status_code == 303  # itself


def test_a_recorded_change_must_stay_possible(client: TestClient, small: None) -> None:
    late = {**EARLY, "change_date": "15/03/2026"}  # all of the 400 € left then
    post(client, "/loans/1/changes?kind=early_repayment", late)
    impossible = "Le remboursement anticipé du 15/03/2026 ne serait plus possible"
    for url, values in (
        ("/loans/1/changes?kind=early_repayment", EARLY),
        ("/loans/1", {**SMALL, "amount_eur": "900"}),
        ("/loans/1", {**SMALL, "months": "2"}),
    ):
        answer = post(client, url, values)
        assert answer.status_code == 422, url
        assert impossible in text_of(answer.text)
    assert table(page(client), "loans-table")["Capital remboursé"][0] == "1 200,00 €"


def test_two_loans_of_a_property_cannot_have_the_same_name(client: TestClient, small: None) -> None:
    answer = post(client, "/properties/1/loans", SMALL)
    assert "Un prêt de ce bien porte déjà ce nom" in text_of(answer.text)
    assert post(client, "/loans/1", SMALL).status_code == 303  # its own name
    post(client, "/properties", {**FLAT, "name": "Studio"})
    assert post(client, "/properties/2/loans", SMALL).status_code == 303  # another Property


def test_what_does_not_exist_is_not_found(client: TestClient, small: None) -> None:
    for url in (
        "/properties/9/loans/new",
        "/loans/9/edit",
        "/loans/9/changes/new?kind=rate_change",
        "/loans/1/changes/new?kind=gift",
        "/loan-changes/9/edit",
    ):
        assert client.get(url).status_code == 404, url


def test_deleting_a_change_must_leave_the_later_ones_possible(
    client: TestClient, small: None
) -> None:
    """At 24 %, 612.09 € are left on 15/04; without the change of rate, 600.76 €."""
    terms = {"repayment_type": "constant_instalment", "months": "6", "rate_pct": "1"}
    post(client, "/loans/1", {**SMALL, **terms})
    post(client, "/loans/1/changes?kind=rate_change", {**RATE, "change_date": "15/02/2026"})
    late = {**EARLY, "change_date": "15/04/2026", "amount_eur": "612,09"}
    assert post(client, "/loans/1/changes?kind=early_repayment", late).status_code == 303

    answer = post(client, "/loan-changes/1/delete")
    assert said(answer) == (
        "Rien n'a été supprimé. Le remboursement anticipé du 15/04/2026 ne serait plus possible."
    )
    assert client.get("/loan-changes/1/edit").status_code == 200
    for change in (2, 1):  # the last one first
        assert "supprimé : Prêt démo" in said(post(client, f"/loan-changes/{change}/delete"))
