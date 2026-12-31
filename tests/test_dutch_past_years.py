"""The Dutch Tax reports of 2020 to 2025, on fictional accounts. The computation itself is checked
against the official examples in test_box3.py. Every expected amount is worked out by hand in the
comments."""

import csv
import re
from collections.abc import Iterator
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings
from app.formatting import HIDDEN, NBSP
from app.models import FxRate, PriceHistory
from app.services import dutch_report
from app.timeutil import freeze_today
from app.web import PRIVATE_COOKIE
from tests.conftest import MSFT, add_lot
from tests.test_dutch_report import price, usd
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

YEARS = [2020, 2021, 2022, 2023, 2024, 2025]
NOTHING_ELSE = {"savings_interest": "0", "other_assets": "0", "debts": "0", "partner": "0"}


@pytest.fixture(autouse=True)
def _after_the_years(app: FastAPI) -> Iterator[None]:
    """Making the app starts the clock again: it comes first."""
    freeze_today(date(2027, 2, 1))
    yield


def url(year: int, page: str = "") -> str:
    return f"/fiscalite{page}?country=nl&year={year}"


def build(session: Session, settings: Settings, year: int) -> dutch_report.DutchReport:
    session.expire_all()
    report = dutch_report.build(session, settings, "nl", year)
    assert isinstance(report, dutch_report.DutchReport)
    return report


def fill(client: TestClient, year: int, **details: str) -> None:
    answer = client.post(url(year, "/details"), data=details, follow_redirects=False)
    assert answer.status_code == 303, answer.text


def csv_rows(client: TestClient, year: int) -> list[dict[str, str]]:
    return list(csv.DictReader(client.get(url(year, "/rapport.csv")).text.splitlines()))


def steps(client: TestClient, year: int) -> dict[str, dict[str, str]]:
    return {row["name"]: row for row in csv_rows(client, year) if row["kind"] == "step"}


# ---- each year ---------------------------------------------------------------------------


@pytest.mark.parametrize("year", YEARS)
def test_each_year_values_1_january_at_the_last_close_of_the_year_before(
    client: TestClient, session: Session, settings: Settings, year: int
) -> None:
    broker = account(session, "CTO Berlin", "cto", "DE")
    dollars = {"fx_rate": "1", "fx_source": "manual"}
    add_lot(session, settings, lot(broker, MSFT, f"06/03/{year - 1}", "10", "400", **dollars))
    price(session, MSFT["isin"], date(year - 1, 12, 30), 500)
    usd(session, date(year - 1, 12, 31), 1.25)
    price(session, MSFT["isin"], date(year, 1, 2), 999)
    usd(session, date(year, 1, 2), 9)
    price(session, MSFT["isin"], date(year, 12, 31), 600)
    usd(session, date(year, 12, 31), 1.2)

    report = build(session, settings, year)
    # 10 x 500 / 1.25, then 10 x 600 / 1.2.
    assert report.wealth.investments_eur == pytest.approx(4_000)
    assert report.actual.changes_eur == pytest.approx(1_000)
    assert report.missing == []


@pytest.mark.parametrize("year", YEARS)
def test_a_price_or_a_rate_missing_on_a_past_1_january_is_named(
    client: TestClient, session: Session, settings: Settings, year: int
) -> None:
    broker = account(session, "CTO Berlin", "cto", "DE")
    dollars = {"fx_rate": "1", "fx_source": "manual"}
    add_lot(session, settings, lot(broker, ETF, f"06/03/{year - 1}", "10", "50"))
    add_lot(session, settings, lot(broker, MSFT, f"06/03/{year - 1}", "10", "400", **dollars))
    session.query(PriceHistory).delete()
    session.query(FxRate).delete()
    session.commit()
    price(session, MSFT["isin"], date(year - 1, 12, 31), 500)
    for isin in (ETF["isin"], MSFT["isin"]):
        price(session, isin, date(year, 12, 31), 600)
    usd(session, date(year, 12, 31), 1.2)

    report = build(session, settings, year)
    first = date(year, 1, 1)
    assert sorted((m.kind, m.name, m.day) for m in report.missing) == [
        ("price", ETF["name"], first), ("rate", "USD", first),
    ]  # fmt: skip
    assert not report.is_complete
    page = text_of(client.get(url(year)).text)
    assert f"le cours de {ETF['name']} au 01/01/{year}" in page
    assert f"le taux de change EUR/USD au 01/01/{year}" in page


