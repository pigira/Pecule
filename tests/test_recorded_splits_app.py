"""Recorded Share splits through the app: the import and its preview, the export, the pages, the
reports, the past prices and the refreshes. Fictional data only."""

import csv
import re
from dataclasses import replace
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
from app.models import (
    Asset,
    DividendEvent,
    Envelope,
    Income,
    PriceHistory,
    RecordedSplit,
    ShareSplitEvent,
    Transaction,
)
from app.providers.base import PriceSeries, Quote, ShareSplit
from app.providers.mock import MockFxProvider, MockProvider
from app.services import backfill, dutch_report, expected, pricing, tax_report
from app.services import lots as lot_service
from app.services.portfolio import PortfolioView, build_portfolio
from app.timeutil import freeze_today, utc_now
from tests.conftest import (
    BASE_URL,
    EUR_ETF_LOT,
    MANUAL_FUND_LOT,
    Importer,
    add_lot,
    assert_the_total_gain_adds_up,
    lot_form,
    sell,
    text_of,
)
from tests.test_round_trip import data_of, exports, figures, import_income, restore
from tests.test_splits import NOON, Prices, quoted

SPLIT_DAY = date(2026, 6, 8)
SOON_AFTER = datetime(2026, 6, 29, 11, 0)  # while the curve still has a point a day
COLUMNS = (
    "isin,name,asset_type,ticker,exchange,currency,type,trade_date,quantity,unit_price,fees,"
    "envelope,ratio"
)
HEADER = COLUMNS + "\n"
ETF = {"isin": EUR_ETF_LOT["isin"], "name": "ETF Démo", "asset_type": "etf", "ticker": "IWDA.AS"}
ETF |= {"exchange": "AMS", "currency": "EUR"}


def row(kind: str, day: str, quantity: str = "", price: str = "", **changes: str) -> str:
    values = {**ETF, "type": kind, "trade_date": day, "quantity": quantity, "unit_price": price}
    values |= {"envelope": "" if kind == "split" else "Compte par défaut", **changes}
    return ",".join(values.get(name, "") for name in COLUMNS.split(",")) + "\n"


BUY = row("buy", "2026-01-05", "2", "300")
SPLIT = row("split", "2026-06-08", ratio="60")


@pytest.fixture
def importer(client: TestClient) -> Importer:
    return Importer(client, "transactions")


def record(session: Session, isin: str = ETF["isin"], ratio: float = 60, day=SPLIT_DAY) -> int:
    """Straight in the database."""
    split = None
    for asset in session.scalars(select(Asset).where(Asset.isin == isin)):
        split = RecordedSplit(asset=asset, split_date=day, ratio=ratio)
        session.add(split)
    session.commit()
    return split.id


def recorded(session: Session) -> list[tuple[date, float]]:
    session.expire_all()
    rows = session.scalars(select(RecordedSplit).order_by(RecordedSplit.split_date))
    return [(split.split_date, split.ratio) for split in rows]


def figures_of(session: Session, settings: Settings, now: datetime = NOON) -> PortfolioView:
    session.expire_all()
    return build_portfolio(session, settings, now)


# ---- the import -------------------------------------------------------------------------


def test_a_split_multiplies_the_shares_and_nothing_else(
    importer: Importer, session: Session, settings: Settings
) -> None:
    importer.run(HEADER + BUY)
    before = figures_of(session, settings)
    page = importer.preview(HEADER + SPLIT)
    assert "2 → 120" in text_of(page)
    assert recorded(session) == []
    assert importer.run(HEADER + SPLIT) == 1
    assert recorded(session) == [(SPLIT_DAY, 60)]

    view = figures_of(session, settings)
    (position,) = view.positions
    assert (position.result.quantity, position.result.pru_eur) == (120, 5)
    assert (view.totals.cost_eur, view.realized.pl_eur) == (600, 0)
    for result in (before, view):
        assert result.curve.points[-1].contributions_eur == 600
    assert_the_total_gain_adds_up(view)
    (lot,) = session.scalars(select(Transaction))
    assert (lot.quantity, lot.unit_price) == (2, 300)  # what was typed


