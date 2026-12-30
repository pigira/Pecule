"""Fees in units through the app: the import and its preview, the export, the pages, the reports and
the other forms. Fictional data only."""

import csv
import re
from datetime import date, datetime, timedelta
from html import unescape
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.main import create_app
from app.models import DividendEvent, Envelope, FxRate, PriceHistory, Transaction, UnitFee
from app.services import backfill, curves, dutch_report, expected, pricing, tax_report
from app.timeutil import freeze_today, utc_now
from tests.conftest import (
    BASE_URL,
    MANUAL_FUND_LOT,
    MSFT,
    OVERSOLD,
    Importer,
    add_lot,
    assert_the_total_gain_adds_up,
    sell,
    text_of,
)
from tests.test_recorded_splits_app import HEADER, SPLIT, figures_of, on_the_page, row
from tests.test_round_trip import data_of, exports, figures
from tests.test_splits import NOON

BUY = row("buy", "2026-01-05", "10", "100")
FEE_DAY = date(2026, 6, 30)
FEE = row("fee_units", "2026-06-30", "0.1")
PRICED_FEE = row("fee_units", "2026-06-30", "0.1", "110")
FUND = {"isin": "ZZ000PECULE5", "ticker": "", "exchange": "", "asset_type": "fund"}


@pytest.fixture
def importer(client: TestClient) -> Importer:
    return Importer(client, "transactions")


def stored(session: Session) -> list[UnitFee]:
    session.expire_all()
    return list(session.scalars(select(UnitFee).order_by(UnitFee.fee_date, UnitFee.id)))


# ---- the import -------------------------------------------------------------------------


def test_a_fee_takes_shares_and_nothing_else(
    importer: Importer, session: Session, settings: Settings
) -> None:
    importer.run(HEADER + BUY)
    before = figures_of(session, settings)
    page = text_of(importer.preview(HEADER + FEE))
    assert "Frais en parts" in page and "10 → 9,9" in page
    assert stored(session) == []
    assert importer.run(HEADER + FEE) == 1

    view = figures_of(session, settings)
    (position,) = view.positions
    assert position.result.quantity == pytest.approx(9.9)
    assert position.result.pru_eur == pytest.approx(101.01, abs=0.005)
    assert (view.totals.cost_eur, view.realized.pl_eur, view.sales) == (pytest.approx(1000), 0, [])
    assert view.income == []
    assert view.curve.points[-1].contributions_eur == 1000
    assert view.total_gain.invested_eur == before.total_gain.invested_eur == 1000
    assert view.totals.pl_eur < before.totals.pl_eur
    assert_the_total_gain_adds_up(view)
    (lot,) = session.scalars(select(Transaction))
    assert (lot.quantity, lot.unit_price) == (10, 100)  # what was typed


def test_everything_left_is_sold_on_the_day_of_the_fee(
    importer: Importer, session: Session, settings: Settings
) -> None:
    text = HEADER + row("sell", "2026-01-05", "9.9", "101") + row("fee_units", "2026-01-05", "0.1")
    assert importer.run(text + BUY) == 3
    view = figures_of(session, settings)
    assert (view.positions, len(view.sales)) == ([], 1)
    assert view.realized.pl_eur == pytest.approx(9.9 * 101 - 1000)
    assert view.curve.points[-1].value_eur == 0


def test_a_fee_of_the_day_of_a_split_is_in_the_new_unit(
    importer: Importer, session: Session, settings: Settings
) -> None:
    text = HEADER + row("fee_units", "2026-06-08", "1") + BUY + SPLIT
    page = text_of(importer.preview(text))
    assert "10 → 600" in page and "600 → 599" in page
    assert importer.run(text) == 3
    (position,) = figures_of(session, settings).positions
    assert (position.result.quantity, position.result.cost_eur) == pytest.approx((599, 1000))


def test_a_fee_before_a_split(importer: Importer, session: Session, settings: Settings) -> None:
    importer.run(HEADER + BUY + row("fee_units", "2026-06-07", "1") + SPLIT)
    (position,) = figures_of(session, settings).positions
    assert position.result.quantity == pytest.approx(540)


