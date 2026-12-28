"""The page of one Asset ("fiche"): same figures as the dashboard, and everything about it."""

import json
import re
from datetime import date
from html import unescape

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings
from app.formatting import NBSP, NNBSP
from app.models import Envelope, Income
from app.services import backfill, pricing
from app.services.portfolio import build_asset_page, build_portfolio
from tests.conftest import (
    BASE_URL,
    ETF_SALE,
    EUR_ETF_LOT,
    MANUAL_FUND_LOT,
    MSFT_LOT_A,
    MSFT_LOT_B,
    MSFT_SALE,
    add_lot,
    sell,
)

DEFAULT, PEA = 1, 2  # ids of the Envelopes below
MSFT, SOLD, FUND = 1, 2, 3  # ids of the Assets


@pytest.fixture
def three_assets(app: FastAPI, session: Session, settings: Settings, pea: Envelope) -> None:
    """Priced at 500 USD (1.10 USD per EUR), 95 EUR and 10 EUR:
    - MSFT: 10 bought and 2 sold in "Compte par défaut", 5 from an RSU in the "PEA";
    - an ETF, bought twice and sold in full, in both Envelopes;
    - a fund with a manual price.
    With the past prices, so that every Period gain is known.
    """
    msft = add_lot(session, settings, MSFT_LOT_A)
    add_lot(session, settings, {**MSFT_LOT_B, "envelope_id": str(PEA), "origin": "rsu"})
    etf = add_lot(session, settings, EUR_ETF_LOT)
    etf_pea = add_lot(session, settings, {**EUR_ETF_LOT, "envelope_id": str(PEA)})
    add_lot(session, settings, MANUAL_FUND_LOT)
    sell(session, msft, {**MSFT_SALE, "quantity": "2"})
    sell(session, etf, {**ETF_SALE, "quantity": "10"})
    sell(session, etf_pea, {**ETF_SALE, "quantity": "10", "unit_price": "70,00"})
    providers = (app.state.price_provider, app.state.fx_provider, settings)
    pricing.refresh_all(session, *providers)
    backfill.run(app.state.session_factory, *providers)
    session.expire_all()


def page(client: TestClient, url: str) -> str:
    response = client.get(url)
    assert response.status_code == 200, url
    return unescape(response.text)


def key_figures(html: str) -> str:
    return html.split('class="key-figures"')[1].split("</section>")[0]


def curve(html: str) -> dict[str, object]:
    section = html.split('id="history"')[1].split("</section>")[0]
    return json.loads(re.search(r'<script type="application/json".*?>(.*?)</script>', section)[1])


def section(html: str, title_id: str) -> str:
    return html.split(f'aria-labelledby="{title_id}"')[1].split("</section>")[0]


# ---- same figures as the dashboard --------------------------------------------------


@pytest.mark.parametrize("asset_id", [MSFT, FUND])
def test_the_figures_are_those_of_the_dashboard_with_the_asset_selected(
    three_assets: None, client: TestClient, asset_id: int
) -> None:
    dashboard = page(client, f"/?asset={asset_id}")
    asset_page = page(client, f"/assets/{asset_id}")
    assert key_figures(asset_page) == key_figures(dashboard)
    assert curve(asset_page) == curve(dashboard)
    assert "…</span>" not in key_figures(asset_page)  # every Period gain is known


def test_an_asset_held_in_two_envelopes_adds_them_up(
    three_assets: None, client: TestClient, session: Session, settings: Settings
) -> None:
    asset_page = build_asset_page(session, settings, MSFT)
    selected = build_portfolio(session, settings, asset_id=MSFT)
    for name in ("totals", "costs", "sales", "realized", "total_gain", "curve", "progress"):
        assert getattr(asset_page.view, name) == getattr(selected, name), name

    # 13 x 500 / 1.10, then 8 and 5 of them.
    assert asset_page.view.totals.value_eur == pytest.approx(5909.09, abs=0.01)
    assert [
        (
            entry.envelope.id,
            entry.position.result.quantity,
            round(entry.position.result.value_eur, 2),
        )
        for entry in asset_page.envelope_positions
    ] == [(DEFAULT, 8, 3636.36), (PEA, 5, 2272.73)]
    # Each line is the dashboard with that Envelope and the Asset selected.
    for entry in asset_page.envelope_positions:
        alone = build_portfolio(session, settings, envelope_id=entry.envelope.id, asset_id=MSFT)
        assert entry.position.result == alone.selected_position.result
        assert entry.position.costs == alone.costs
        assert entry.progress == alone.progress
    for code, gain in asset_page.view.progress.gains.items():
        assert sum(
            entry.progress.gains[code].gain_eur for entry in asset_page.envelope_positions
        ) == pytest.approx(gain.gain_eur)

    by_envelope = section(page(client, f"/assets/{MSFT}"), "envelopes-title")
    assert "Compte par défaut" in by_envelope and "PEA" in by_envelope
    assert f"3{NNBSP}636,36{NBSP}€" in by_envelope and f"2{NNBSP}272,73{NBSP}€" in by_envelope


