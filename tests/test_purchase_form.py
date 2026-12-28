"""The purchase form asks for the Asset first, then only for the purchase (GitHub issue #69).
What is shown at first is decided here; app.js then moves from one step to the other."""

import json
import re
from html import unescape

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Asset, Envelope
from tests.conftest import (
    DEFAULT_ENVELOPE_ID,
    EUR_ETF_LOT,
    FULL_ETF_SALE,
    GBX_ETF_LOT,
    MANUAL_FUND_LOT,
    MSFT_LOT_A,
    add_lot,
    sell,
)

ETF_LINE = "iShares Core MSCI World UCITS ETF USD (Acc) · IWDA.AS · AMS · EUR"


def state_of(page: str) -> dict:
    """What the form starts with."""
    return json.loads(unescape(re.search(r"x-data='lotForm\((.*?)\)'", page)[1]))


def is_shown(page: str, element_id: str) -> bool:
    """`element_id` is there, and not hidden, before any click."""
    tag = re.search(rf'<\w+[^>]*? id="{element_id}"[^>]*>', page)
    return tag is not None and not re.search(r"\shidden[\s>]", tag[0])


def parts(page: str) -> list[str]:
    ids = ("asset-search", "asset-line", "asset-fields", "purchase")
    return [name for name in ids if is_shown(page, name)]


def test_without_any_known_asset_the_form_starts_with_the_fields(client: TestClient) -> None:
    assert parts(client.get("/lots/new").text) == ["asset-fields", "purchase"]


def test_from_the_sidebar_the_form_starts_with_the_choice_of_an_asset(
    client: TestClient, etf_lot: int
) -> None:
    page = client.get("/lots/new").text
    assert "Quel actif ?" in page
    assert parts(page) == ["asset-search"]


def test_the_assets_held_come_first_then_those_sold(
    client: TestClient, session: Session, settings: Settings
) -> None:
    sold = add_lot(session, settings, EUR_ETF_LOT)
    for values in (MSFT_LOT_A, MANUAL_FUND_LOT, GBX_ETF_LOT):
        add_lot(session, settings, values)
    sell(session, sold, FULL_ETF_SALE)
    known = state_of(client.get("/lots/new").text)["knownAssets"]
    assert [(asset["name"][:9], asset["ticker"], asset["is_held"]) for asset in known] == [
        ("Fonds de ", "", True),
        ("iShares C", "SWDA.L", True),
        ("Microsoft", "MSFT", True),
        ("iShares C", "IWDA.AS", False),
    ]


def test_a_known_asset_takes_one_line(client: TestClient, etf_lot: int) -> None:
    page = client.get("/lots/new?asset_id=1").text
    assert parts(page) == ["asset-line", "purchase"]
    assert ETF_LINE in page
    assert "Changer</button>" in page and "Modifier les infos" in page
    assert state_of(page)["focus"] == "quantity"


def test_a_line_leaves_out_what_the_asset_has_not(client: TestClient) -> None:
    client.post("/lots", data=MANUAL_FUND_LOT)
    assert "Fonds de pension employeur · EUR<" in client.get("/lots/new?asset_id=1").text


def test_editing_a_lot_shows_the_same_line_without_change(client: TestClient, etf_lot: int) -> None:
    page = client.get("/lots/1/edit").text
    assert parts(page) == ["asset-line", "purchase"]
    assert ETF_LINE in page
    assert "Changer</button>" not in page and "Modifier les infos" in page


def test_an_unknown_asset_is_ignored(client: TestClient, etf_lot: int) -> None:
    assert parts(client.get("/lots/new?asset_id=99").text) == ["asset-search"]


# ---- a refused form ----------------------------------------------------------------


def refused(client: TestClient, url: str = "/lots", **changes: str) -> str:
    answer = client.post(url, data={**EUR_ETF_LOT, **changes})
    assert answer.status_code == 422
    return answer.text


