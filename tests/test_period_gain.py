"""Period gain and Period performance of a selection (the maths: test_gains.py)."""

import json
import re
from datetime import date, datetime
from html import unescape

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings
from app.formatting import format_money, format_percent
from app.models import Envelope, Transaction
from app.providers.mock import MockFxProvider, MockProvider
from app.services import backfill, pricing
from app.services.portfolio import PortfolioView, build_portfolio
from tests.conftest import (
    ETF_SALE,
    EUR_ETF_LOT,
    FULL_ETF_SALE,
    GBX_ETF_LOT,
    MANUAL_FUND_LOT,
    MSFT_LOT_A,
    MSFT_SALE,
    add_lot,
    assert_the_total_gain_adds_up,
    sell,
)

NOON = datetime(2026, 11, 16, 11, 0)
TODAY = NOON.date()
PERIODS = ["1w", "1m", "3m", "ytd", "1y", "5y", "all"]


# ---- the gains of a selection --------------------------------------------------------------


@pytest.fixture
def view(app: FastAPI, session: Session, settings: Settings):
    """The dashboard once prices are refreshed and the history is stored."""

    def build(now: datetime = NOON, **selection) -> PortfolioView:
        prices, rates = MockProvider(now.date()), MockFxProvider(now.date())
        pricing.refresh_all(session, prices, rates, settings, now=now)
        backfill.run(app.state.session_factory, prices, rates, settings, now)
        session.expire_all()
        return build_portfolio(session, settings, now, **selection)

    return build


@pytest.fixture
def everything_everywhere(session: Session, settings: Settings, pea: Envelope) -> None:
    """Four Assets in two Envelopes: foreign, in pence, priced by hand in both Envelopes at
    different dates, sold in part and in full."""
    msft = add_lot(session, settings, MSFT_LOT_A)
    etf = add_lot(session, settings, EUR_ETF_LOT)
    closed = add_lot(session, settings, {**EUR_ETF_LOT, "envelope_id": str(pea.id)})
    add_lot(session, settings, GBX_ETF_LOT)
    add_lot(session, settings, MANUAL_FUND_LOT)
    in_pea = {"envelope_id": str(pea.id), "trade_date": "10/03/2026", "unit_price": "14"}
    add_lot(session, settings, {**MANUAL_FUND_LOT, **in_pea})
    sell(session, msft, {**MSFT_SALE, "quantity": "2"})
    sell(session, etf, {**ETF_SALE, "trade_date": "12/11/2026"})
    sell(session, closed, {**FULL_ETF_SALE, "trade_date": "02/02/2026"})


def test_the_total_gain_and_its_percentage_add_up_the_realized_and_unrealized_ones(
    everything_everywhere: None, view, pea: Envelope
) -> None:
    for envelope_id in (None, 1, pea.id):
        for asset_id in (None, 1, 2, 3, 4):
            assert_the_total_gain_adds_up(view(envelope_id=envelope_id, asset_id=asset_id))


def test_the_gains_of_the_envelopes_add_up_to_those_of_everything(
    everything_everywhere: None, view
) -> None:
    everything = view()
    assert len(everything.envelope_bar) == 2
    for code in PERIODS:
        parts = [entry.progress.gains[code].gain_eur for entry in everything.envelope_bar]
        assert sum(parts) == pytest.approx(everything.progress.gains[code].gain_eur), code


def test_the_bar_and_the_rows_say_what_selecting_them_would(
    everything_everywhere: None, view, pea: Envelope
) -> None:
    everything = view()
    assert everything.portfolio_progress == everything.progress
    for entry in everything.envelope_bar:
        selected = view(envelope_id=entry.envelope.id)
        assert selected.progress == entry.progress
        assert selected.portfolio_progress == everything.progress
        for row in selected.table.positions:
            alone = view(envelope_id=entry.envelope.id, asset_id=row.asset.id)
            assert alone.progress == row.progress
    for row in everything.table.positions:
        assert view(asset_id=row.asset.id).progress == row.progress


def test_a_position_sold_in_full_counts_until_its_sale(
    view, session: Session, settings: Settings, etf_lot: int
) -> None:
    # 10 shares bought in 2023, all sold on 2 March 2026 for 10 x 95 - 1 €.
    sell(session, etf_lot, {**FULL_ETF_SALE, "trade_date": "02/03/2026"})
    gains = view().progress.gains
    end_of_2025 = date(2025, 12, 31)
    close = MockProvider(TODAY).get_history("IWDA.AS", end_of_2025, end_of_2025).points[0].close
    assert gains["ytd"].gain_eur == pytest.approx(949 - 10 * close)
    assert gains["ytd"].performance is not None
    # Nothing was held over the last month.
    assert (gains["1m"].gain_eur, gains["1m"].performance) == (0, None)