def test_a_fully_sold_asset_has_what_the_dashboard_counts_for_it(
    three_assets: None, client: TestClient, session: Session, settings: Settings
) -> None:
    """It cannot be selected on the dashboard: compared with its Sales there, and with what
    "Tous" holds besides the other Assets."""
    everything = build_portfolio(session, settings)
    sold = build_asset_page(session, settings, SOLD)
    assert sold.view.sales == [s for s in everything.sales if s.transaction.asset_id == SOLD]
    # Bought twice for 802 €, sold for 949 € and 699 €: +147 and -103.
    assert [round(s.result.pl_eur, 2) for s in sold.view.sales] == [-103, 147]
    assert sold.view.total_gain.gain_eur == pytest.approx(44)
    assert sold.view.totals.value_eur == 0

    pages = [build_asset_page(session, settings, asset_id).view for asset_id in (MSFT, SOLD, FUND)]
    for figure in (
        lambda view: view.totals.value_eur,
        lambda view: view.total_gain.gain_eur,
        lambda view: view.realized.pl_eur,
        lambda view: view.costs.annual_cost_eur,
        *(lambda view, code=code: view.progress.gains[code].gain_eur for code in ("ytd", "5y")),
    ):
        assert sum(figure(view) for view in pages) == pytest.approx(figure(everything))
    last = sold.view.curve.points[-1]
    assert (last.value_eur, last.contributions_eur) == (0, pytest.approx(-44))

    html = page(client, f"/assets/{SOLD}")
    assert f"+44,00{NBSP}€" in key_figures(html)
    assert "Position soldée" in key_figures(html)
    by_envelope = section(html, "envelopes-title")
    assert by_envelope.count("position soldée") == 2


def test_an_asset_sold_in_one_envelope_only_still_shows_it(
    three_assets: None, session: Session, settings: Settings
) -> None:
    sell(session, 1, {**MSFT_SALE, "trade_date": "02/09/2025", "quantity": "8"})
    session.expire_all()
    asset_page = build_asset_page(session, settings, MSFT)
    assert [
        (entry.envelope.id, entry.position is None) for entry in asset_page.envelope_positions
    ] == [
        (PEA, False),
        (DEFAULT, True),
    ]
    assert asset_page.view.totals == build_portfolio(session, settings, asset_id=MSFT).totals


# ---- its heading and its actions -----------------------------------------------------


def actions(html: str) -> str:
    return html.split('class="asset-actions"')[1].split("</header>")[0]


def test_the_heading_is_the_name_of_the_asset(three_assets: None, client: TestClient) -> None:
    html = page(client, f"/assets/{MSFT}")
    heading = re.search(r"<h1.*?>(.*?)</h1>", html, re.S)[1]
    assert 'title="Microsoft Corporation"' in heading  # it may be cut
    assert "Microsoft Corporation" in re.sub(r"<.*?>", "", heading)
    header = html.split('class="asset-header"')[1].split("</header>")[0]
    assert re.search(r'<a class="back-link" href="/">.*?Portefeuille</a>', header)
    assert 'class="breadcrumb"' not in html


