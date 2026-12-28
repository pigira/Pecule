"""The Dutch Tax report of 2026, on fictional accounts. Every expected amount is worked out by hand
in the comments."""

import csv
import re
from collections.abc import Iterator
from datetime import date, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.formatting import HIDDEN, NBSP, NNBSP
from app.models import Asset, Envelope, FxRate, PriceHistory, Transaction
from app.services import dutch_report
from app.timeutil import freeze_today
from app.web import PRIVATE_COOKIE
from tests.conftest import MSFT, add_lot, sell
from tests.test_tax_report import (
    ETF,
    account,
    folded_titles,
    lot,
    receive,
    section_of,
    shown,
    text_of,
)

REPORT = "/fiscalite?country=nl&year=2026"
CSV = "/fiscalite/rapport.csv?country=nl&year=2026"
PRINT = "/fiscalite/imprimer?country=nl&year=2026"
DETAILS = "/fiscalite/details?country=nl&year=2026"

LAST_CLOSE, YEAR_END = date(2025, 12, 31), date(2026, 12, 31)
ALL_DETAILS = {
    "savings": "100000", "savings_interest": "1000", "other_assets": "0", "debts": "0",
    "partner": "0",
}  # fmt: skip


@pytest.fixture(autouse=True)
def _after_the_year(app: FastAPI) -> Iterator[None]:
    """Making the app starts the clock again: it comes first."""
    freeze_today(date(2027, 2, 1))
    yield


def price(session: Session, isin: str, day: date, value: float, source: str = "mock") -> None:
    asset = session.scalars(select(Asset).where(Asset.isin == isin)).one()
    session.add(PriceHistory(asset_id=asset.id, price_date=day, price=value, source=source,
                             fetched_at=datetime(2027, 2, 1)))  # fmt: skip
    session.commit()


def usd(session: Session, day: date, rate: float) -> None:
    session.merge(FxRate(currency="USD", rate_date=day, rate=rate, source="mock"))
    session.commit()


@pytest.fixture
def fictional(session: Session, settings: Settings) -> dict[str, Envelope]:
    broker = account(session, "CTO Berlin", "cto", "DE")
    pea = account(session, "PEA Test", "pea", "FR")

    # 100 x 60 = 6 000 on 1 January; 10 bought for 650 and 40 sold for 2 800, fees left out;
    # 70 x 80 = 5 600 at the end: 5 600 - 6 000 - 650 + 2 800 = 1 750.
    first = add_lot(session, settings, lot(broker, ETF, "06/01/2025", "100", "50", fees="10"))
    add_lot(session, settings, lot(broker, ETF, "02/03/2026", "10", "65", fees="3"))
    sell(session, first, {"trade_date": "01/06/2026", "quantity": "40", "unit_price": "70",
                          "fees": "5"})  # fmt: skip
    price(session, ETF["isin"], LAST_CLOSE, 60)
    price(session, ETF["isin"], YEAR_END, 80)
    # 10 x 500 / 1.25 = 4 000, then 10 x 450 / 1.2 = 3 750: -250. In a PEA, it counts as well.
    dollars = {"fx_rate": "1", "fx_source": "manual"}
    add_lot(session, settings, lot(pea, MSFT, "05/01/2024", "10", "400", **dollars))
    price(session, MSFT["isin"], LAST_CLOSE, 500)
    price(session, MSFT["isin"], YEAR_END, 450)
    usd(session, LAST_CLOSE, 1.25)
    usd(session, YEAR_END, 1.2)

    day = date(2026, 6, 12)
    # 125 USD, 30 % withheld: 100 EUR, 30 withheld, of which the treaty allows 15.
    receive(session, pea, "dividende", day, 125, 37.5, MSFT["isin"], "Microsoft", "USD", 1.25)
    receive(session, broker, "dividende", day, 100, 15, "NL0010273215", "Néerlandaise")
    receive(session, broker, "interet", day, 10, title="Interest")
    receive(session, broker, "indemnite", day, 2, title="Rompu")
    receive(session, broker, "dividende", LAST_CLOSE, 888, 0, "NL0010273215", "Avant")
    receive(session, broker, "dividende", date(2027, 1, 1), 999, 0, "NL0010273215", "Après")
    return {"broker": broker, "pea": pea}