@pytest.mark.parametrize("language", ["fr", "en"])
@pytest.mark.parametrize("year", YEARS)
def test_the_page_the_printable_page_and_the_csv_of_each_year(
    client: TestClient, session: Session, settings: Settings, year: int, language: str
) -> None:
    broker = account(session, "CTO Berlin", "cto", "DE")
    add_lot(session, settings, lot(broker, ETF, f"06/03/{year - 1}", "10", "50"))
    price(session, ETF["isin"], date(year - 1, 12, 31), 60)
    price(session, ETF["isin"], date(year, 12, 31), 70)
    client.cookies.set("pecule_language", language)
    for page in ("", "/imprimer", "/details"):
        answer = client.get(url(year, page))
        assert answer.status_code == 200
        assert f'<html lang="{language}"' in answer.text
        assert "No rules yet" not in answer.text and "Pas encore de règles" not in answer.text
    assert float(steps(client, year)["investments"]["amount_eur"]) == 600
    # The rates of a past year are final.
    page = text_of(client.get(url(year)).text)
    assert "taux provisoire" not in page and "provisional rate" not in page


def test_the_official_example_of_2025_through_the_page(client: TestClient) -> None:
    """150 000 of savings, 275 000 of other assets, 100 000 of debts, alone: 4 638."""
    fill(client, 2025, savings="150000", other_assets="275000", debts="100000", partner="0")
    assert f"638,00{NBSP}€" in client.get(url(2025)).text
    assert float(steps(client, 2025)["notional_tax"]["amount_eur"]) == 4_638


# ---- the two methods of 2021 and 2022 ----------------------------------------------------


def test_the_new_method_is_kept_when_its_tax_is_lower(
    client: TestClient, session: Session, settings: Settings
) -> None:
    """The first example of the decree: 110 000 of savings, 100 000 of other assets."""
    fill(client, 2021, savings="110000", other_assets="100000", debts="13200", partner="0")
    report = build(session, settings, 2021)
    # 5 455 / 200 000 = 2.72 % of 150 000 = 4 080, then 31 %; by the old one, 5 450.
    assert (report.notional.tax_eur, report.old.tax_eur) == (1_264, 1_689)
    assert (report.kept_method, report.kept.tax_eur) == ("new", 1_264)
    card = section_of(client.get(url(2021)).text, "Rendement fictif")
    assert "Nouvelle méthode, la plus basse des deux" in shown(card)
    # The other one is behind a button, and written out on paper.
    assert "Tranche 1" in card and "Tranche 1" not in shown(card)
    printed = client.get(url(2021, "/imprimer")).text
    assert folded_titles(printed) == [] and "Tranche 1" in text_of(printed)


def test_the_old_method_is_kept_when_its_tax_is_lower(
    client: TestClient, session: Session, settings: Settings
) -> None:
    """The second example of the decree, with more debts: 3 364 / 115 000 = 2.92 % of 65 000 is
    1 898, against 1 624 by the old method."""
    fill(client, 2021, savings="110000", other_assets="100000", debts="98200", partner="0",
         other_return="9000", savings_interest="0", debt_interest="0")  # fmt: skip
    report = build(session, settings, 2021)
    assert (report.notional.tax_eur, report.old.tax_eur) == (588, 503)
    assert (report.kept_method, report.kept.tax_eur) == ("old", 503)
    # The Actual return is compared with the method that is kept: 9 000 x 31 % = 2 790.
    assert (report.lower, report.actual_tax_eur) == ("notional", 2_790)
    card = section_of(client.get(url(2021)).text, "Rendement fictif")
    assert "Ancienne méthode, la plus basse des deux" in shown(card)
    assert "Tranche 1" in shown(card)
    assert "Rendement de tout le patrimoine" not in shown(card)
    assert "Rendement de tout le patrimoine" in card
    found = steps(client, 2021)
    assert found["old_notional_tax"]["to_check"] == "lower"
    assert found["notional_tax"]["to_check"] == ""
    assert float(found["notional_left_to_pay"]["amount_eur"]) == 503
    # 50 000 x 1.898 % and 15 000 x 4.501 %.
    assert [float(found[f"old_bracket_{n}"]["amount_eur"]) for n in (1, 2, 3)] == [
        50_000,
        15_000,
        0,
    ]