def test_a_refused_purchase_of_a_known_asset_keeps_its_line(
    client: TestClient, etf_lot: int
) -> None:
    page = refused(client, asset_known="1", quantity="abc", unit_price="81,5")
    assert parts(page) == ["asset-line", "purchase"]
    assert (state_of(page)["quantity"], state_of(page)["unitPrice"]) == ("abc", "81,5")


def test_an_error_on_a_hidden_field_opens_the_fields(client: TestClient, etf_lot: int) -> None:
    for wrong in ({"name": ""}, {"ticker": ""}, {"ongoing_charges_pct": "abc"},
                  {"currency": "USD", "fx_rate": "1,1"}):  # fmt: skip
        page = refused(client, asset_known="1", **wrong)
        assert parts(page) == ["asset-line", "asset-fields", "purchase"], wrong
    page = refused(client, "/lots/1", name="")
    assert parts(page) == ["asset-line", "asset-fields", "purchase"]


def test_a_refused_purchase_of_a_new_asset_keeps_the_fields(
    client: TestClient, etf_lot: int
) -> None:
    page = refused(client, isin="US5949181045", name="Démo", quantity="0")
    assert parts(page) == ["asset-fields", "purchase"]
    assert state_of(page)["name"] == "Démo"


# ---- the Envelope suggested -----------------------------------------------------------


def test_the_envelope_suggested_is_the_one_of_the_last_purchase_of_the_asset(
    client: TestClient, session: Session, settings: Settings, pea: Envelope
) -> None:
    in_pea = {"envelope_id": str(pea.id)}
    add_lot(session, settings, {**EUR_ETF_LOT, **in_pea})
    # Typed in later, but bought before.
    add_lot(session, settings, {**EUR_ETF_LOT, "trade_date": "01/02/2022"})
    add_lot(session, settings, MSFT_LOT_A)

    state = state_of(client.get("/lots/new").text)
    known = {asset["ticker"]: asset["envelope_id"] for asset in state["knownAssets"]}
    assert known == {"IWDA.AS": str(pea.id), "MSFT": DEFAULT_ENVELOPE_ID}
    assert state_of(client.get("/lots/new?asset_id=1").text)["envelopeId"] == str(pea.id)
    assert state_of(client.get("/lots/new?asset_id=2").text)["envelopeId"] == DEFAULT_ENVELOPE_ID


def test_without_any_purchase_of_the_asset_it_is_the_last_one_used(
    client: TestClient, session: Session, settings: Settings, pea: Envelope
) -> None:
    add_lot(session, settings, EUR_ETF_LOT)
    client.delete("/lots/1")
    assert session.get(Asset, 1) is not None
    add_lot(session, settings, {**MSFT_LOT_A, "envelope_id": str(pea.id)})
    state = state_of(client.get("/lots/new?asset_id=1").text)
    assert state["envelopeId"] == str(pea.id)
    assert [a["envelope_id"] for a in state["knownAssets"] if not a["is_held"]] == [str(pea.id)]


def test_a_refused_form_still_suggests_the_envelope_until_one_is_chosen(
    client: TestClient, etf_lot: int
) -> None:
    assert not state_of(client.get("/lots/new?asset_id=1").text)["envelopeTyped"]
    untouched = refused(client, asset_known="1", quantity="", envelope_typed="")
    assert not state_of(untouched)["envelopeTyped"]
    chosen = refused(client, asset_known="1", quantity="", envelope_typed="1")
    assert state_of(chosen)["envelopeTyped"]
    # An existing purchase has its own.
    assert state_of(client.get("/lots/1/edit").text)["envelopeTyped"]


# ---- the FX rate -------------------------------------------------------------------------


def test_the_rate_of_a_known_foreign_asset_is_fetched_at_once(client: TestClient) -> None:
    client.post("/lots", data=MSFT_LOT_A)
    loads = 'hx-trigger="load, fx-refresh delay:200ms"'
    assert loads in client.get("/lots/new?asset_id=1").text
    assert loads not in client.get("/lots/1/edit").text
    assert loads not in client.post("/lots", data={**MSFT_LOT_A, "fx_rate": ""}).text