def test_selling_one_asset_to_buy_another_is_no_gain_beyond_the_fees(
    view, session: Session, settings: Settings
) -> None:
    fund = add_lot(session, settings, {**MANUAL_FUND_LOT, "quantity": "100"})
    other = {**MANUAL_FUND_LOT, "isin": "FR0000120271", "name": "Autre fonds"}
    before = view().progress.gains["ytd"]
    assert before.gain_eur == pytest.approx(0)
    swap = {"trade_date": "02/03/2026", "quantity": "50", "unit_price": "10"}
    sell(session, fund, {**swap, "fees": "3"})
    add_lot(session, settings, {**other, **swap, "fees": "2"})
    after = view().progress.gains["ytd"]
    assert after.gain_eur == pytest.approx(-5)
    # What the sale paid for counts as bought, as in "Performance totale".
    assert after.invested_eur == pytest.approx(1000 + 502)


@pytest.fixture
def swapped_in(session: Session, settings: Settings):
    """1 000 € paid into an Envelope on 2 January, all moved to another fund at 1 200 € on
    1 June. The ids of the two Assets."""

    def swap(envelope_id: int) -> tuple[int, int]:
        account = {"envelope_id": str(envelope_id)}
        first = {**MANUAL_FUND_LOT, **account, "trade_date": "02/01/2026", "fees": "0"}
        lot_id = add_lot(session, settings, {**first, "quantity": "100", "unit_price": "10"})
        day = {"trade_date": "01/06/2026", "fees": "0"}
        sell(session, lot_id, {**day, "quantity": "100", "unit_price": "12"})
        other = {**first, **day, "isin": "FR0000120271", "name": "Autre fonds"}
        other_id = add_lot(session, settings, {**other, "quantity": "60", "unit_price": "20"})
        return tuple(session.get(Transaction, row).asset_id for row in (lot_id, other_id))

    return swap


@pytest.mark.parametrize("envelope_type", ["pea", "pea_pme", "assurance_vie"])
def test_an_exchange_in_an_exit_taxed_envelope_counts_the_money_once(
    view, session: Session, pea: Envelope, swapped_in, envelope_type: str
) -> None:
    pea.envelope_type = envelope_type
    session.commit()
    swapped_in(pea.id)
    for selection in ({}, {"envelope_id": pea.id}):
        gains = view(**selection).progress.gains
        for code in ("ytd", "1y", "all"):
            assert (gains[code].gain_eur, gains[code].invested_eur) == pytest.approx((200, 1000))
            assert gains[code].performance == pytest.approx(0.20)


@pytest.mark.parametrize("envelope_type", ["cto", "per"])
def test_an_exchange_in_another_envelope_counts_the_money_twice(
    view, session: Session, pea: Envelope, swapped_in, envelope_type: str
) -> None:
    pea.envelope_type = envelope_type
    session.commit()
    swapped_in(pea.id)
    total = view(envelope_id=pea.id).total_gain
    assert (total.gain_eur, total.invested_eur) == pytest.approx((200, 2200))
    assert total.performance == pytest.approx(0.0909, abs=1e-4)


def test_everything_adds_up_what_was_invested_in_each_envelope(
    view, pea: Envelope, swapped_in
) -> None:
    swapped_in(pea.id)
    swapped_in(1)  # the CTO
    total = view().total_gain
    assert (total.gain_eur, total.invested_eur) == pytest.approx((400, 1000 + 2200))


def test_a_single_asset_counts_all_its_purchases_whatever_its_envelope(
    view, session: Session, settings: Settings, pea: Envelope, swapped_in
) -> None:
    fund, _other = swapped_in(pea.id)
    again = {**MANUAL_FUND_LOT, "envelope_id": str(pea.id), "trade_date": "01/07/2026"}
    lot = add_lot(session, settings, {**again, "quantity": "50", "unit_price": "10", "fees": "0"})
    assert session.get(Transaction, lot).asset_id == fund
    for selection in ({}, {"envelope_id": pea.id}):
        assert view(**selection, asset_id=fund).total_gain.invested_eur == pytest.approx(1500)


def test_a_foreign_purchase_counts_at_its_own_rate(
    view, session: Session, settings: Settings
) -> None:
    add_lot(session, settings, {**MSFT_LOT_A, "trade_date": "11/11/2026"})
    result = view()
    # (10 x 400 + 1) / 1.09: the only capital, since a first purchase opens the Period.
    for code in PERIODS:
        gain = result.progress.gains[code]
        assert gain.invested_eur == pytest.approx(4001 / 1.09)
        assert gain.gain_eur == pytest.approx(result.totals.value_eur - 4001 / 1.09)