def test_the_old_method_shares_the_wealth_between_partners_and_says_so(
    client: TestClient, session: Session, settings: Settings
) -> None:
    fill(client, 2022, **{**NOTHING_ELSE, "savings": "301300", "partner": "1"})
    report = build(session, settings, 2022)
    # 100 000 each: 50 650 x 1.818 % + 49 350 x 4.366 % = 3 075, then 31 %: 953 each.
    assert (report.old.income_eur, report.old.tax_eur) == (6_150, 1_906)
    page = text_of(client.get(url(2022)).text)
    # The new method gives nothing on savings: the old one is only the other one here.
    assert report.kept_method == "new" and "deux parts égales" in page
    assert "Chaque partenaire déclare la part de son choix" in page
    # Once it is kept, another split would cost more.
    fill(client, 2020, savings="200000", partner="1", contested="0")
    page = text_of(client.get(url(2020)).text)
    assert "Chaque partenaire déclare la part de son choix" not in page
    assert "si chacun déclare la moitié" in page


def test_the_csv_names_the_method_that_is_kept_even_when_the_actual_return_is_lower(
    client: TestClient,
) -> None:
    fill(client, 2022, **NOTHING_ELSE | {"savings": "301300", "other_assets": "33333",
         "other_return": "0", "partner": "1"})  # fmt: skip
    # New: 1 843 x 69.71 % = 1 284, 398. Old: 116 666.50 each, more. Actual: nothing.
    found = steps(client, 2022)
    checks = {n: r["to_check"] for n, r in found.items() if r["to_check"]}
    assert checks == {"notional_tax": "kept_method", "actual_tax": "lower"}


@pytest.mark.parametrize("year", [2023, 2024, 2025])
def test_later_years_have_one_method(
    client: TestClient, session: Session, settings: Settings, year: int
) -> None:
    fill(client, year, **{**NOTHING_ELSE, "savings": "150000"})
    report = build(session, settings, year)
    assert (report.old, report.kept_method, report.kept) == (None, None, report.notional)
    assert "ncienne méthode" not in text_of(client.get(url(year)).text)
    assert not any(name.startswith("old_") for name in steps(client, year))


# ---- 2020 depends on what became of the assessment ---------------------------------------

# 100 000 above the allowance of 30 846. Old: 72 797 x 1.789 % + 27 203 x 4.185 % = 2 440, then
# 30 %: 732. New: 52 / 130 846 of 100 000 = 39, then 11. Actual: 100 x 30 % = 30.
SAVINGS_2020 = {**NOTHING_ELSE, "savings": "130846", "savings_interest": "100"}


def test_2020_contested_in_time_is_like_2021(
    client: TestClient, session: Session, settings: Settings
) -> None:
    fill(client, 2020, **SAVINGS_2020, contested="1")
    report = build(session, settings, 2020)
    assert (report.old.tax_eur, report.notional.tax_eur, report.actual_tax_eur) == (732, 11, 30)
    assert (report.kept_method, report.lower) == ("new", "notional")
    assert report.is_complete
    page = text_of(client.get(url(2020)).text)
    assert "Impôt sur le rendement réel" in page and "Incomplet" not in page


def test_2020_not_contested_has_the_old_method_only(
    client: TestClient, session: Session, settings: Settings
) -> None:
    fill(client, 2020, **SAVINGS_2020, contested="0")
    report = build(session, settings, 2020)
    assert (report.kept_method, report.kept.tax_eur, report.lower) == ("old", 732, None)
    assert report.is_complete
    for page in (client.get(url(2020)).text, client.get(url(2020, "/imprimer")).text):
        assert "Impôt sur le rendement réel" not in text_of(page)
        assert "Nouvelle méthode" not in section_of(page, "Rendement fictif")
        assert "seule l'ancienne méthode s'applique" in text_of(page)
    found = steps(client, 2020)
    assert float(found["old_notional_tax"]["amount_eur"]) == 732
    assert float(found["notional_left_to_pay"]["amount_eur"]) == 732
    assert "notional_tax" not in found and "actual_tax" not in found


def test_2020_without_an_answer_shows_everything_and_is_incomplete(
    client: TestClient, session: Session, settings: Settings
) -> None:
    fill(client, 2020, **SAVINGS_2020)
    report = build(session, settings, 2020)
    assert report.missing_details == ["contested"] and not report.is_complete
    assert (report.old.tax_eur, report.kept.tax_eur, report.actual_tax_eur) == (732, 11, 30)
    page = text_of(client.get(url(2020)).text)
    assert "Incomplet" in page and "24 décembre 2021" in page
    assert "Impôt sur le rendement réel" in page and "Ancienne méthode" in page