def test_buying_and_selling_start_from_the_top_of_the_page(
    three_assets: None, client: TestClient
) -> None:
    html = page(client, f"/assets/{MSFT}")
    buy = f'href="/lots/new?asset_id={MSFT}&from_asset={MSFT}"'
    assert buy in actions(html)
    assert buy not in section(html, "lots-title")
    # Held in two Envelopes: a menu asks which one.
    assert "Vendre depuis quel compte ?" in actions(html)
    for envelope, left in ((DEFAULT, "8"), (PEA, "5")):
        sell_url = f'href="/sales/new?asset_id={MSFT}&envelope_id={envelope}&from_asset={MSFT}"'
        entry = actions(html).split(sell_url)[1].split("</a>")[0]
        assert f'<span class="menu-note">{left}</span>' in entry
        assert sell_url in section(html, "envelopes-title")

    # In one Envelope: straight to its form.
    alone = actions(page(client, f"/assets/{FUND}"))
    assert f'href="/sales/new?asset_id={FUND}&envelope_id={DEFAULT}&from_asset={FUND}"' in alone
    assert "popover" not in alone

    sold = actions(page(client, f"/assets/{SOLD}"))
    assert "Ajouter un achat" in sold and "Vendre" not in sold


# ---- what else the page says ---------------------------------------------------------


def test_the_page_gives_the_costs_the_fx_effect_and_the_codes(
    three_assets: None, client: TestClient
) -> None:
    facts = section(page(client, f"/assets/{MSFT}"), "facts-title")
    for label in (
        "PRU",
        "Dernier cours",
        "Perf. devise locale",
        "Effet de change",
        "Coût annuel",
        "Coût de sortie",
        "ISIN",
        "Ticker",
        "Place de cotation",
        "Devise",
    ):
        assert re.search(rf"<dt[^>]*>{label}</dt>", facts), label
    for code in ("US5949181045", "MSFT", "NMS", "USD"):
        assert f"<dd>{code}</dd>" in facts

    sold = section(page(client, f"/assets/{SOLD}"), "facts-title")
    assert "IE00B4L5Y983" in sold and "PRU" not in sold and "Dernier cours" not in sold


@pytest.mark.parametrize("unknown", ["99", "0", "abc", "²", "9" * 40])
def test_an_unknown_asset_is_a_clean_404(
    three_assets: None, client: TestClient, unknown: str
) -> None:
    response = client.get(f"/assets/{unknown}")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")
    assert "Actif introuvable" in response.text and 'href="/"' in response.text


# ---- reaching it, and staying on it ----------------------------------------------------


def test_the_page_is_reached_from_the_menu_the_expanded_row_and_the_sales(
    three_assets: None, client: TestClient
) -> None:
    html = page(client, "/")
    rows = html.split('id="positions-table"')[1].split("</section>")[0]
    row = next(r for r in rows.split('<tbody class="position') if 'id="toggle-1"' in r)
    menu = re.search(r'<div class="menu".*?</div>', row, re.S)[0]
    details = row.split('class="details-row"')[1]
    for place in (menu, details):
        assert re.search(rf'<a[^>]*href="/assets/{MSFT}"[^>]*>\s*Ouvrir la fiche', place)
    # "Ventes" is the only way to an Asset sold in full.
    assert f'href="/assets/{SOLD}"' not in html
    assert page(client, "/ventes").count(f'href="/assets/{SOLD}"') == 2


def test_a_refresh_and_a_new_price_stay_on_the_page(three_assets: None, client: TestClient) -> None:
    headers = {"HX-Current-URL": f"{BASE_URL}/assets/{FUND}"}
    refreshed = unescape(client.post("/refresh", headers=headers).text)
    assert f'data-url="/assets/{FUND}"' in refreshed and 'hx-swap-oob="true"' in refreshed

    priced = client.post(f"/assets/{FUND}/price", data={"price": "12"}, headers=headers)
    html = unescape(priced.text)
    assert f'data-url="/assets/{FUND}"' in html
    assert f"1{NNBSP}446,00{NBSP}€" in key_figures(html)  # 120.5 x 12

    refused = client.post(f"/assets/{FUND}/price", data={"price": "0"}, headers=headers)
    assert "Prix invalide" in refused.text and f'data-url="/assets/{FUND}"' in refused.text


def test_the_chart_is_asked_for_again_on_the_same_page(
    three_assets: None, client: TestClient
) -> None:
    html = page(client, f"/assets/{MSFT}")
    chart = re.search(r'<section[^>]*id="history".*?>', html, re.S)[0]
    assert f'hx-get="/assets/{MSFT}"' in chart
    # Every place it replaces is on the page.
    for target in re.search(r'hx-select-oob="(.*?)"', chart)[1].split(","):
        assert f'id="{target.removeprefix("#")}"' in html