def build(session: Session, settings: Settings) -> dutch_report.DutchReport:
    session.expire_all()
    report = dutch_report.build(session, settings, "nl", 2026)
    assert report is not None
    return report


# ---- amounts ---------------------------------------------------------------------------


def test_the_wealth_is_that_of_1_january_in_every_account(
    session: Session, settings: Settings, fictional: dict
) -> None:
    report = build(session, settings)
    assert report.wealth.investments_eur == pytest.approx(10_000)
    assert [(p.envelope.name, p.start.value_eur) for p in report.positions] == [
        ("CTO Berlin", pytest.approx(6_000)),
        ("PEA Test", pytest.approx(4_000)),
    ]


def test_the_actual_return_leaves_out_purchases_and_fees(
    session: Session, settings: Settings, fictional: dict
) -> None:
    report = build(session, settings)
    assert [p.movement.change_eur for p in report.positions] == pytest.approx([1_750, -250])
    # Gross: 100 + 100 + 10 + 2, whatever was withheld.
    assert report.actual.income_eur == pytest.approx(212)
    assert report.actual.total_eur == pytest.approx(1_712)
    assert report.actual_tax_eur == 616  # 36 %, without any allowance
    assert report.notional.tax_eur == 0  # 10 000 is below the allowance


def test_both_taxes_side_by_side_once_completed(
    client: TestClient, session: Session, settings: Settings, fictional: dict
) -> None:
    answer = client.post(DETAILS, data=ALL_DETAILS, follow_redirects=False)
    assert (answer.status_code, answer.headers["location"]) == (303, REPORT)
    report = build(session, settings)
    # 1 280 + 600 = 1 880; (110 000 - 59 357) / 110 000 = 46.03 %; 865 x 36 % = 311.
    assert report.notional.tax_eur == 311
    assert report.actual_tax_eur == 976  # 2 712 x 36 %
    assert report.lower == "notional"
    # 15 of the 30 withheld abroad, and the 15 of the Dutch dividend tax.
    assert (report.foreign_credit_eur, report.dutch_withheld_eur) == pytest.approx((15, 15))
    assert report.notional_due == pytest.approx((15, 281))
    assert report.actual_due == pytest.approx((15, 946))
    assert report.is_complete


def test_an_espp_purchase_of_the_year_counts_at_its_market_price(
    session: Session, settings: Settings
) -> None:
    """The discount was taxed as a salary: it is no return."""
    broker = account(session, "CTO Berlin", "cto", "DE")
    espp = {"origin": "espp", "market_price": "100"}
    add_lot(session, settings, lot(broker, ETF, "02/03/2026", "10", "85", **espp))
    price(session, ETF["isin"], YEAR_END, 101)
    report = build(session, settings)
    assert report.actual.changes_eur == pytest.approx(10)
    assert report.wealth.investments_eur == 0


def test_a_reinvested_dividend_counts_once(session: Session, settings: Settings) -> None:
    broker = account(session, "CTO Berlin", "cto", "DE")
    add_lot(session, settings, lot(broker, ETF, "02/03/2026", "1", "100", origin="drip"))
    receive(session, broker, "dividende_reinvesti", date(2026, 3, 2), 100, 0, ETF["isin"])
    price(session, ETF["isin"], YEAR_END, 100)
    assert build(session, settings).actual.total_eur == pytest.approx(100)


# ---- 1 January is a day without trading ------------------------------------------------


def test_the_last_close_of_the_year_before_stands_for_1_january(
    session: Session, settings: Settings
) -> None:
    broker = account(session, "CTO Berlin", "cto", "DE")
    add_lot(session, settings, lot(broker, ETF, "06/01/2025", "10", "50"))
    price(session, ETF["isin"], date(2025, 12, 30), 60)
    price(session, ETF["isin"], date(2026, 1, 2), 70)
    start = build(session, settings).positions[0].start
    assert (start.value_eur, start.price_day) == (600, date(2025, 12, 30))