def test_a_split_brings_no_money_to_an_exit_taxed_envelope(
    importer: Importer, session: Session, settings: Settings, pea: Envelope
) -> None:
    """What was invested there is the highest level of the Net contributions: 600, all along."""
    importer.run(HEADER + BUY.replace("Compte par défaut", "PEA") + SPLIT)
    importer.run(HEADER + row("sell", "2026-07-01", "60", "6", envelope="PEA"))
    view = figures_of(session, settings)
    assert view.curve.points[-1].contributions_eur == 600 - 360
    assert view.progress.gains["all"].invested_eur == 600
    assert_the_total_gain_adds_up(view)


def test_the_whole_history_in_one_file(
    importer: Importer, session: Session, settings: Settings
) -> None:
    """In any order. A Sale before the split, a purchase and a Sale on its day."""
    text = (
        HEADER
        + SPLIT
        + row("sell", "2026-06-08", "130", "6")
        + row("buy", "2026-06-08", "70", "5.5")
        + row("sell", "2026-06-05", "1", "320")
        + BUY
    )
    assert importer.refused(importer.preview(text)) == {}
    assert "1 → 60" in text_of(importer.preview(text))
    assert importer.run(text) == 5
    view = figures_of(session, settings)
    assert view.positions == []
    after, before = view.sales
    assert before.result.pl_eur == pytest.approx(20)
    assert after.result.pl_eur == pytest.approx(130 * 6 - 300 - 70 * 5.5)


def test_a_sale_is_judged_in_the_unit_of_its_day(importer: Importer) -> None:
    text = HEADER + BUY + SPLIT
    enough = row("sell", "2026-06-08", "120", "6")
    assert importer.refused(importer.preview(text + enough)) == {}
    assert importer.refused(importer.preview(text + row("sell", "2026-06-08", "121", "6"))).keys() \
        == {4}  # fmt: skip
    # Sold after the split, nothing is left for the one before.
    early = row("sell", "2026-06-05", "1", "320")
    assert importer.refused(importer.preview(text + early + enough)).keys() == {5}
    assert importer.refused(importer.preview(HEADER + BUY + enough)).keys() == {3}


def test_a_later_stored_sale_limits_an_earlier_one_across_the_split(
    importer: Importer, session: Session
) -> None:
    importer.run(HEADER + BUY + SPLIT + row("sell", "2026-07-01", "60", "6"))
    half = importer.preview(HEADER + row("sell", "2026-06-01", "1", "310"))
    assert importer.refused(half) == {}
    more = importer.preview(HEADER + row("sell", "2026-06-01", "1.01", "310"))
    assert "01/07/2026" in importer.refused(more)[2]


@pytest.mark.parametrize(
    ("rows", "line", "reason"),
    [
        (row("split", "2026-06-08"), 3, "ratio"),
        (row("split", "2026-06-08", ratio="0"), 3, "ratio"),
        (row("split", "2026-06-08", ratio="-2"), 3, "ratio"),
        (row("split", "2026-06-08", ratio="1"), 3, "ratio"),
        (row("split", "", ratio="60"), 3, "trade_date"),
        (row("split", "2099-01-01", ratio="60"), 3, "futur"),
        (row("split", "2026-06-08", ratio="60", isin="ZZ"), 3, "ISIN"),
        (row("buy", "2026-06-09", "1", "5", ratio="60"), 3, "ratio"),
        (row("split", "2026-01-04", ratio="60"), 3, "détenu"),
        (row("split", "2026-06-08", ratio="60", exchange="PAR"), 3, "détenu"),
        (row("sell", "2026-05-01", "2", "310") + SPLIT, 4, "détenu"),
        (SPLIT + row("split", "2026-06-08", ratio="50"), 4, "60"),
    ],
)
def test_refused_rows(importer: Importer, rows: str, line: int, reason: str) -> None:
    refused = importer.refused(importer.preview(HEADER + BUY + rows))
    assert refused.keys() == {line}
    assert reason in refused[line]