# ---- its Lots and its Sales -----------------------------------------------------------


def lots_of(html: str) -> list[str]:
    """The rows of the "Achats" table: headings, Lots, their details and subtotals by Origin."""
    return re.findall(r"<tr.*?</tr>", section(html, "lots-title").split("</thead>")[1], re.S)


def text_of(markup: str) -> str:
    # Not str.split(): it would also replace the no-break spaces of the numbers.
    return re.sub(r"[ \n]+", " ", re.sub(r"<.*?>", " ", markup)).strip(" \n")


def cells(row: str) -> dict[str, str]:
    """The text of each labelled cell."""
    found = re.findall(r'<td[^>]* data-label="(.*?)"[^>]*>(.*?)</td>', row, re.S)
    return {label: text_of(cell) for label, cell in found}


def details_of(row: str) -> dict[str, str]:
    """What a Lot shows once opened."""
    return {
        text_of(label): text_of(value)
        for label, value in re.findall(r"<dt.*?>(.*?)</dt>\s*<dd.*?>(.*?)</dd>", row, re.S)
    }


def test_the_lots_of_every_envelope_are_there_by_origin_with_subtotals(
    three_assets: None, client: TestClient, session: Session, settings: Settings
) -> None:
    standard, first, first_details, standard_total, rsu, second, _, rsu_total = lots_of(
        page(client, f"/assets/{MSFT}")
    )
    assert "Standard" in standard and "RSU" in rsu
    assert "Sous-total : Standard" in standard_total and "Sous-total : RSU" in rsu_total
    assert "Compte par défaut" in first and "PEA" in second
    # 10 bought, 2 sold since.
    assert cells(first)["Restante"] == "8 sur 10"
    assert cells(standard_total)["Restante"] == "8"
    assert cells(second)["Restante"] == "5 sur 5"
    assert cells(first)["Valeur (EUR)"] == f"3{NNBSP}636,36{NBSP}€"
    cost = details_of(first_details)["Coût (EUR)"]
    assert cost and cost in standard_total

    # The subtotals add up to the key figures.
    asset_page = build_asset_page(session, settings, MSFT)
    for name in ("quantity", "cost_eur", "value_eur", "pl_eur"):
        assert sum(getattr(g.result, name) for g in asset_page.origin_groups) == pytest.approx(
            getattr(asset_page.position.result, name)
        )


def test_a_lot_opens_on_the_rest_of_its_figures(
    client: TestClient, session: Session, settings: Settings
) -> None:
    espp = {**MSFT_LOT_A, "origin": "espp", "market_price": "440,00"}
    add_lot(session, settings, espp)
    add_lot(session, settings, MANUAL_FUND_LOT)
    _, row, details = lots_of(page(client, "/assets/1"))
    # The button says what it opens, and whether it is open.
    button = re.search(r'<button[^>]*class="chevron".*?>', row, re.S)[0]
    assert 'aria-controls="lot-1-details"' in button and 'aria-expanded="false"' in button
    assert "Détails : achat du 15/03/2024 (Microsoft Corporation)" in button
    assert 'id="lot-1-details"' in details and " hidden>" in details.split("<td")[0]
    assert list(details_of(details)) == [
        "Coût (EUR)",
        "Taux à l'achat",
        "Cours du marché",
        "Perf. devise locale",
        "Effet de change",
        "Gain de décote",
    ]
    assert details_of(details)["Cours du marché"] == f"440,00{NBSP}$"
    assert "Effet de change" not in row and "décote" not in row

    # In EUR and without a discount, there is only its cost.
    _, details = lots_of(page(client, "/assets/2"))
    assert details_of(details) == {"Coût (EUR)": f"1{NNBSP}205,00{NBSP}€"}


def buy_etf(session: Session, settings: Settings, day: str, **values: str) -> int:
    lot = {**EUR_ETF_LOT, "trade_date": day, "quantity": "1", "fees": "0", **values}
    return add_lot(session, settings, lot)


def dates(html: str) -> list[str]:
    return re.findall(r'class="lot-date">(.*?)<', html)