@pytest.mark.parametrize(
    ("rows", "line", "reason"),
    [
        (row("fee_units", "2026-06-30", "10"), 3, "inférieures"),
        (row("fee_units", "2026-06-30", "11"), 3, "inférieures"),
        (row("fee_units", "2026-01-04", "1"), 3, "inférieures"),
        (row("fee_units", "2026-06-30", "1", exchange="PAR"), 3, "inférieures"),
        (row("fee_units", "2026-06-30", ""), 3, "quantity"),
        (row("fee_units", "2026-06-30", "0"), 3, "quantity"),
        (row("fee_units", "2026-06-30", "-1"), 3, "quantity"),
        (row("fee_units", "2026-06-30", "1", "0"), 3, "unit_price"),
        (row("fee_units", "2026-06-30", "1", "10", currency="USD"), 3, "EUR"),
        (row("fee_units", "", "1"), 3, "trade_date"),
        (row("fee_units", "2099-01-01", "1"), 3, "futur"),
        (row("fee_units", "2026-06-30", "1", isin="ZZ"), 3, "ISIN"),
        (row("fee_units", "2026-06-30", "1", ratio="2"), 3, "ratio"),
        (row("fee_units", "2026-06-30", "1", envelope=""), 3, "Compte manquant"),
        (row("sell", "2026-07-01", "9.5", "100") + row("fee_units", "2026-06-30", "1"), 3, "ouver"),
        (row("fee_units", "2026-06-30", "6") + row("fee_units", "2026-07-30", "5"), 4, "inféri"),
    ],
)
def test_refused_rows(importer: Importer, rows: str, line: int, reason: str) -> None:
    refused = importer.refused(importer.preview(HEADER + BUY + rows))
    assert refused.keys() == {line}
    assert reason in refused[line]


def test_a_fee_that_a_stored_sale_or_fee_leaves_no_room_for(importer: Importer) -> None:
    importer.run(HEADER + BUY + FEE + row("sell", "2026-07-01", "9", "100"))
    assert importer.refused(importer.preview(HEADER + row("fee_units", "2026-05-01", "0.9"))) == {}
    early = importer.refused(importer.preview(HEADER + row("fee_units", "2026-05-01", "1")))
    assert "01/07/2026" in early[2]
    # Everything sold just before the stored fee: it would find nothing left.
    importer.client.delete("/sales/2")
    all_sold = importer.refused(importer.preview(HEADER + row("sell", "2026-06-01", "10", "100")))
    assert "frais en parts du 30/06/2026" in all_sold[2]
    enough = importer.preview(HEADER + row("sell", "2026-06-01", "9.8", "100"))
    assert importer.refused(enough) == {}


def test_identical_fees_are_counted(importer: Importer, session: Session) -> None:
    page = importer.preview(HEADER + BUY + FEE + FEE)
    assert importer.counts(page)["Nouvelles lignes"] == 3
    assert "Identique à une autre ligne du fichier" in page
    assert "10 → 9,9" in text_of(page) and "9,9 → 9,8" in text_of(page)
    assert importer.run(HEADER + BUY + FEE + FEE) == 3
    assert importer.run(HEADER + BUY + FEE + FEE) == 0
    assert importer.run(HEADER + FEE + FEE + FEE) == 1
    assert importer.run(HEADER + FEE, **{"accept:2": "1"}) == 1
    assert len(stored(session)) == 4
    # Another price says it is another fee, and so does its absence.
    assert importer.run(HEADER + PRICED_FEE) == 1


def test_a_known_fee_is_left_out_in_an_unknown_account(importer: Importer) -> None:
    page = importer.preview(HEADER + BUY + row("fee_units", "2026-06-30", "1", envelope="Autre"))
    assert importer.counts(page)["Bloquées"] == 1


def test_a_foreign_fee_needs_a_rate_only_with_a_price(
    importer: Importer, session: Session, settings: Settings
) -> None:
    msft = {key: MSFT[key] for key in ("isin", "name", "asset_type", "ticker", "exchange")}
    msft["currency"] = "USD"
    importer.run(HEADER + row("buy", "2026-01-05", "10", "400", **msft))
    rates = select(FxRate).where(FxRate.rate_date == FEE_DAY)
    page = importer.preview(HEADER + row("fee_units", "2026-06-30", "0.1", **msft))
    assert "Taux EUR/USD" not in page
    assert importer.run(HEADER + row("fee_units", "2026-06-30", "0.1", **msft)) == 1
    assert session.scalars(rates).all() == []
    (fee,) = stored(session)
    assert (fee.unit_price, fee.fx_rate, fee.amount_eur) == (None, None, None)

    priced = row("fee_units", "2026-06-29", "0.1", "500", **msft)
    assert "Taux EUR/USD cherché" in importer.preview(HEADER + priced)
    assert importer.run(HEADER + priced) == 1
    fee = stored(session)[0]
    assert fee.fx_rate and fee.amount_eur == pytest.approx(50 / fee.fx_rate)