def test_a_split_on_the_day_of_the_first_purchase_multiplies_nothing(
    importer: Importer, session: Session, settings: Settings
) -> None:
    text = HEADER + BUY + row("split", "2026-01-05", ratio="60")
    page = importer.preview(text)
    assert importer.refused(page) == {}
    shown = text_of(page)
    assert "Compte par défaut : 2, achat du jour déjà dans la nouvelle unité" in shown
    assert "→" not in shown and "compterait deux fois" not in shown
    assert importer.run(text) == 2
    (position,) = figures_of(session, settings).positions
    assert (position.result.quantity, position.result.cost_eur) == (2, 600)
    assert recorded(session) == [(date(2026, 1, 5), 60)]


def test_the_preview_tells_the_shares_of_the_day_from_those_held_before(
    importer: Importer, pea: Envelope
) -> None:
    text = HEADER + BUY + row("buy", "2026-06-08", "5", "6") + SPLIT
    text += row("buy", "2026-06-08", "7", "6", envelope="PEA")
    page = importer.preview(text)
    assert importer.refused(page) == {}
    shown = text_of(page)
    assert "Compte par défaut : 2 → 120" in shown
    assert "Compte par défaut : 5, achat du jour déjà dans la nouvelle unité" in shown
    assert "PEA : 7, achat du jour déjà dans la nouvelle unité" in shown
    assert "compterait deux fois" in shown


def test_a_sale_of_everything_before_a_split_may_leave_a_rounding_residue(
    importer: Importer, pea: Envelope
) -> None:
    """In the last unit, the tolerance of the day of the Sale is 60 times that of the split. The
    other account is there for the split to find shares."""
    text = HEADER + BUY + row("sell", "2026-06-01", "2.000000005", "310")
    text += row("buy", "2026-01-05", "1", "300", envelope="PEA") + SPLIT
    assert importer.refused(importer.preview(text)) == {}


def test_a_split_already_there_or_repeated_cannot_be_ticked(
    importer: Importer, session: Session
) -> None:
    assert importer.counts(importer.preview(HEADER + BUY + SPLIT + SPLIT)) == {
        "Nouvelles lignes": 2,
        "Doublons dans le fichier": 1,
        "Bloquées": 0,
        "Refusées": 0,
        "Déjà présentes": 0,
    }
    assert importer.run(HEADER + BUY + SPLIT + SPLIT, **{"accept:4": "1"}) == 2
    page = importer.preview(HEADER + SPLIT, **{"accept:2": "1"})
    assert importer.counts(page)["Déjà présentes"] == 1
    assert "accept:" not in page
    assert importer.run(HEADER + SPLIT, **{"accept:2": "1"}) == 0
    other = importer.preview(HEADER + row("split", "2026-06-08", ratio="30"))
    assert "60" in importer.refused(other)[2]
    assert recorded(session) == [(SPLIT_DAY, 60)]


def test_a_grouping_that_leaves_a_stored_sale_short_is_refused(
    importer: Importer, session: Session
) -> None:
    importer.run(HEADER + BUY + row("sell", "2026-07-01", "2", "310"))
    refused = importer.refused(importer.preview(HEADER + row("split", "2026-06-08", ratio="0.5")))
    assert "01/07/2026" in refused[2]


