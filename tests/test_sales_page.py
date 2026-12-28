"""The "Ventes" page, and the rules of every history list (Sales and Income)."""

import re
from html import unescape

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings
from app.formatting import HIDDEN, NBSP
from app.models import Envelope
from app.web import PRIVATE_COOKIE
from tests.conftest import BASE_URL, EUR_ETF_LOT, MSFT_LOT_A, MSFT_SALE, OVERSOLD, add_lot, sell

ETF, MSFT = 1, 2  # ids of the Assets, in the order they are bought


def text_of(markup: str) -> str:
    """What is read, on one line."""
    return " ".join(re.sub(r"<[^>]*>", " ", unescape(markup)).replace(NBSP, " ").split())


def get(client: TestClient, url: str = "/ventes") -> str:
    answer = client.get(url)
    assert answer.status_code == 200
    return answer.text


def dates(page: str) -> list[str]:
    """Of the rows of the list, folded or not."""
    rows = re.findall(r'<tr class="position-row".*?</tr>', page, re.DOTALL)
    return [re.search(r"\d\d/\d\d/\d{4}", text_of(row))[0] for row in rows]


def years(page: str) -> list[tuple[str, bool]]:
    """What the row of each year says, and whether the year is open."""
    found = []
    for head, rows in re.findall(
        r'<tr class="year-row">(.*?)</tr>\s*</tbody>\s*(<tbody class="history-rows"[^>]*>)',
        page,
        re.DOTALL,
    ):
        is_open = 'aria-expanded="true"' in head
        assert is_open is not rows.endswith(" hidden>")
        # The button says which rows it folds.
        controlled = re.search(r'aria-controls="([^"]*)"', head)[1]
        assert f'id="{controlled}"' in rows
        found.append((text_of(head), is_open))
    return found


def buy_shares(session: Session, settings: Settings, envelope: int = 1) -> int:
    """100 shares at 10 EUR, without fees: selling one at 13 EUR realizes 3 EUR."""
    lot = {**EUR_ETF_LOT, "envelope_id": str(envelope), "trade_date": "01/01/2020"}
    return add_lot(session, settings, {**lot, "quantity": "100", "unit_price": "10", "fees": ""})


def sell_one(session: Session, lot_id: int, day: str, price: int) -> int:
    sale = {"trade_date": day, "quantity": "1", "unit_price": str(price), "fees": ""}
    return sell(session, lot_id, sale).id


@pytest.fixture
def three_sales(session: Session, settings: Settings, pea: Envelope) -> list[int]:
    """The ETF in both Envelopes, then Microsoft in the first one. Realized: 3, 5 and 591.83."""
    default, in_pea = buy_shares(session, settings), buy_shares(session, settings, pea.id)
    msft = add_lot(session, settings, MSFT_LOT_A)
    return [
        sell_one(session, default, "10/01/2024", 13),
        sell_one(session, in_pea, "10/02/2024", 15),
        sell(session, msft, {**MSFT_SALE, "quantity": "10"}).id,
    ]


# ---- the page and its filters ----------------------------------------------------------


def test_the_page_lists_every_sale_with_what_they_realized(
    client: TestClient, three_sales: list[int]
) -> None:
    page = get(client)
    assert dates(page) == ["01/09/2025", "10/02/2024", "10/01/2024"]
    # (10 x 500 - 6) / 1.1 - (10 x 400 + 1) / 1.09, plus 3 and 5.
    assert "3 ventes, plus-value réalisée : ▲ +877,36 €" in text_of(page)
    assert "/ventes" not in re.search(r'<nav class="nav".*?</nav>', page, re.DOTALL)[0]


def test_the_filters_are_in_the_address(
    client: TestClient, three_sales: list[int], pea: Envelope
) -> None:
    page = get(client, f"/ventes?envelope={pea.id}")
    assert dates(page) == ["10/02/2024"]
    assert "1 vente, plus-value réalisée : ▲ +5,00 €" in text_of(page)
    assert f'<option value="{pea.id}" selected>PEA</option>' in page
    assert dates(get(client, f"/ventes?asset={ETF}")) == ["10/02/2024", "10/01/2024"]
    assert dates(get(client, f"/ventes?envelope=1&asset={ETF}")) == ["10/01/2024"]
    # What does not exist filters nothing.
    assert len(dates(get(client, f"/ventes?envelope=999&asset={'9' * 40}"))) == 3


def test_a_sentence_instead_of_an_empty_table(
    client: TestClient, three_sales: list[int], pea: Envelope
) -> None:
    page = get(client, f"/ventes?envelope={pea.id}&asset={MSFT}")
    assert "Aucune vente pour ces filtres." in text_of(page)
    assert "<table" not in page
    assert page.count(" selected>") == 2