def test_a_missing_price_is_named_and_not_counted_as_zero(
    client: TestClient, session: Session, settings: Settings, fictional: dict
) -> None:
    client.post(DETAILS, data=ALL_DETAILS)
    session.query(PriceHistory).filter(PriceHistory.price == 60).delete()
    session.commit()
    # A close of the autumn does not stand for 1 January.
    price(session, ETF["isin"], date(2025, 10, 1), 55)
    report = build(session, settings)
    assert not report.is_complete
    assert [(m.kind, m.name, m.day) for m in report.missing] == [
        ("price", ETF["name"], date(2026, 1, 1))
    ]
    # Left out of both sides, instead of a gain of 5 600.
    assert report.wealth.investments_eur == pytest.approx(4_000)
    assert report.actual.changes_eur == pytest.approx(-250)
    page = text_of(client.get(REPORT).text)
    assert f"le cours de {ETF['name']} au 01/01/2026" in page
    assert "quand vous ouvrez le portefeuille" in page and "ajoutez sa valeur" not in page


def test_a_missing_rate_is_named(
    client: TestClient, session: Session, settings: Settings, fictional: dict
) -> None:
    session.query(FxRate).filter(FxRate.rate_date == LAST_CLOSE).delete()
    session.commit()
    report = build(session, settings)
    assert [(m.kind, m.name) for m in report.missing] == [("rate", "USD")]
    assert "le taux de change EUR/USD au 01/01/2026" in text_of(client.get(REPORT).text)


def test_a_price_missing_at_the_end_only_touches_the_actual_return(
    client: TestClient, session: Session, settings: Settings
) -> None:
    broker = account(session, "CTO Berlin", "cto", "DE")
    add_lot(session, settings, lot(broker, ETF, "06/01/2025", "10", "50"))
    session.query(PriceHistory).delete()
    session.commit()
    price(session, ETF["isin"], LAST_CLOSE, 60)
    report = build(session, settings)
    assert report.wealth.investments_eur == 600
    assert [m.day for m in report.missing] == [YEAR_END]
    page = text_of(client.get(REPORT).text)
    assert "ce titre manque au rendement réel" in page and "ce titre n'est pas compté" not in page


def test_a_fund_bought_in_the_year_had_no_value_on_1_january(
    client: TestClient, session: Session, settings: Settings
) -> None:
    broker = account(session, "PER Test", "per", "FR")
    fund = {"isin": "ZZ000PECULE5", "name": "Fonds", "asset_type": "fund", "currency": "EUR",
            "manual_price": "on"}  # fmt: skip
    add_lot(session, settings, lot(broker, fund, "02/03/2026", "10", "50"))
    session.query(PriceHistory).delete()
    session.commit()
    page = text_of(client.get(REPORT).text)
    assert "le cours de Fonds au 31/12/2026" in page and "ajoutez sa valeur" not in page


def test_a_purchase_without_its_rate_makes_the_report_incomplete(
    client: TestClient, session: Session, settings: Settings, fictional: dict
) -> None:
    client.post(DETAILS, data=ALL_DETAILS)
    dollars = {"fx_rate": "1.25", "fx_source": "manual"}
    lot_id = add_lot(
        session, settings, lot(fictional["pea"], MSFT, "02/03/2026", "1", "400", **dollars)
    )
    assert build(session, settings).is_complete
    session.get(Transaction, getattr(lot_id, "id", lot_id)).fx_rate = None
    session.commit()
    report = build(session, settings)
    assert report.rows_without_rate == 1 and not report.is_complete
    rows = csv.DictReader(client.get(CSV).text.splitlines())
    assert [r["to_check"] for r in rows if r["kind"] == "position"] == ["", "fx_rate"]


def test_a_typed_price_is_used_with_its_date(
    client: TestClient, session: Session, settings: Settings
) -> None:
    """A fund without a listing has no close: its last known value is shown for what it is."""
    broker = account(session, "PER Test", "per", "FR")
    fund = {"isin": "ZZ000PECULE5", "name": "Fonds", "asset_type": "fund", "currency": "EUR",
            "manual_price": "on"}  # fmt: skip
    add_lot(session, settings, lot(broker, fund, "06/01/2025", "10", "50"))
    session.query(PriceHistory).delete()
    session.commit()
    # Nothing can fetch it: the advice is another one.
    page = text_of(client.get(REPORT).text)
    assert "ajoutez sa valeur" in page and "quand vous ouvrez le portefeuille" not in page
    price(session, fund["isin"], date(2025, 9, 30), 52, "manual")
    report = build(session, settings)
    assert report.positions[0].start.value_eur == 520
    assert report.positions[0].start.is_old
    page = text_of(client.get(REPORT).text)
    assert "cours du 30/09/2025" in page
    assert "PER Test" in page.split("À vérifier")[-1]