def test_every_account_that_holds_the_asset_is_shown_and_follows(
    importer: Importer, session: Session, settings: Settings, pea: Envelope
) -> None:
    importer.run(HEADER + BUY + row("buy", "2026-02-02", "3", "310", envelope="PEA"))
    text = text_of(importer.preview(HEADER + SPLIT))
    assert "Compte par défaut : 2 → 120" in text
    assert "PEA : 3 → 180" in text
    importer.run(HEADER + SPLIT)
    (position,) = figures_of(session, settings).positions
    assert [quantity for _, quantity in position.open_quantities] == [120, 180]
    # A purchase of before the split in a new account follows it as well.
    client = importer.client
    client.post("/settings/envelopes", data={"name": "Autre", "envelope_type": "cto"})
    text = HEADER + row("buy", "2026-03-02", "1", "310", envelope="Autre")
    text += row("sell", "2026-07-01", "60", "6", envelope="Autre")
    assert importer.run(text) == 2


def test_private_mode_hides_the_quantities_of_a_split(importer: Importer) -> None:
    importer.client.cookies.set("pecule_private", "1")
    page = text_of(importer.preview(HEADER + BUY + SPLIT))
    assert "→" in page and "120" not in page


def test_an_older_export_without_the_column(importer: Importer) -> None:
    older = "\n".join(line.rpartition(",")[0] for line in (HEADER + BUY).splitlines()) + "\n"
    assert "ratio" not in older
    assert importer.run(older) == 1
    without = "\n".join(line.rpartition(",")[0] for line in (HEADER + SPLIT).splitlines())
    assert "ratio" in importer.refused(importer.preview(without))[2]


def test_a_french_file(importer: Importer, session: Session) -> None:
    text = (HEADER + BUY + row("split", "08/06/2026", ratio="1x5")).replace(",", ";")
    assert importer.run(text.replace("1x5", "1,5")) == 2
    assert recorded(session) == [(SPLIT_DAY, 1.5)]


# ---- the export -------------------------------------------------------------------------


def test_the_export_holds_the_recorded_splits_only(
    client: TestClient, session: Session, settings: Settings, etf_lot: int
) -> None:
    record(session, ratio=60)
    session.add(ShareSplitEvent(asset_id=1, ex_date=date(2025, 3, 3), ratio=4))
    session.commit()
    text = client.get("/export/transactions.csv").text
    assert text.splitlines()[0].endswith(",typed_prices,ratio")
    purchase, split = csv.DictReader(text.splitlines())
    assert purchase["ratio"] == ""
    assert (split["type"], split["trade_date"], split["ratio"]) == ("split", "2026-06-08", "60.0")
    assert (split["isin"], split["envelope"], split["quantity"]) == (ETF["isin"], "", "")


@pytest.mark.usefixtures("stopped_clock")
def test_the_round_trip_with_a_split(
    app: FastAPI,
    client: TestClient,
    session: Session,
    settings: Settings,
    tmp_path: Path,
    pea: Envelope,
) -> None:
    importer = Importer(client, "transactions")
    fund = {**MANUAL_FUND_LOT, "exchange": "", "trade_date": "05/01/2026"}
    lot = add_lot(session, settings, {**fund, "quantity": "2", "unit_price": "300"})
    fund_id = session.get(Transaction, lot).asset_id
    record(session, MANUAL_FUND_LOT["isin"])
    sell(session, lot, {"trade_date": "01/07/2026", "quantity": "30", "unit_price": "6"})
    for day, price in ((date(2026, 3, 2), 303.0), (date(2026, 7, 1), 5.1)):
        pricing.store_price(session, fund_id, day, price, "manual", utc_now())
    session.commit()
    importer.run(
        HEADER + BUY + row("buy", "2026-02-02", "3", "310", envelope="PEA") + SPLIT
        + row("sell", "2026-06-08", "60", "6")
    )  # fmt: skip
    income = (
        "date_paiement;compte;type;titre;isin;devise;brut;retenue;net;parts_reinvesties;"
        "valeur_liquidative;source\n"
        f"2026-05-14;PEA;dividende_reinvesti;ETF;{ETF['isin']};EUR;31.00;0;31.00;0.1;310;test\n"
    )
    assert import_income(client, income) == 1
    files = exports(client)
    assert files["transactions"].count(",split,") == 2
    assert importer.run(files["transactions"]) == 0

    empty = create_app(settings.model_copy(update={"database_url": f"sqlite:///{tmp_path}/e.db"}))
    with TestClient(empty, base_url=BASE_URL) as other:
        # The purchase of a Reinvested dividend comes back with the transactions, and its Income
        # is then attached to it.
        restore(files, other)
        assert data_of(other.get("/export/transactions.csv").text) == data_of(files["transactions"])
        assert figures(other, "/") == figures(client, "/")
        assert figures(other, "/ventes") == figures(client, "/ventes")