def test_a_first_purchase_today_has_a_performance(
    view, session: Session, settings: Settings
) -> None:
    add_lot(session, settings, {**EUR_ETF_LOT, "trade_date": "16/11/2026"})
    result = view()
    assert result.progress.gains["ytd"].performance == pytest.approx(result.totals.pl_pct)


def test_ytd_on_the_first_of_january_starts_the_day_before(
    view, session: Session, settings: Settings, etf_lot: int
) -> None:
    new_year = datetime(2026, 1, 1, 11, 0)
    result = view(new_year)
    end_of_2025 = date(2025, 12, 31)
    prices = MockProvider(new_year.date())
    close = prices.get_history("IWDA.AS", end_of_2025, end_of_2025).points[0].close
    gain = result.progress.gains["ytd"]
    assert gain.gain_eur == pytest.approx(result.totals.value_eur - 10 * close)
    assert gain.invested_eur == pytest.approx(10 * close)


def test_a_gain_is_estimated_when_its_starting_value_is(
    view, session: Session, settings: Settings, etf_lot: int
) -> None:
    assert view().progress.estimated == frozenset()
    add_lot(session, settings, MANUAL_FUND_LOT)
    # From before the first purchase (31/01/2022), nothing depends on a past price.
    assert view().progress.estimated == frozenset(PERIODS) - {"5y", "all"}


def test_a_gain_waits_for_the_history(session: Session, settings: Settings, etf_lot: int) -> None:
    result = build_portfolio(session, settings, NOON)
    assert not result.progress.is_ready
    assert not result.envelope_bar[0].progress.is_ready


def test_a_row_reduced_to_one_origin_has_no_gain_of_its_own(view, etf_lot: int) -> None:
    (row,) = view(origin="standard").table.positions
    assert row.progress is None


# ---- the page ----------------------------------------------------------------------------------


def page(client: TestClient, url: str = "/") -> str:
    return unescape(client.get(url).text)


def element(html: str, element_id: str, closing: str) -> str:
    return html.split(f'id="{element_id}"')[1].split(closing)[0]


def by_period(markup: str) -> list[str]:
    """The text of what depends on the Period, for each of them in order."""
    parts = re.split(r"<span :hidden=\"\$store\.ui\.period !== '\w+'\"[^>]*>", markup)[1:]
    return [" ".join(re.sub(r"<.*?>", " ", part).split()) for part in parts]


def test_each_period_has_its_gain_in_the_key_figure_the_row_and_the_bar(
    client: TestClient, session: Session, settings: Settings, etf_lot: int
) -> None:
    client.post("/refresh")
    client.post("/history")
    session.expire_all()
    gains = build_portfolio(session, settings).progress.gains
    html = page(client)

    card = element(html, "period-gain", '<p class="kpi-sub">')
    key_figure = by_period(re.sub(r'(?s)<span class="has-tip info-tip".*?</span></span>', "", card))
    labels, figures = key_figure[:7], key_figure[7:]
    assert labels == [
        "Gain 1 semaine",
        "Gain 1 mois",
        "Gain 3 mois",
        "Gain YTD",
        "Gain 1 an",
        "Gain 5 ans",
        "Gain depuis l'achat",
    ]
    row = by_period(element(html, "gain-1", "</td>"))
    assert row == labels + figures  # a single Asset: the same figures
    bar = by_period(element(html, "envelope-performance-1", "</button>"))
    for code, figure, performance in zip(PERIODS, figures, bar, strict=True):
        amount = format_money(gains[code].gain_eur, signed=True)
        percent = format_percent(gains[code].performance, signed=True)
        amount, percent = " ".join(amount.split()), " ".join(percent.split())
        assert amount in figure and percent in figure and percent in performance


def test_the_gains_wait_for_the_history_then_replace_themselves(
    client: TestClient, etf_lot: int
) -> None:
    html = page(client)
    waiting = ["period-gain", "envelope-performance-all", "envelope-performance-1", "gain-1"]
    for element_id in waiting:
        assert "chargement de l'historique" in element(html, element_id, "</p>")
    section = element(html, "history", ">")
    assert "hx-select-oob=" in section
    asked = re.search(r'hx-select-oob="(.*?)"', section)[1].split(",")
    assert asked == [f"#{element_id}" for element_id in waiting]

    client.post("/history")
    assert "chargement de l'historique" not in page(client)


def test_a_row_reduced_to_one_origin_says_that_it_has_no_gain(
    client: TestClient, etf_lot: int
) -> None:
    client.post("/history")
    cell = element(page(client, "/?origin=standard"), "gain-1", "</td>")
    assert "non calculé par origine" in cell and "data-gain" not in cell