def test_what_exceeds_the_dutch_dividend_tax_is_not_deducted(
    client: TestClient, session: Session, settings: Settings
) -> None:
    """The ISIN starts with NL, but the company is taxed in Italy: 26 % withheld."""
    broker = account(session, "CTO Berlin", "cto", "DE")
    receive(session, broker, "dividende", date(2026, 6, 12), 100, 26, "NL0010273215", "Société")
    report = build(session, settings)
    assert report.dutch_withheld_eur == pytest.approx(15)
    assert report.uncredited_eur == pytest.approx(11)
    assert report.foreign_credit_eur == 0
    assert "code ISIN commence par NL" in text_of(client.get(REPORT).text)


def test_the_page_says_which_limit_of_the_foreign_credit_is_not_applied(
    client: TestClient, fictional: dict
) -> None:
    assert "Pécule n'applique pas cette limite" in text_of(client.get(REPORT).text)


def test_an_fx_loss_on_savings_lowers_the_actual_return(
    client: TestClient, session: Session, settings: Settings
) -> None:
    client.post(DETAILS, data={**ALL_DETAILS, "savings_interest": "-300", "other_return": "1000"})
    assert build(session, settings).actual.total_eur == pytest.approx(700)
    assert "perte de change" in text_of(client.get(DETAILS).text)


# ---- the year in progress ----------------------------------------------------------------


def test_the_actual_return_of_the_current_year_is_to_date(
    client: TestClient, session: Session, settings: Settings, fictional: dict
) -> None:
    assert "à ce jour" not in text_of(client.get(REPORT).text)
    freeze_today(date(2026, 7, 1))
    price(session, ETF["isin"], date(2026, 6, 30), 62)
    price(session, MSFT["isin"], date(2026, 6, 30), 500)
    usd(session, date(2026, 6, 30), 1.25)
    report = build(session, settings)
    assert report.is_in_progress
    assert report.actual.changes_eur == pytest.approx(70 * 62 - 6_000 - 650 + 2_800)
    for url in (REPORT, PRINT):
        assert "à ce jour" in text_of(client.get(url).text)


# ---- what the owner types ----------------------------------------------------------------


def test_the_report_is_shown_incomplete_with_what_it_leaves_out(
    client: TestClient, session: Session, settings: Settings, fictional: dict
) -> None:
    page = text_of(client.get(REPORT).text)
    assert "Incomplet" in page
    for text in ("votre épargne", "vos autres biens", "vos dettes", "partenaire fiscal"):
        assert text in page
    # Savings without their interest are only half known.
    client.post(DETAILS, data={**ALL_DETAILS, "savings_interest": ""})
    assert build(session, settings).missing_details == ["savings_interest"]
    client.post(DETAILS, data=ALL_DETAILS)
    assert "Incomplet" not in text_of(client.get(REPORT).text)


def test_the_details_are_shown_again(client: TestClient) -> None:
    typed = {**ALL_DETAILS, "other_assets": "5000", "other_return": "-200", "partner": "1"}
    client.post(DETAILS, data=typed)
    page = client.get(DETAILS).text
    assert 'value="100000"' in page and 'value="-200"' in page
    assert re.search(r'<option value="1" selected>', page)


def test_a_wrong_detail_is_refused(client: TestClient) -> None:
    answer = client.post(DETAILS, data={"savings": "-5", "partner": "3"})
    assert answer.status_code == 422
    page = text_of(answer.text)
    assert "Ne peut pas être négatif" in page and "Valeur invalide" in page


# ---- the page ----------------------------------------------------------------------------