# ---- past prices and refreshes ----------------------------------------------------------


class SplitMarket(Prices):
    """Where the split of 60 really took place on SPLIT_DAY: `quoted` before it, 60 times less from
    it on. A provider divides the closes of before, so that all of its own are divided."""

    def get_quote(self, ticker: str) -> Quote:
        quote = super().get_quote(ticker)
        return replace(quote, price=quote.price / 60)

    def get_history(self, ticker: str, start: date, end: date) -> PriceSeries:
        # Those of the mock follow its quote: already divided.
        return MockProvider.get_history(self, ticker, start, end)


@pytest.fixture
def refreshed(app: FastAPI, session: Session, settings: Settings):
    def build(*published: ShareSplit, now: datetime = NOON) -> PortfolioView:
        prices, rates = SplitMarket(*published), MockFxProvider(NOON.date())
        pricing.refresh_all(session, prices, rates, settings, now=now)
        backfill.run(app.state.session_factory, prices, rates, settings, now)
        return figures_of(session, settings, now)

    return build


def daily_values(view: PortfolioView) -> dict[date, float]:
    first, last = SPLIT_DAY - timedelta(days=40), SPLIT_DAY + timedelta(days=40)
    return {p.day: p.value_eur for p in view.curve.points if first <= p.day <= last}


@pytest.mark.parametrize("days_apart", [-3, 0, 3])
def test_the_past_values_are_those_of_corrected_purchases(
    refreshed, session: Session, settings: Settings, days_apart: int
) -> None:
    """With the closes of the provider, whichever day it dates the split on."""
    bought = date(2026, 1, 5)
    typed = {**EUR_ETF_LOT, "trade_date": "05/01/2026", "fees": "0"}
    lot = add_lot(
        session, settings, {**typed, "quantity": "2", "unit_price": f"{quoted(bought):.4f}"}
    )
    split = record(session)
    published = ShareSplit(SPLIT_DAY + timedelta(days=days_apart), 60)
    recorded_view = refreshed(published, now=SOON_AFTER)
    values = daily_values(recorded_view)
    assert len(values) > 15
    today = SOON_AFTER.date()
    for day, value in values.items():
        assert value == pytest.approx(2 * quoted(day), rel=1e-3) or day == today, day

    session.delete(session.get(RecordedSplit, split))
    session.commit()
    session.expire_all()
    corrected = {"quantity": "120", "unit_price": f"{quoted(bought) / 60:.6f}"}
    row_ = session.get(Transaction, lot)
    lot_service.update_lot(session, row_, lot_form({**typed, **corrected}), settings)
    view = figures_of(session, settings, SOON_AFTER)
    corrected_values = daily_values(view)
    assert corrected_values.keys() == values.keys()
    for day, value in corrected_values.items():
        assert value == pytest.approx(values[day], rel=1e-3), day
    assert view.totals.cost_eur == pytest.approx(recorded_view.totals.cost_eur, abs=0.01)


def typed_fund(session: Session, settings: Settings, quantity: str, price: str) -> int:
    fund = {**MANUAL_FUND_LOT, "trade_date": "05/01/2026", "fees": "0"}
    lot = add_lot(session, settings, {**fund, "quantity": quantity, "unit_price": price})
    asset_id = session.get(Transaction, lot).asset_id
    session.query(PriceHistory).filter_by(asset_id=asset_id).delete()
    pricing.store_price(session, asset_id, SPLIT_DAY, 5.1, "manual", utc_now())
    session.commit()
    return asset_id