@pytest.mark.parametrize("count", [10, 11, 13])
def test_ten_lots_per_origin_then_a_button_for_the_others(
    client: TestClient, session: Session, settings: Settings, count: int
) -> None:
    for day in range(1, count + 1):
        buy_etf(session, settings, f"{day:02}/02/2024")
    buy_etf(session, settings, "01/03/2024", origin="drip")
    lots = section(page(client, "/assets/1"), "lots-title")
    standard, drip = lots.split("Sous-total : Standard")
    newest_first = [f"{day:02}/02/2024" for day in range(count, 0, -1)]
    assert dates(standard) == newest_first
    assert "Voir" not in drip
    # The subtotal covers them all.
    assert f'data-label="Restante" class="col-quantity">{count}</td>' in drip

    if count == 10:
        assert "Voir" not in standard
        return
    shown, others = standard.split('<tbody class="history-rows" id="lots-more-standard"')
    assert dates(shown) == newest_first[:10]
    assert others.split(">")[0].endswith(" hidden")
    button = shown.split('id="lots-more-standard-button"')[1].split("<svg")[0]
    attributes, button = button.split('aria-expanded="false">')
    assert 'aria-controls="lots-more-standard"' in attributes
    label = "Voir 1 autre" if count == 11 else "Voir les 3 autres"
    assert text_of(button) == f"{label} – Standard"


def test_lots_sold_in_full_are_folded_at_the_bottom(
    three_assets: None, client: TestClient, session: Session
) -> None:
    html = page(client, f"/assets/{SOLD}")
    lots = section(html, "lots-title")
    toggle, *sold = lots_of(html)
    assert "2 achats vendus en totalité" in toggle and 'aria-expanded="false"' in toggle
    assert re.search(r'<tbody class="history-rows" id="lots-sold"[^>]* hidden>', lots)
    rows = sold[::2]
    assert len(rows) == 2
    for row, lot_id in zip(rows, (4, 3), strict=True):
        assert cells(row)["Restante"] == "0 sur 10"
        assert "12/09/2023" in row and f'href="/lots/{lot_id}/edit?from_asset={SOLD}"' in row
        assert f'hx-delete="/lots/{lot_id}"' in row

    # Also when the Position is still open: 10 + 5 bought, 12 sold. After every subtotal.
    add_lot_b = {**MSFT_LOT_B, "envelope_id": str(DEFAULT)}
    client.post("/lots", data=add_lot_b)
    client.post(
        f"/sales?asset_id={MSFT}&envelope_id={DEFAULT}",
        data={**MSFT_SALE, "trade_date": "02/09/2025", "quantity": "10"},
    )
    lots = section(page(client, f"/assets/{MSFT}"), "lots-title")
    still_open, sold = lots.split("1 achat vendu en totalité")
    assert "3 sur 5" in still_open and "0 sur" not in still_open
    assert "0 sur 10" in sold and "Sous-total" not in sold
    # No heading tells its Origin there.
    assert "Standard" in details_of(sold)["Origine"]


def test_the_sales_are_there_with_their_realized_pl(three_assets: None, client: TestClient) -> None:
    sales = section(page(client, f"/assets/{SOLD}"), "sales-title")
    assert f"+147,00{NBSP}€" in sales and f"−103,00{NBSP}€" in sales
    assert "Compte par défaut" in sales and "PEA" in sales
    assert sales.count("hx-delete=") == 2
    fund = page(client, f"/assets/{FUND}")
    assert 'id="sales-title"' not in fund


def test_long_sales_and_income_are_grouped_by_year(
    client: TestClient, session: Session, settings: Settings
) -> None:
    lot_id = buy_etf(session, settings, "12/09/2023", quantity="100")

    def grow(rows: int) -> tuple[str, str]:
        for number in range(1, rows + 1):
            year = 2024 + number % 2
            sell(session, lot_id, {**ETF_SALE, "trade_date": f"{number:02}/03/{year}"})
            day = date(year, 4, number)
            session.add(
                Income(
                    envelope_id=DEFAULT,
                    asset_id=1,
                    title="Dividende",
                    source="test",
                    type="dividende",
                    pay_date=day,
                    currency="EUR",
                    gross=2,
                    withholding=0,
                    net=2,
                )
            )
        session.commit()
        html = page(client, "/assets/1")
        return section(html, "sales-title"), section(html, "income-title")

    for kind, short in zip(("sales", "income"), grow(10), strict=True):
        assert short.count('<tr class="position-row"') == 10, kind
        assert "year-row" not in short, kind
    for kind, long in zip(("sales", "income"), grow(1), strict=True):
        assert long.count('<tr class="position-row"') == 11, kind
        for year, hidden in ((2025, False), (2024, True)):
            rows = re.search(rf'<tbody class="history-rows" id="{kind}-year-{year}".*?>', long)[0]
            assert rows.endswith(" hidden>") is hidden, (kind, year)