def test_the_page_explains_what_it_does(client: TestClient, fictional: dict) -> None:
    client.post(DETAILS, data=ALL_DETAILS)
    page = text_of(client.get(REPORT).text)
    assert "Estimation, à vérifier" in page
    assert "ce que vous possédez au 1er janvier" in page
    assert "le rendement fictif donne l'impôt le plus bas" in page
    assert "311,00 €" in page and "976,00 €" in page
    assert "provisoire" in page
    assert "résidence principale" in page  # box 1
    assert "belastingdienst.nl" in client.get(REPORT).text


def test_income_and_sources_are_folded_on_screen_only(client: TestClient, fictional: dict) -> None:
    page = client.get(REPORT).text
    assert folded_titles(page) == ["Dividendes et intérêts reçus", "Sources officielles"]
    income = section_of(page, "Dividendes et intérêts reçus")
    assert "4 revenus, 212,00 € bruts" in shown(income)  # 100 + 100 + 10 + 2
    assert "Rompu" in income and "Rompu" not in shown(income)
    printed = client.get(PRINT).text
    assert folded_titles(printed) == []
    assert "Rompu" in text_of(printed)


def test_without_a_last_choice_the_only_known_year_is_shown(client: TestClient) -> None:
    """2025 would be the last full year in 2026, but it has no rules."""
    freeze_today(date(2026, 7, 1))
    assert "Pas encore de règles" not in text_of(client.get("/fiscalite?country=nl").text)


def test_the_csv_holds_everything(client: TestClient, fictional: dict) -> None:
    client.post(DETAILS, data=ALL_DETAILS)
    rows = list(csv.DictReader(client.get(CSV).text.splitlines()))
    by_kind: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        by_kind.setdefault(row["kind"], []).append(row)
    columns = ("value_start_eur", "bought_eur", "sold_eur", "value_end_eur", "change_eur")
    assert [[float(r[c]) for c in columns] for r in by_kind["position"]] == [
        [6_000, 650, 2_800, 5_600, 1_750],
        [4_000, 0, 0, 3_750, -250],
    ]
    assert by_kind["position"][1]["fx_rate_start"] == "1.25"
    columns = ("gross_eur", "withheld_eur", "credit_eur")
    assert [[float(r[c]) for c in columns] for r in by_kind["dividend"]] == [
        [100, 30, 15],
        [100, 15, 15],  # Dutch: deducted in full
    ]
    amounts = {r["name"]: r["amount_eur"] for r in rows if r["kind"] in ("detail", "step")}
    assert float(amounts["savings"]) == 100_000
    assert (float(amounts["notional_tax"]), float(amounts["actual_tax"])) == (311, 976)
    assert float(amounts["uncredited_withholding"]) == 15
    checks = {r["name"]: r["to_check"] for r in rows if r["kind"] == "step" and r["to_check"]}
    assert checks == {"savings_return": "provisional_rate", "debts_return": "provisional_rate",
                      "notional_tax": "lower"}  # fmt: skip


def test_the_csv_names_the_details_that_are_missing(client: TestClient, fictional: dict) -> None:
    rows = list(csv.DictReader(client.get(CSV).text.splitlines()))
    assert [r["name"] for r in rows if r["kind"] == "missing_detail"] == [
        "savings", "other_assets", "debts", "partner",
    ]  # fmt: skip


def test_private_mode_hides_the_page_but_not_the_downloads(
    client: TestClient, fictional: dict
) -> None:
    client.post(DETAILS, data=ALL_DETAILS)
    files = client.get(CSV).text
    client.cookies.set(PRIVATE_COOKIE, "1")
    page = client.get(REPORT).text
    assert HIDDEN in page
    # The allowance is in the law, and the price of one share says nothing of what is held.
    page = page.replace(f"59{NNBSP}357,00{NBSP}€", "")
    page = re.sub(r'<span class="unit-price">.*?</span>', "", page)
    assert re.findall(rf"\d{NBSP}[€$£]", page) == []
    # With the allowance, the taxed share would give the wealth away.
    assert "du patrimoine net" not in page
    printed = client.get(PRINT).text
    assert HIDDEN not in printed and f"311,00{NBSP}€" in printed and "Pays-Bas" in printed
    assert client.get(CSV).text == files