def test_typed_prices_across_a_split_are_those_of_corrected_purchases(
    session: Session, settings: Settings
) -> None:
    """300 typed in January, 5.10 on Monday 8 June, the day of the split: 306 just before, on the
    same line as if all had been typed in one unit. Not 7.05."""
    asset_id = typed_fund(session, settings, "2", "300")
    record(session, MANUAL_FUND_LOT["isin"])
    # A week later: "1S" starts on the Friday before the split.
    week_later = datetime(2026, 6, 12, 11, 0)
    values = daily_values(figures_of(session, settings, week_later))
    friday = SPLIT_DAY - timedelta(days=3)
    assert values[friday] == pytest.approx(2 * (300 + 6 * 151 / 154))  # 305.88
    assert values[SPLIT_DAY] == pytest.approx(612)

    session.query(RecordedSplit).delete()
    (lot,) = session.scalars(select(Transaction).where(Transaction.asset_id == asset_id))
    lot.quantity, lot.unit_price = 120, 5
    session.commit()
    corrected = daily_values(figures_of(session, settings, week_later))
    assert corrected.keys() == values.keys()
    for day, value in corrected.items():
        assert values[day] == pytest.approx(value), day


def test_a_price_typed_before_the_split_is_carried_over_it(
    session: Session, settings: Settings
) -> None:
    fund = {**MANUAL_FUND_LOT, "trade_date": "05/01/2026", "quantity": "2", "unit_price": "300"}
    lot = add_lot(session, settings, fund)
    asset_id = session.get(Transaction, lot).asset_id
    session.query(PriceHistory).filter_by(asset_id=asset_id).delete()
    session.commit()
    record(session, MANUAL_FUND_LOT["isin"])
    (position,) = figures_of(session, settings).positions
    assert position.result.value_eur == pytest.approx(600)  # no price: that of the purchase
    pricing.store_price(session, asset_id, date(2026, 6, 1), 306, "manual", utc_now())
    session.commit()
    (position,) = figures_of(session, settings).positions
    assert position.result.value_eur == pytest.approx(612)


def test_a_refresh_and_another_ticker_keep_the_split(
    refreshed, session: Session, settings: Settings, etf_lot: int
) -> None:
    record(session)
    refreshed(ShareSplit(SPLIT_DAY, 60))
    refreshed(now=NOON + timedelta(days=1))  # no longer published
    assert session.scalars(select(ShareSplitEvent)).all() == []
    assert recorded(session) == [(SPLIT_DAY, 60)]
    lot = session.get(Transaction, etf_lot)
    lot_service.update_lot(session, lot, lot_form({**EUR_ETF_LOT, "ticker": "EUNL.DE"}), settings)
    assert session.get(Transaction, etf_lot).asset.ticker == "EUNL.DE"
    assert recorded(session) == [(SPLIT_DAY, 60)]


# ---- dividends --------------------------------------------------------------------------


def test_a_past_dividend_is_expected_in_the_unit_of_its_amount(
    session: Session, settings: Settings, etf_lot: int
) -> None:
    """The provider rewrites 3 EUR per share as 0.05: on 10 shares of then, 600 of now."""
    record(session)
    for ex_date in (date(2026, 5, 14), date(2026, 9, 14)):
        session.add(
            DividendEvent(
                asset_id=1, ex_date=ex_date, amount_per_share=0.05, currency="EUR",
                fetched_at=utc_now(),
            )
        )  # fmt: skip
    envelope = session.scalars(select(Envelope)).first()
    session.add(
        Income(
            envelope=envelope, title="x", type="interet", pay_date=date(2026, 1, 5), gross=1,
            withholding=0, net=1, currency="EUR", source="test", lot_created=False,
        )
    )  # fmt: skip
    session.commit()
    session.expire_all()
    view = expected.build(session, settings, NOON)
    amounts = {row.dividend.ex_date: row.amount_eur for row in view.pending}
    assert amounts[date(2026, 5, 14)] == pytest.approx(30)
    assert amounts[date(2026, 9, 14)] == pytest.approx(30)