def test_private_mode_and_a_french_file(importer: Importer, session: Session) -> None:
    text = (HEADER + BUY + row("fee_units", "30/06/2026", "0x25", "110")).replace(",", ";")
    assert importer.run(text.replace("0x25", "0,25")) == 2
    (fee,) = stored(session)
    assert (fee.quantity, fee.amount_eur) == (0.25, 27.5)
    importer.client.cookies.set("pecule_private", "1")
    page = text_of(importer.preview(HEADER + row("fee_units", "2026-07-31", "0.35")))
    assert "→" in page and "0,35" not in page and "9,75" not in page


# ---- the export -------------------------------------------------------------------------


def test_the_export_holds_the_fees(importer: Importer, client: TestClient) -> None:
    importer.run(HEADER + BUY + FEE + row("fee_units", "2026-07-31", "0.2", "110"))
    _, first, second = csv.DictReader(client.get("/export/transactions.csv").text.splitlines())
    assert (first["type"], first["quantity"], first["unit_price"]) == ("fee_units", "0.1", "")
    assert (first["fees"], first["fx_rate"], first["origin"]) == ("", "", "")
    assert (second["trade_date"], second["unit_price"]) == ("2026-07-31", "110.0")
    assert second["envelope"] == "Compte par défaut"
    assert first["transaction_id"] != second["transaction_id"]


@pytest.mark.usefixtures("stopped_clock")
def test_the_round_trip_with_fees(
    client: TestClient, importer: Importer, settings: Settings, tmp_path: Path, pea: Envelope
) -> None:
    fund = {**FUND, "envelope": "PEA"}
    importer.run(
        HEADER + BUY + FEE + FEE + SPLIT
        + row("sell", "2026-06-30", "100", "2")
        + row("buy", "2026-01-05", "100", "10", **fund)
        + row("fee_units", "2026-03-31", "1", "11", **fund)
        + row("fee_units", "2026-03-31", "1", "11", **fund)
    )  # fmt: skip
    client.post("/assets/2/price", data={"price": "12"})
    files = exports(client)
    assert files["transactions"].count(",fee_units,") == 4
    assert importer.run(files["transactions"]) == 0

    empty = create_app(settings.model_copy(update={"database_url": f"sqlite:///{tmp_path}/e.db"}))
    with TestClient(empty, base_url=BASE_URL) as other:
        text = files["transactions"]
        envelopes = Importer(other, "envelopes")
        envelopes.run(files["envelopes"])
        page = Importer(other, "transactions").preview(text)
        assert "Identique à une autre ligne" not in page  # their ids tell them apart
        assert Importer(other, "transactions").run(text) == len(data_of(text))
        assert Importer(other, "transactions").run(text) == 0
        assert data_of(other.get("/export/transactions.csv").text) == data_of(text)
        for url in ("/", "/ventes", "/assets/2"):
            assert figures(other, url) == figures(client, url), url


# ---- prices -------------------------------------------------------------------------------


def test_the_price_of_a_fee_is_not_a_known_price(
    importer: Importer, session: Session, settings: Settings
) -> None:
    importer.run(
        HEADER + row("buy", "2026-01-05", "10", "100", **FUND)
        + row("fee_units", "2026-06-30", "1", "500", **FUND)
    )  # fmt: skip
    view = figures_of(session, settings)
    values = {point.day: point.value_eur for point in view.curve.points}
    assert values[FEE_DAY - timedelta(days=1)] == pytest.approx(1000)
    assert values[FEE_DAY] == pytest.approx(900)  # falls by the share taken, on that day
    asset = view.positions[0].asset
    assert [trade.day for trade in curves.market_prices(asset)] == [date(2026, 1, 5)]
    assert session.scalars(select(PriceHistory)).all() == []


def test_no_close_is_asked_for_the_day_of_a_fee(
    app: FastAPI, importer: Importer, session: Session, settings: Settings
) -> None:
    importer.run(HEADER + BUY + FEE)
    gaps = backfill.find_gaps(session, settings, NOON)
    days = [gap.trade_days for gap in gaps if gap.key[0] == "price"]
    assert days == [frozenset({date(2026, 1, 5)})]


def test_a_dividend_is_expected_on_the_shares_left(
    importer: Importer, session: Session, settings: Settings
) -> None:
    importer.run(HEADER + BUY + row("fee_units", "2026-06-30", "1"))
    session.add(
        DividendEvent(
            asset_id=1, ex_date=date(2026, 5, 14), amount_per_share=3, currency="EUR",
            fetched_at=utc_now(),
        )
    )  # fmt: skip
    session.commit()
    session.expire_all()
    (planned,) = expected.build(session, settings, NOON).plan
    assert planned.amount_eur == pytest.approx(27)