def test_the_texts_say_what_a_percentage_is_measured_on(
    client: TestClient, pea: Envelope, swapped_in
) -> None:
    _fund, other = swapped_in(pea.id)
    client.post("/history")

    def texts(url: str) -> tuple[str, str]:
        html = page(client, url)
        card = html.split("Performance totale</h2>")[1].split("</article>")[0]
        return card, element(html, "history", "</section>")

    card, legend = texts(f"/?envelope={pea.id}")
    assert "sur le plus haut niveau de l'argent investi net" in card and "achats" not in card
    assert "plus la plus forte hausse de l'argent investi net sur la période" in legend

    legend = element(page(client, f"/?envelope={pea.id}&asset={other}"), "history", "</section>")
    assert "plus les achats de la période" in legend and "plus forte hausse" not in legend

    swapped_in(1)
    card, legend = texts("/")
    assert "sur tous les achats ; en PEA, PEA-PME et assurance-vie, sur le plus haut" in card
    assert "les achats de la période ; en PEA, PEA-PME et assurance-vie, plus la" in legend

    card, legend = texts("/?envelope=1")
    assert "sur tous les achats, vendus compris" in card
    assert "plus les achats de la période" in legend and "plus forte hausse" not in legend


# ---- the "Performance" curve -------------------------------------------------------------------


def test_the_performance_curve_ends_like_the_key_figure(
    everything_everywhere: None, view, pea: Envelope
) -> None:
    for envelope_id in (None, 1, pea.id):
        for asset_id in (None, 1, 2, 3, 4):
            result = view(envelope_id=envelope_id, asset_id=asset_id)
            days = [point.day for point in result.curve.points]
            for period in result.curve.periods:
                gains = result.curve.gains[period.code]
                # One per point of the Period, as app.js cuts them out.
                assert len(gains) == sum(day >= period.start for day in days)
                expected = result.progress.gains[period.code]
                assert gains[-1].gain_eur == pytest.approx(expected.gain_eur)
                assert gains[-1].performance == (
                    expected.performance and pytest.approx(expected.performance)
                )


def test_the_performance_curve_starts_from_zero(
    view, session: Session, settings: Settings, etf_lot: int
) -> None:
    curve = view().curve
    for period in curve.periods:
        if period.start >= curve.points[0].day:
            assert curve.gains[period.code][0].performance == 0
        else:
            # Zero is the day before the first purchase, which app.js adds; that evening,
            # its fees already count: 10 x 80 + 2 €.
            assert (curve.points[0].day - period.start).days >= 1
            value = curve.points[0].value_eur
            assert curve.gains[period.code][0].performance == pytest.approx((value - 802) / 802)


def test_the_chart_offers_three_views(client: TestClient, etf_lot: int) -> None:
    client.post("/history")
    section = element(page(client), "history", "</section>")
    views = element(section, "chart-views", "</div>")
    assert re.findall(r">([^<>]+)</button>", views) == [
        "Valeur",
        "Performance",
        "Argent investi net",
    ]
    assert "depuis le début de la période" in section.split("Voir les chiffres")[1]
    data = json.loads(section.split('x-ref="data">')[1].split("</script>")[0])
    assert set(data["gains"]) == set(PERIODS)
    assert len(data["gains"]["all"]) == len(data["points"])


def test_the_contributions_explain_how_employer_shares_count(
    client: TestClient, session: Session, settings: Settings, pea: Envelope
) -> None:
    def explanation(url: str = "/") -> str:
        client.post("/history")
        section = element(page(client, url), "history", "</section>")
        tips = re.findall(r'data-tip="([^"]*)"', section)
        tips = [tip for tip in tips if tip.startswith("Ce que vous avez mis")]
        assert len(tips) == 2 and tips[0] == tips[1]  # in "Valeur" and in its own view
        return tips[0]

    add_lot(session, settings, EUR_ETF_LOT)
    assert "RSU" not in explanation() and "ESPP" not in explanation()

    add_lot(session, settings, {**MSFT_LOT_A, "origin": "rsu", "envelope_id": str(pea.id)})
    assert "Les RSU comptent à leur cours d'acquisition" in explanation()
    assert "ESPP" not in explanation()
    assert "RSU" not in explanation("/?envelope=1")  # they are in the other Envelope


def test_negative_contributions_are_explained_in_words(
    client: TestClient, session: Session, settings: Settings
) -> None:
    lot = add_lot(session, settings, {**EUR_ETF_LOT, "fees": "0"})
    client.post("/history")
    assert "Vos ventes vous ont déjà rendu" not in page(client)

    bought = session.get(Transaction, lot)
    paid = bought.quantity * bought.unit_price
    sell(session, lot, {**ETF_SALE, "quantity": "1", "unit_price": "5000", "fees": "0"})
    text = f"rendu {format_money(5000 - paid)} de plus que vos achats n'ont coûté."
    assert text in element(page(client), "history", "</section>")

    client.cookies.set("pecule_private", "1")
    hidden = element(page(client), "history", "</section>")
    assert "rendu ••• de plus" in hidden and text not in hidden