def test_a_reinvested_dividend_follows(
    importer: Importer, client: TestClient, session: Session, settings: Settings
) -> None:
    importer.run(HEADER + BUY)
    assert import_income(client, (
        "date_paiement;compte;type;titre;isin;devise;brut;retenue;net;parts_reinvesties;"
        "valeur_liquidative;source\n"
        f"2026-05-14;Compte par défaut;dividende_reinvesti;E;{ETF['isin']};EUR;31;0;31;0.1;310;t\n"
    )) == 1  # fmt: skip
    importer.run(HEADER + SPLIT)
    view = figures_of(session, settings)
    (position,) = view.positions
    assert position.result.quantity == pytest.approx(126)
    linked = next(lot for lot in position.lots if lot.transaction.income)
    assert (linked.result.quantity, linked.unit_price) == pytest.approx((6, 310 / 60))
    assert linked.transaction.quantity == 0.1
    assert view.curve.points[-1].contributions_eur == pytest.approx(600)
    assert_the_total_gain_adds_up(view)


# ---- the tax reports --------------------------------------------------------------------


def test_the_taxable_gain_before_and_after_the_split(
    importer: Importer, session: Session, settings: Settings
) -> None:
    """2 at 300 and 2 at 340: 320 on average, 5.33 after the split. FIFO sells those at 300."""
    envelope = session.scalars(select(Envelope)).one()
    envelope.country = "FR"
    session.commit()
    importer.run(
        HEADER + BUY.replace("2026", "2025") + row("buy", "2025-02-03", "2", "340")
        + row("sell", "2025-05-05", "1", "350") + SPLIT.replace("2026", "2025")
        + row("sell", "2025-07-01", "60", "6")
    )  # fmt: skip
    session.expire_all()
    freeze_today(date(2027, 2, 1))
    report = tax_report.build(session, settings, "fr", 2025)
    gains = {sale.sale.trade_date: sale for sale in report.sales}
    before, after = gains[date(2025, 5, 5)], gains[date(2025, 7, 1)]
    assert before.result.gain_eur == pytest.approx(350 - 320)
    assert after.result.gain_eur == pytest.approx(360 - 320)
    assert (before.realized_pl_eur, after.realized_pl_eur) == pytest.approx((50, 60))
    client = importer.client
    page = text_of(client.get("/fiscalite?country=fr&year=2025").text)
    assert "Division de l'action" in page
    text = client.get("/fiscalite/rapport.csv?country=fr&year=2025").text
    assert text.count("average_split") == 1


def test_the_dutch_report_with_a_split_in_the_year(
    importer: Importer, session: Session, settings: Settings
) -> None:
    """2 x 310 on 1 January; 120 x 5.5 at the end."""
    importer.run(HEADER + row("buy", "2025-03-03", "2", "300") + SPLIT)
    freeze_today(date(2027, 2, 1))
    for day, price in ((date(2025, 12, 31), 310.0), (date(2026, 12, 31), 5.5)):
        pricing.store_price(session, 1, day, price, "mock", datetime(2026, 12, 31, 20))
    session.commit()
    session.expire_all()
    report = dutch_report.build(session, settings, "nl", 2026)
    (position,) = report.positions
    assert (position.start.quantity, position.start.value_eur) == pytest.approx((2, 620))
    assert (position.end.quantity, position.end.value_eur) == pytest.approx((120, 660))


# ---- the page of the Asset, and the other forms -----------------------------------------