# ---- actions, and coming back ------------------------------------------------------------


def test_forms_opened_from_the_page_come_back_to_it(three_assets: None, client: TestClient) -> None:
    html = page(client, f"/assets/{MSFT}")
    back = f"/assets/{MSFT}"
    forms = {
        f"/lots/new?asset_id={MSFT}&from_asset={MSFT}": {**MSFT_LOT_B, "quantity": "1"},
        f"/lots/1/edit?from_asset={MSFT}": {**MSFT_LOT_A, "fees": "2"},
        f"/sales/new?asset_id={MSFT}&envelope_id={PEA}&from_asset={MSFT}": {
            **MSFT_SALE,
            "quantity": "1",
        },
        f"/sales/6/edit?from_asset={MSFT}": {**MSFT_SALE, "quantity": "1"},
    }
    for url, values in forms.items():
        assert f'href="{url}"' in html, url
        form = page(client, url)
        assert f'<a class="btn" href="{back}">Annuler</a>' in form
        action = re.search(r'<form class="lot-form" method="post" action="(.*?)"', form)[1]
        # An error shows the form again, which still knows where it comes from.
        refused = client.post(action, data={**values, "quantity": "0"})
        assert refused.status_code == 422
        assert f'action="{action}"' in unescape(refused.text)
        saved = client.post(action, data=values, follow_redirects=False)
        assert (saved.status_code, saved.headers["location"]) == (303, back), url


def test_forms_opened_elsewhere_go_to_the_dashboard(three_assets: None, client: TestClient) -> None:
    for query in ("", "?from_asset=", "?from_asset=https://example.com", "?from_asset=//x"):
        assert '<a class="btn" href="/">Annuler</a>' in page(client, f"/lots/1/edit{query}")
        saved = client.post(f"/lots/1{query}", data=MSFT_LOT_A, follow_redirects=False)
        assert saved.headers["location"] == "/"


def test_a_purchase_of_another_asset_goes_to_the_page_of_that_one(
    three_assets: None, client: TestClient
) -> None:
    saved = client.post(f"/lots?from_asset={MSFT}", data=MANUAL_FUND_LOT, follow_redirects=False)
    assert saved.headers["location"] == f"/assets/{FUND}"


def test_a_deletion_stays_on_the_page(three_assets: None, client: TestClient) -> None:
    headers = {"HX-Current-URL": f"{BASE_URL}/assets/{SOLD}"}
    # A Lot behind a Sale cannot go: the page says why, and changes nothing.
    refused = unescape(client.delete("/lots/3", headers=headers).text)
    assert "Modification refusée" in refused and f'data-url="/assets/{SOLD}"' in refused
    assert "2 achats vendus en totalité" in refused

    deleted = unescape(client.delete("/sales/7", headers=headers).text)
    assert f'data-url="/assets/{SOLD}"' in deleted
    assert "Quantité : 10" in key_figures(deleted)  # open again


def test_deleting_the_last_transaction_goes_back_to_the_dashboard(
    three_assets: None, client: TestClient
) -> None:
    html = page(client, f"/assets/{FUND}")
    assert "C'est la dernière opération de cet actif" in html
    assert "dernière opération" not in page(client, f"/assets/{SOLD}")

    headers = {"HX-Current-URL": f"{BASE_URL}/assets/{FUND}"}
    response = client.delete("/lots/5", headers=headers)
    assert (response.status_code, response.headers["HX-Redirect"]) == (200, "/")
    assert client.get(f"/assets/{FUND}").status_code == 404
    # A refresh still running in another tab has nothing to redraw there.
    assert "portfolio-content" not in client.post("/refresh", headers=headers).text