# ---- the tax reports ------------------------------------------------------------------------


def test_a_fee_is_not_among_the_sales(
    importer: Importer, client: TestClient, session: Session, settings: Settings
) -> None:
    session.scalars(select(Envelope)).one().country = "FR"
    session.commit()
    rows = BUY + PRICED_FEE + row("sell", "2026-07-01", "9.9", "110")
    importer.run(HEADER + rows.replace("2026", "2025"))
    freeze_today(date(2027, 2, 1))
    session.expire_all()
    page = client.get("/ventes").text
    assert "1 vente," in text_of(page) and "Frais en parts" not in page
    (sale,) = tax_report.build(session, settings, "fr", 2025).sales
    assert sale.sale.quantity == 9.9
    assert sale.result.gain_eur == pytest.approx(9.9 * 110 - 1000)
    assert sale.realized_pl_eur == pytest.approx(9.9 * 110 - 1000)
    # It raises the average price, without a line of its own: neither in the file nor on the page.
    text = client.get("/fiscalite/rapport.csv?country=fr&year=2025").text
    kinds = [line.split(",")[0] for line in text.splitlines()[1:]]
    assert kinds == ["sale", "average_purchase"]
    report = client.get("/fiscalite?country=fr&year=2025").text
    assert "Calcul du prix moyen" in report and "Frais en parts" not in report


def test_a_year_with_a_fee_alone_has_no_sale(
    importer: Importer, client: TestClient, session: Session, settings: Settings
) -> None:
    session.scalars(select(Envelope)).one().country = "FR"
    session.commit()
    importer.run(HEADER + (BUY + PRICED_FEE).replace("2026", "2025"))
    freeze_today(date(2027, 2, 1))
    session.expire_all()
    report = tax_report.build(session, settings, "fr", 2025)
    assert (report.sales, report.boxes) == ([], [])
    assert "Frais en parts" not in client.get("/fiscalite?country=fr&year=2025").text


def test_the_dutch_actual_return_is_lower_by_the_fee(
    importer: Importer, session: Session, settings: Settings
) -> None:
    importer.run(HEADER + BUY.replace("2026", "2025") + row("fee_units", "2026-06-30", "1", "115"))
    freeze_today(date(2027, 2, 1))
    for day, price in ((date(2025, 12, 31), 110.0), (date(2026, 12, 31), 120.0)):
        pricing.store_price(session, 1, day, price, "mock", datetime(2026, 12, 31, 20))
    session.commit()
    session.expire_all()
    report = dutch_report.build(session, settings, "nl", 2026)
    (position,) = report.positions
    assert (position.start.value_eur, position.end.value_eur) == pytest.approx((1100, 1080))
    assert (position.bought_eur, position.sold_eur) == (0, 0)
    assert report.actual.changes_eur == pytest.approx(-20)


# ---- the page of the Asset, and the other forms ---------------------------------------------


def test_the_fee_is_in_the_history_and_can_be_deleted(
    importer: Importer, client: TestClient, session: Session
) -> None:
    importer.run(HEADER + BUY + FEE + row("fee_units", "2026-07-31", "0.2", "110"))
    page = client.get("/assets/1").text
    section = text_of(page.split('id="fees-title"')[1].split("</section>")[0])
    assert "31/07/2026 −0,2 soit 22,00 € Compte par défaut" in section
    assert "30/06/2026 −0,1 Compte par défaut" in section
    assert "9,7 sur 10" in text_of(page)
    url = re.search(r'hx-delete="(/unit-fees/\d+)"', page)[1]
    assert "31/07/2026" in unescape(page.split(url)[1][:600])  # hx-confirm

    answer = on_the_page(client, url)
    assert answer.status_code == 200
    assert "9,9 sur 10" in text_of(answer.text)
    assert "31/07/2026" not in text_of(answer.text.split('id="fees-title"')[1])
    assert "supprim" in unescape(str(answer.headers) + answer.text)
    (left,) = stored(session)
    assert left.fee_date == FEE_DAY
    assert on_the_page(client, url).status_code == 404
    answer = on_the_page(client, f"/unit-fees/{left.id}")
    assert 'id="fees-title"' not in answer.text and "10 sur 10" in text_of(answer.text)