def test_without_the_actual_return_nothing_is_asked_for_it(
    client: TestClient, session: Session, settings: Settings
) -> None:
    """A price at the end of the year, or what the savings earned, no longer matters."""
    broker = account(session, "CTO Berlin", "cto", "DE")
    add_lot(session, settings, lot(broker, ETF, "06/03/2019", "10", "50"))
    price(session, ETF["isin"], date(2019, 12, 31), 60)
    details = {**SAVINGS_2020, "savings_interest": ""}
    fill(client, 2020, **details, contested="1")
    report = build(session, settings, 2020)
    assert report.missing_details == ["savings_interest"] and report.missing
    # Neither does an income without its FX rate, which gives no credit that year.
    receive(session, broker, "dividende", date(2020, 6, 12), 100, 15, MSFT["isin"], "M", "USD")
    assert build(session, settings, 2020).rows_without_rate == 1
    fill(client, 2020, **details, contested="0")
    assert build(session, settings, 2020).is_complete


def test_the_question_is_asked_for_2020_only(client: TestClient) -> None:
    assert 'name="contested"' in client.get(url(2020, "/details")).text
    for year in (2021, 2025, 2026):
        assert 'name="contested"' not in client.get(url(year, "/details")).text
    fill(client, 2020, contested="0")
    page = client.get(url(2020, "/details")).text
    field = page.split('name="contested"')[1].split("</select>")[0]
    assert '<option value="0" selected>' in field
    assert client.post(url(2020, "/details"), data={"contested": "2"}).status_code == 422
    [row] = [r for r in csv_rows(client, 2020) if r["name"] == "contested"]
    assert (row["kind"], row["to_check"]) == ("detail", "no")


# ---- taxes withheld abroad ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("year", "credit"),
    [(2020, 0), (2021, 0), (2022, 0), (2023, 0), (2024, 15), (2025, 15)],
)
def test_a_year_without_its_table_of_treaties_gives_no_foreign_credit_and_says_so(
    client: TestClient, session: Session, settings: Settings, year: int, credit: float
) -> None:
    broker = account(session, "CTO Berlin", "cto", "DE")
    receive(session, broker, "dividende", date(year, 6, 12), 100, 30, MSFT["isin"], "Microsoft")
    receive(session, broker, "dividende", date(year, 6, 12), 100, 15, "NL0010273215", "Société")
    report = build(session, settings, year)
    assert report.foreign_credit_eur == pytest.approx(credit)
    assert report.dutch_withheld_eur == pytest.approx(15)  # 15 % in each of these years
    said = "la liste officielle des conventions fiscales de" in text_of(client.get(url(year)).text)
    assert said is (credit == 0)
    checks = {r["name"]: r["to_check"] for r in csv_rows(client, year) if r["kind"] == "dividend"}
    assert checks == {"Microsoft": "" if credit else "no_treaty_table", "Société": ""}


# ---- the main home, how to declare, Private mode -----------------------------------------


def test_the_main_home_is_not_worked_out_before_2026(client: TestClient) -> None:
    page = client.get(url(2025)).text
    assert "Pécule ne calcule pas votre logement pour 2025" in text_of(page)
    assert 'id="tax-refund"' not in page and 'id="tax-saving"' not in page
    details = client.get(url(2025, "/details")).text
    assert 'name="work_owner"' not in details and 'name="refund_owner"' not in details
    assert 'id="tax-refund"' in client.get(url(2026)).text


def test_the_page_says_how_the_actual_return_is_declared(client: TestClient) -> None:
    def page(year: int) -> str:
        return text_of(client.get(url(year)).text)

    assert "au plus tard le 31/12/2026" in page(2021)
    assert "au plus tard le 31/12/2029" in page(2024)
    assert "avant le 31/12/2025" in page(2020)
    # From 2025 on, it is a part of the tax return.
    assert "Opgaaf werkelijk rendement »" not in page(2025) + page(2026)


def test_the_own_use_of_a_second_home_only_counts_from_2026(client: TestClient) -> None:
    assert "bijtelling" not in client.get(url(2025, "/details")).text
    assert "bijtelling" in client.get(url(2026, "/details")).text


@pytest.mark.parametrize("contested", ["0", "1"])
def test_private_mode_hides_both_methods(client: TestClient, contested: str) -> None:
    fill(client, 2020, **{**SAVINGS_2020, "partner": "1"}, contested=contested)
    client.cookies.set(PRIVATE_COOKIE, "1")
    page = client.get(url(2020)).text
    assert HIDDEN in page
    page = page.replace(f"61\u202f692,00{NBSP}€", "")  # the allowance of two, in the law
    assert re.findall(rf"\d{NBSP}[€$£]", page) == []
    assert "du patrimoine net" not in text_of(page)
