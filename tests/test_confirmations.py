"""What was done is said once (GitHub issue #69). The server leaves a sentence in a cookie, on
the answer to the change only; app.js shows it and forgets it."""

from datetime import date
from http.cookies import SimpleCookie
from urllib.parse import unquote

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Asset, Income
from app.web import DONE_COOKIE, LANGUAGE_COOKIE, PRIVATE_COOKIE
from tests.conftest import (
    ETF_SALE,
    EUR_ETF_LOT,
    MANUAL_FUND_LOT,
    MSFT_LOT_A,
)

ETF = EUR_ETF_LOT["name"]
SALES = "/sales?asset_id=1&envelope_id=1"
PEA = {"name": "PEA Démo", "envelope_type": "pea"}


def said(answer: httpx.Response) -> str | None:
    """The confirmation that this very answer leaves for the page."""
    for header in answer.headers.get_list("set-cookie"):
        cookie = SimpleCookie(header).get(DONE_COOKIE)
        if cookie:
            return unquote(cookie.value)
    return None


def post(client: TestClient, url: str, data: dict[str, str] | None = None) -> httpx.Response:
    return client.post(url, data=data, follow_redirects=False)


def delete(client: TestClient, url: str, page: str = "/") -> httpx.Response:
    return client.delete(url, headers={"HX-Request": "true", "HX-Current-URL": page})


def test_a_purchase_is_confirmed(client: TestClient) -> None:
    assert said(post(client, "/lots", EUR_ETF_LOT)) == f"Achat enregistré : {ETF}, 12/09/2023"
    changed = {**EUR_ETF_LOT, "trade_date": "13/09/2023"}
    assert said(post(client, "/lots/1", changed)) == f"Achat modifié : {ETF}, 13/09/2023"
    assert said(delete(client, "/lots/1")) == f"Achat supprimé : {ETF}, 13/09/2023"


def test_a_sale_is_confirmed(client: TestClient, etf_lot: int) -> None:
    assert said(post(client, SALES, ETF_SALE)) == f"Vente enregistrée : {ETF}, 10/01/2024"
    changed = {**ETF_SALE, "trade_date": "11/01/2024"}
    assert said(post(client, "/sales/2", changed)) == f"Vente modifiée : {ETF}, 11/01/2024"
    assert said(delete(client, "/sales/2", "/ventes")) == f"Vente supprimée : {ETF}, 11/01/2024"


def test_an_envelope_is_confirmed(client: TestClient) -> None:
    assert said(post(client, "/settings/envelopes", PEA)) == "Compte ajouté : PEA Démo"
    changed = {**PEA, "name": "PEA"}
    assert said(post(client, "/settings/envelopes/2", changed)) == "Compte modifié : PEA"
    assert said(post(client, "/settings/envelopes/2/delete")) == "Compte supprimé : PEA"


def test_a_manual_price_is_confirmed(client: TestClient) -> None:
    post(client, "/lots", MANUAL_FUND_LOT)
    answer = post(client, "/assets/1/price", {"price": "12,50"})
    assert said(answer) == "Prix mis à jour : Fonds de pension employeur"
    assert said(post(client, "/assets/1/price", {"price": "-1"})) is None


@pytest.fixture
def dividend(session: Session, etf_lot: int) -> Income:
    """A Reinvested dividend that paid for the only Lot."""
    row = Income(envelope_id=1, asset_id=1, lot_id=etf_lot, title="Dividende démo",
                 type="dividende_reinvesti", pay_date=date(2023, 9, 12), gross=802, withholding=0,
                 net=802, currency="EUR", source="demo")  # fmt: skip
    session.add(row)
    session.commit()
    return row


def test_an_income_and_the_quantity_of_its_lot_are_confirmed(
    client: TestClient, dividend: Income
) -> None:
    corrected = post(client, "/lots/1", {"quantity": "20"})
    assert said(corrected) == f"Achat modifié : {ETF}, 12/09/2023"
    assert said(post(client, "/lots/1", {"quantity": "0"})) is None
    assert said(delete(client, "/lots/1")) is None  # refused: it goes with its Income
    deleted = delete(client, f"/income/{dividend.id}", "/dividendes")
    assert said(deleted) == "Revenu supprimé : Dividende démo, 12/09/2023"


def test_a_deletion_that_leads_to_another_page_is_confirmed_there(
    client: TestClient, etf_lot: int
) -> None:
    answer = delete(client, "/lots/1", "/assets/1")
    assert answer.headers["HX-Redirect"] == "/"
    assert said(answer) == f"Achat supprimé : {ETF}, 12/09/2023"


def test_what_is_refused_is_not_confirmed(client: TestClient, etf_lot: int) -> None:
    post(client, SALES, ETF_SALE)
    refused = [
        post(client, "/lots", {**EUR_ETF_LOT, "quantity": "0"}),
        post(client, "/lots", {**EUR_ETF_LOT, "currency": "USD", "fx_rate": "1,1"}),
        post(client, "/lots/1", {**EUR_ETF_LOT, "quantity": "1"}),
        delete(client, "/lots/1"),  # partly sold
        post(client, SALES, {**ETF_SALE, "quantity": "500"}),
        post(client, "/sales/2", {**ETF_SALE, "quantity": "500"}),
        post(client, "/settings/envelopes", {**PEA, "name": ""}),
        post(client, "/settings/envelopes/1/delete"),
    ]
    assert [said(answer) for answer in refused] == [None] * len(refused)


def test_no_page_repeats_a_confirmation(client: TestClient) -> None:
    answer = post(client, "/lots", EUR_ETF_LOT)
    page = client.get(answer.headers["location"])
    assert said(page) is None
    assert "Achat enregistré" not in page.text  # only the script writes it: see app.js


def test_a_confirmation_is_the_same_in_private_mode_and_follows_the_language(
    client: TestClient,
) -> None:
    client.cookies.set(PRIVATE_COOKIE, "1")
    client.cookies.set(LANGUAGE_COOKIE, "en")
    answer = post(client, "/lots", {**MSFT_LOT_A, "language": "en", "unit_price": "400.00",
                                    "fees": "1.00", "fx_rate": "1.09"})  # fmt: skip
    assert said(answer) == "Purchase saved: Microsoft Corporation, 15/03/2024"


def test_any_name_can_be_confirmed(client: TestClient, session: Session) -> None:
    name = "L'Oréal ; « Démo », 100 % 株式"
    assert said(post(client, "/lots", {**EUR_ETF_LOT, "name": name})) == (
        f"Achat enregistré : {name}, 12/09/2023"
    )
    assert session.get(Asset, 1).name == name