def test_private_mode_hides_a_fee(importer: Importer, client: TestClient) -> None:
    importer.run(HEADER + BUY + row("fee_units", "2026-07-31", "0.35", "110"))
    client.cookies.set("pecule_private", "1")
    section = client.get("/assets/1").text.split('id="fees-title"')[1].split("</section>")[0]
    assert "31/07/2026" in section
    assert "0,35" not in section and "38,5" not in section


def test_many_fees_are_folded(importer: Importer, client: TestClient) -> None:
    days = [f"2026-0{month}-{day}" for month in (2, 3, 4) for day in (10, 11, 12, 13)]
    importer.run(HEADER + BUY + "".join(row("fee_units", day, "0.01") for day in days))
    page = client.get("/assets/1").text
    assert page.count('hx-delete="/unit-fees/') == 12
    assert "Voir les 2 autres" in text_of(page)


def test_what_a_fee_needs_cannot_be_taken_away(
    importer: Importer, client: TestClient, session: Session, settings: Settings, pea: Envelope
) -> None:
    """Its purchase, deleted, reduced, postponed or moved; and everything sold before it."""
    fund = {**MANUAL_FUND_LOT, "trade_date": "05/01/2026", "quantity": "10", "unit_price": "100"}
    lot = add_lot(session, settings, fund)
    importer.run(HEADER + row("fee_units", "2026-06-30", "2", **FUND))
    refusal = text_of(on_the_page(client, f"/lots/{lot}").text)
    assert "Modification refusée : les frais en parts du 30/06/2026" in refusal
    for change in (
        {"quantity": "2"}, {"trade_date": "01/07/2026"}, {"envelope_id": str(pea.id)}
    ):  # fmt: skip
        answer = client.post(f"/lots/{lot}", data={**fund, **change}, follow_redirects=False)
        assert answer.status_code == 422, change
        assert "frais en parts du 30/06/2026" in unescape(answer.text)
    sale = {"trade_date": "01/06/2026", "unit_price": "100"}
    url = "/sales?asset_id=1&envelope_id=1"
    answer = client.post(url, data={**sale, "quantity": "8"}, follow_redirects=False)
    assert answer.status_code == 422 and "frais en parts" in unescape(answer.text)
    # The limit of a Sale after the fee is what the fee left.
    late = {**sale, "trade_date": "01/07/2026"}
    answer = client.post(url, data={**late, "quantity": "8.1"}, follow_redirects=False)
    assert answer.status_code == 422 and OVERSOLD in unescape(answer.text)
    assert client.post(url, data={**late, "quantity": "8"}, follow_redirects=False).is_redirect
    assert len(stored(session)) == 1


def test_a_split_that_a_fee_needs_stays(
    importer: Importer, client: TestClient, session: Session
) -> None:
    importer.run(HEADER + BUY + SPLIT + row("fee_units", "2026-06-30", "20"))
    refusal = text_of(on_the_page(client, "/splits/1").text)
    assert "Modification refusée : les frais en parts du 30/06/2026" in refusal
    client.cookies.set("pecule_private", "1")
    refusal = text_of(on_the_page(client, "/splits/1").text)
    assert "Modification refusée" in refusal and "quantité 20" not in refusal
    grouping = importer.preview(HEADER + row("split", "2026-06-20", ratio="0.01"))
    assert "frais en parts du 30/06/2026" in importer.refused(grouping)[2]


def test_a_sale_deleted_gives_its_shares_back_to_the_fee(
    importer: Importer, client: TestClient, session: Session, settings: Settings
) -> None:
    importer.run(HEADER + BUY + row("sell", "2026-06-01", "5", "110") + FEE)
    sale = session.scalars(select(Transaction).where(Transaction.is_sale)).one()
    assert on_the_page(client, f"/sales/{sale.id}").status_code == 200
    (position,) = figures_of(session, settings).positions
    assert (position.result.quantity, position.result.cost_eur) == pytest.approx((9.9, 1000))
    lot = session.scalars(select(Transaction)).one()
    sell(session, lot.id, {"trade_date": "30/06/2026", "quantity": "9.9", "unit_price": "101"})
    assert figures_of(session, settings).positions == []
    # The fee of a Closed position still shows on its page.
    assert "Frais en parts" in client.get("/assets/1").text


def test_in_english(importer: Importer, client: TestClient) -> None:
    importer.run(HEADER + BUY + row("fee_units", "2026-07-31", "2", "110"))
    client.cookies.set("pecule_language", "en")
    text = text_of(client.get("/assets/1").text)
    assert "Fees in units" in text and "−2 i.e. €220.00" in text
    preview = text_of(importer.preview(HEADER + row("fee_units", "2026-08-31", "1")))
    assert "Fees in units" in preview and "8 → 7" in preview