def test_without_any_sale(client: TestClient, etf_lot: int) -> None:
    page = get(client)
    assert "Aucune vente enregistrée." in text_of(page)
    assert "<table" not in page and "<select" not in page


# ---- editing and deleting ----------------------------------------------------------------


def test_editing_comes_back_to_the_page_with_its_filters(
    client: TestClient, three_sales: list[int]
) -> None:
    sale = three_sales[0]
    address = f"/ventes?envelope=1&asset={ETF}"
    edit = f"/sales/{sale}/edit?from_sales=1&envelope=1&asset={ETF}"
    assert f'href="{edit}"' in unescape(get(client, address))
    form = unescape(get(client, edit))
    assert f'class="btn" href="{address}"' in form

    post = re.search(r'<form class="lot-form" method="post" action="([^"]*)"', form)[1]
    data = {"trade_date": "11/01/2024", "quantity": "500", "unit_price": "14"}
    refused = client.post(post, data=data)
    assert refused.status_code == 422 and OVERSOLD in unescape(refused.text)
    assert f'class="btn" href="{address}"' in unescape(refused.text)
    saved = client.post(post, data={**data, "quantity": "1"}, follow_redirects=False)
    assert (saved.status_code, saved.headers["location"]) == (303, address)
    assert dates(get(client, address)) == ["11/01/2024"]


def test_the_way_back_is_never_another_site(client: TestClient, three_sales: list[int]) -> None:
    form = get(client, f"/sales/{three_sales[0]}/edit?from_sales=1&envelope=//evil.test&asset=")
    assert "evil" not in form and 'class="btn" href="/ventes"' in form


def test_deleting_answers_with_the_page_and_its_filters(
    client: TestClient, three_sales: list[int], pea: Envelope
) -> None:
    def delete(sale: int, address: str) -> str:
        answer = client.delete(f"/sales/{sale}", headers={"HX-Current-URL": BASE_URL + address})
        assert answer.status_code == 200
        assert answer.text.lstrip().startswith('<div class="portfolio" id="sales-content"')
        return answer.text

    assert dates(delete(three_sales[0], f"/ventes?asset={ETF}")) == ["10/02/2024"]
    # The filter stays although nothing is left for it.
    page = delete(three_sales[1], f"/ventes?envelope={pea.id}")
    assert "Aucune vente pour ces filtres." in text_of(page)
    assert f'<option value="{pea.id}" selected>PEA</option>' in page
    assert dates(get(client)) == ["01/09/2025"]


# ---- the groups by year --------------------------------------------------------------------


@pytest.mark.parametrize("count", [10, 11])
def test_a_list_is_grouped_beyond_ten_rows(
    client: TestClient, session: Session, settings: Settings, count: int
) -> None:
    lot = buy_shares(session, settings)
    for n in range(count):
        sell_one(session, lot, f"{n + 1:02}/0{3 if n < 7 else 5}/{2021 if n < 7 else 2023}", 11 + n)
    page = get(client)
    assert len(dates(page)) == count
    # Realized 1 to 7 EUR in 2021, then 8 to 10 or 11.
    grouped = [
        ("2023 4 ventes Total ▲ +38,00 €", True),
        ("2021 7 ventes Total ▲ +28,00 €", False),
    ]
    assert years(page) == ([] if count == 10 else grouped)


def test_the_years_add_up_with_and_without_a_filter(
    client: TestClient, session: Session, settings: Settings, pea: Envelope
) -> None:
    default, in_pea = buy_shares(session, settings), buy_shares(session, settings, pea.id)
    for n in range(12):
        sell_one(session, default, f"05/06/{2022 + n % 3}", 11 + n)  # 1 to 12 EUR
        sell_one(session, in_pea, f"06/06/{2022 + n % 3}", 8)  # -2 EUR each
    page = get(client)
    assert "24 ventes, plus-value réalisée : ▲ +54,00 €" in text_of(page)
    # 30, 26 and 22 in one Envelope, -8 in the other.
    assert [text.split()[-2] for text, _ in years(page)] == ["+22,00", "+18,00", "+14,00"]

    page = get(client, f"/ventes?envelope={pea.id}")
    assert "12 ventes, plus-value réalisée : ▼ −24,00 €" in text_of(page)
    assert [text for text, _ in years(page)] == [
        f"{year} 4 ventes Total ▼ −8,00 €" for year in (2024, 2023, 2022)
    ]
    client.cookies.set(PRIVATE_COOKIE, "1")
    assert [text for text, _ in years(get(client))] == [
        f"{year} 8 ventes Total ▲ {HIDDEN} (gain)" for year in (2024, 2023, 2022)
    ]
