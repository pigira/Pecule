""" "Ventes et revenus" on the dashboard: a line for the Sales and one for the Income, which lead
to the pages that list them."""

import re
from datetime import date
from html import unescape

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings
from app.formatting import HIDDEN
from app.models import Envelope, Income
from app.timeutil import freeze_today
from app.web import PRIVATE_COOKIE
from tests.conftest import (
    ETF_SALE,
    EUR_ETF_LOT,
    MSFT_LOT_A,
    MSFT_SALE,
    TODAY,
    add_lot,
    sell,
    text_of,
)

ETF, MSFT = 1, 2  # ids of the Assets, in the order they are bought
DEFAULT, PEA = 1, 2  # ids of the Envelopes


def get(client: TestClient, url: str) -> str:
    answer = client.get(url)
    assert answer.status_code == 200
    return unescape(answer.text)


def lines(client: TestClient, url: str = "/") -> dict[str, str]:
    """What each line of the card says, by the address it leads to."""
    page = get(client, url)
    if 'id="history-summary"' not in page:
        return {}
    card = page.split('id="history-summary"')[1].split("</section>")[0]
    return {
        re.search(r'href="([^"]*)"', line)[1]: text_of(line)
        for line in card.split('<li class="envelope-item">')[1:]
    }


def note(client: TestClient, url: str, element_id: str) -> str:
    """What the page of a list says of all its rows."""
    return text_of(re.search(rf'id="{element_id}"[^>]*>(.*?)</p>', get(client, url), re.S)[1])


def pay(session: Session, day: date, net: float, envelope_id: int, asset_id: int | None) -> None:
    session.add(
        Income(
            envelope_id=envelope_id,
            asset_id=asset_id,
            type="dividende" if asset_id else "interet",
            title="Titre",
            isin="",
            pay_date=day,
            gross=net,
            withholding=0,
            net=net,
            currency="EUR",
            source="test",
        )
    )
    session.commit()


@pytest.fixture
def sales(session: Session, settings: Settings, pea: Envelope) -> None:
    """The ETF is sold in both Envelopes, Microsoft in the first one; all are still held."""
    etf = add_lot(session, settings, EUR_ETF_LOT)
    msft = add_lot(session, settings, MSFT_LOT_A)
    in_pea = add_lot(session, settings, {**EUR_ETF_LOT, "envelope_id": str(pea.id)})
    sell(session, etf, ETF_SALE)
    sell(session, in_pea, {**ETF_SALE, "trade_date": "12/02/2024", "unit_price": "100"})
    sell(session, msft, {**MSFT_SALE, "quantity": "5"})


@pytest.fixture
def income(session: Session, sales: None) -> None:
    freeze_today(TODAY)
    pay(session, date(TODAY.year, 1, 1), 5, DEFAULT, ETF)
    pay(session, date(2024, 3, 4), 30, DEFAULT, ETF)
    pay(session, date(2024, 6, 7), 7, PEA, ETF)
    pay(session, date(2023, 6, 7), 100, DEFAULT, None)


def test_the_sales_in_one_line(client: TestClient, sales: None) -> None:
    (line,) = lines(client, f"/?envelope={PEA}").items()
    # (4 x 100 - 1) - 4 / 10 x (10 x 80 + 2)
    assert line == (
        f"/ventes?envelope={PEA}",
        "1 vente, plus-value réalisée : ▲ +78,20 € Dernière vente le 12/02/2024 Voir dans Ventes",
    )
    assert "3 ventes" in lines(client)["/ventes"]
    assert "Dernière vente le 01/09/2025" in lines(client)["/ventes"]


def test_the_income_in_one_line(client: TestClient, income: None) -> None:
    assert lines(client)["/dividendes"] == (
        "142,00 € nets reçus, dont 5,00 € cette année "
        f"Dernier revenu le 01/01/{TODAY.year} Voir dans Dividendes"
    )
    in_pea = lines(client, f"/?envelope={PEA}")[f"/dividendes?envelope={PEA}"]
    assert in_pea.startswith("7,00 € nets reçus, dont 0,00 € cette année")


@pytest.mark.parametrize(
    ("envelope", "asset"), [(None, None), (DEFAULT, None), (None, ETF), (DEFAULT, ETF), (PEA, ETF)]
)
def test_the_figures_are_those_of_the_pages_they_open(
    client: TestClient, income: None, envelope: int | None, asset: int | None
) -> None:
    chosen = {"envelope": envelope, "asset": asset}
    query = "&".join(f"{name}={value}" for name, value in chosen.items() if value)
    found = lines(client, f"/?{query}")
    sales_url, income_url = (f"{path}?{query}".rstrip("?") for path in ("/ventes", "/dividendes"))
    assert list(found) == [sales_url, income_url]
    assert found[sales_url].startswith(note(client, sales_url, "sales-count"))

    received = r"([\d,]+ €) nets"
    of_this_year = f"{income_url}{'&' if query else '?'}year={TODAY.year}"
    total = re.search(received, note(client, income_url, "received-count"))[1]
    this_year = re.search(received, note(client, of_this_year, "received-count"))
    amounts = re.findall(r"[\d,]+ €", found[income_url])
    assert amounts == [total, this_year[1] if this_year else "0,00 €"]


def test_a_line_without_data_is_not_shown(
    client: TestClient, session: Session, settings: Settings
) -> None:
    lot = add_lot(session, settings, EUR_ETF_LOT)
    assert "Ventes et revenus" not in get(client, "/")
    pay(session, date(2024, 3, 4), 30, DEFAULT, None)
    assert list(lines(client)) == ["/dividendes"]
    assert lines(client, f"/?asset={ETF}") == {}
    sell(session, lot, ETF_SALE)
    assert list(lines(client, f"/?asset={ETF}")) == [f"/ventes?asset={ETF}"]


def test_private_mode_hides_its_amounts(client: TestClient, income: None) -> None:
    client.cookies.set(PRIVATE_COOKIE, "1")
    found = lines(client)
    assert f"3 ventes, plus-value réalisée : ▲ {HIDDEN} (gain)" in found["/ventes"]
    assert f"{HIDDEN} nets reçus, dont {HIDDEN} cette année" in found["/dividendes"]
    assert "€" not in "".join(found.values())


def test_no_history_nor_import_on_the_dashboard(client: TestClient, income: None) -> None:
    page = get(client, "/")
    assert "history-list" not in page and "/income/import" not in page
    assert 'hx-delete="/sales/' not in page and 'hx-delete="/income/' not in page
    # The pages it leads to have the actions.
    sales_page, income_page = get(client, "/ventes"), get(client, "/dividendes")
    assert sales_page.count('hx-delete="/sales/') == sales_page.count("/edit?from_sales=1") == 3
    assert income_page.count('hx-delete="/income/') == 4
    assert 'href="/income/import"' in income_page and 'href="/income/import"' in get(
        client, "/settings"
    )