def on_the_page(client: TestClient, url: str, asset_id: int = 1):
    headers = {"HX-Request": "true", "HX-Current-URL": f"{BASE_URL}/assets/{asset_id}"}
    return client.delete(url, headers=headers)


def test_the_split_is_in_the_history_and_can_be_deleted(
    importer: Importer, client: TestClient, session: Session
) -> None:
    importer.run(HEADER + BUY + SPLIT + row("sell", "2026-07-01", "1", "6"))
    page = client.get("/assets/1").text
    text = text_of(page)
    assert "08/06/2026 1 action en devient 60" in text
    assert "119 sur 120" in text
    assert "2 parts à 300,00" in text.replace("\xa0", " ").replace("\u202f", " ")
    url = re.search(r'hx-delete="(/splits/\d+)"', page)[1]
    assert "Les quantités reviennent" in unescape(page.split(url)[1][:600])  # hx-confirm

    answer = on_the_page(client, url)
    assert answer.status_code == 200
    assert recorded(session) == []
    assert "1 sur 2" in text_of(answer.text)
    assert "Divisions de l'action" not in text_of(answer.text)
    assert on_the_page(client, url).status_code == 404


def test_a_split_that_a_sale_needs_stays(
    importer: Importer, client: TestClient, session: Session
) -> None:
    importer.run(HEADER + BUY + SPLIT + row("sell", "2026-07-01", "60", "6"))
    split_id = session.scalars(select(RecordedSplit.id)).one()
    answer = on_the_page(client, f"/splits/{split_id}")
    assert "Modification refusée" in text_of(answer.text)
    assert "01/07/2026" in text_of(answer.text)
    client.cookies.set("pecule_private", "1")
    refusal = text_of(on_the_page(client, f"/splits/{split_id}").text)
    assert "Modification refusée" in refusal and "60" not in refusal.split("Modification")[1][:120]
    assert recorded(session) == [(SPLIT_DAY, 60)]


def test_what_can_be_sold_follows_the_split(
    importer: Importer, client: TestClient, session: Session
) -> None:
    importer.run(HEADER + BUY + SPLIT)
    lot = session.scalars(select(Transaction.id)).one()
    sell(session, lot, {"trade_date": "08/06/2026", "quantity": "120", "unit_price": "6"})
    # Without the purchase, or with less of it, the Sale has not enough.
    assert "Modification refusée" in text_of(on_the_page(client, f"/lots/{lot}").text)


def test_the_splits_go_with_the_last_transaction(
    importer: Importer, client: TestClient, session: Session, settings: Settings
) -> None:
    importer.run(HEADER + BUY + row("buy", "2026-02-02", "1", "310") + SPLIT)
    first, second = session.scalars(select(Transaction.id).order_by(Transaction.id))
    client.delete(f"/lots/{first}")
    assert recorded(session) == [(SPLIT_DAY, 60)]
    client.delete(f"/lots/{second}")
    assert recorded(session) == []


def test_the_market_price_of_a_lot_follows_the_split(session: Session, settings: Settings) -> None:
    espp = {**EUR_ETF_LOT, "origin": "espp", "market_price": "100", "fees": "0"}
    add_lot(session, settings, espp)  # 10 at 80
    record(session, ratio=4)
    (position,) = figures_of(session, settings).positions
    (lot,) = position.lots
    assert (lot.quantity_bought, lot.unit_price, lot.market_price) == (40, 20, 25)
    assert lot.result.discount_gain_eur == pytest.approx(200)


def test_in_english(importer: Importer, client: TestClient) -> None:
    importer.run(HEADER + BUY + SPLIT)
    client.cookies.set("pecule_language", "en")
    text = text_of(client.get("/assets/1").text)
    assert "Share splits" in text and "1 share becomes 60" in text
    preview = text_of(importer.preview(HEADER + row("split", "2026-07-08", ratio="2")))
    assert "Share split" in preview and "120 → 240" in preview
