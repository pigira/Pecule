"""The Progressive scale beside the Flat tax in the French Tax report, on fictional accounts.
Every expected amount is worked out by hand in the comments."""

import csv
import re
from datetime import date
from html import unescape

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings
from app.formatting import HIDDEN, NBSP
from app.models import Envelope
from app.services import tax_report
from app.services.french_scale import ScaleComparison
from app.web import PRIVATE_COOKIE
from tests.conftest import add_lot, sell
from tests.test_tax_report import ETF, account, lot, receive, section_of, text_of

SHARE = {**ETF, "isin": "FR0000120271", "name": "Action Test", "asset_type": "stock"}
TITLE = "Taux forfaitaire ou barème progressif"


def url(year: int, page: str = "") -> str:
    return f"/fiscalite{page}?country=fr&year={year}"


def fill(client: TestClient, year: int, **data: str) -> None:
    answer = client.post(url(year, "/details"), data=data, follow_redirects=False)
    assert answer.status_code == 303, text_of(answer.text)


def household(client: TestClient, year: int, income: str, couple: str = "0",
              parts: str = "1") -> None:  # fmt: skip
    fill(client, year, household_income=income, household_couple=couple, household_parts=parts)


def build(session: Session, settings: Settings, year: int) -> tax_report.FrenchReport:
    session.expire_all()
    report = tax_report.build(session, settings, "fr", year)
    assert report is not None
    return report


def compared(session: Session, settings: Settings, year: int) -> ScaleComparison:
    scale = build(session, settings, year).scale
    assert scale is not None
    return scale


@pytest.fixture
def france(session: Session) -> Envelope:
    return account(session, "CTO Paris", "cto", "FR")


@pytest.fixture
def abroad(session: Session) -> Envelope:
    return account(session, "CTO Berlin", "cto", "DE")


def trade(session: Session, settings: Settings, envelope: Envelope, asset: dict, bought: str,
          sold: str, quantity: str, price: str, sold_price: str) -> None:  # fmt: skip
    first = add_lot(session, settings, lot(envelope, asset, bought, quantity, price))
    sell(session, first, {"trade_date": sold, "quantity": quantity, "unit_price": sold_price})


# ---- the comparison ----------------------------------------------------------------------


def test_a_household_without_tax_pays_less_at_the_scale(
    client: TestClient, session: Session, settings: Settings, france: Envelope
) -> None:
    trade(session, settings, france, SHARE, "05/01/2023", "01/07/2024", "10", "100", "200")
    household(client, 2024, "5000")
    scale = compared(session, settings, 2024)
    # 6 000 is below 11 497: only the social charges are left, 17.2 % of 1 000.
    assert (scale.income_tax_eur, scale.tax_eur) == pytest.approx((0, 172))
    assert scale.flat_eur == pytest.approx(300)
    assert scale.lower == "scale"
    assert scale.difference_eur == pytest.approx(128)


def test_a_household_at_41_percent_pays_more(
    client: TestClient, session: Session, settings: Settings, france: Envelope
) -> None:
    trade(session, settings, france, SHARE, "05/01/2023", "01/07/2024", "10", "100", "200")
    household(client, 2024, "100000")
    scale = compared(session, settings, 2024)
    assert scale.tax_eur == pytest.approx(410 + 172)
    assert scale.lower == "flat"


def test_a_gain_that_crosses_a_bracket_is_taxed_at_both_rates(
    client: TestClient, session: Session, settings: Settings, france: Envelope
) -> None:
    trade(session, settings, france, SHARE, "05/01/2023", "01/07/2024", "10", "100", "200")
    household(client, 2024, "58230", "1", "2")
    # 58 630 is the threshold for two parts, and the décote has ended: 400 at 11 %, 600 at 30 %.
    assert compared(session, settings, 2024).income_tax_eur == pytest.approx(44 + 180)


def test_dividends_get_an_allowance_and_a_part_of_the_social_charges_is_deducted(
    client: TestClient, session: Session, settings: Settings, france: Envelope
) -> None:
    receive(session, france, "dividende", date(2024, 5, 5), 1000, 0, "FR0000120271")
    receive(session, france, "interet", date(2024, 5, 5), 500)
    household(client, 2024, "50000")
    scale = compared(session, settings, 2024)
    # 1 000 x 60 % + 500 - 6.8 % of 1 500 = 998, at 30 %.
    assert scale.dividend_allowance_eur == pytest.approx(400)
    assert scale.deducted_social_eur == pytest.approx(102)
    assert scale.income_tax_eur == pytest.approx(998 * 0.30)
    assert scale.social_eur == pytest.approx(1500 * 0.172)
    assert scale.social_to_deduct_next_year_eur == 0


def test_the_distributions_of_a_fund_get_no_allowance(
    client: TestClient, session: Session, settings: Settings, france: Envelope
) -> None:
    add_lot(session, settings, lot(france, ETF, "05/01/2024", "10", "100"))
    receive(session, france, "dividende", date(2024, 5, 5), 1000, 0, ETF["isin"])
    household(client, 2024, "50000")
    scale = compared(session, settings, 2024)
    # In 2TS. The Income has no Asset, but its ISIN is known: 1 000 - 68, at 30 %.
    assert scale.dividend_allowance_eur == 0
    assert scale.income_tax_eur == pytest.approx(932 * 0.30)


def test_social_charges_paid_the_next_year_are_deducted_the_next_year(
    client: TestClient, session: Session, settings: Settings, abroad: Envelope
) -> None:
    trade(session, settings, abroad, SHARE, "05/01/2024", "01/07/2025", "10", "100", "200")
    receive(session, abroad, "interet", date(2025, 5, 5), 500)
    household(client, 2025, "50000")
    scale = compared(session, settings, 2025)
    # 6.8 points in 2025 too, although the social charges on gains rose to 18.6 %.
    assert scale.deducted_social_eur == 0
    assert scale.social_to_deduct_next_year_eur == pytest.approx(1500 * 0.068)
    assert scale.income_tax_eur == pytest.approx(1500 * 0.30)
    assert scale.social_eur == pytest.approx(1000 * 0.186 + 500 * 0.172)


def test_the_relief_and_the_parts_are_those_of_the_whole_household(
    client: TestClient, session: Session, settings: Settings, france: Envelope
) -> None:
    trade(session, settings, france, SHARE, "05/01/2023", "01/07/2025", "10", "100", "200")
    household(client, 2025, "89000", "1", "2,5")
    scale = compared(session, settings, 2025)
    # Service-Public F1419, a couple with a child at 90 000: 11 400.98, the parts being capped.
    assert scale.tax_with_eur == pytest.approx(11_400.98, abs=0.5)
    assert scale.income_tax_eur == pytest.approx(300)


@pytest.mark.parametrize("year", [2020, 2021, 2022, 2023, 2024, 2025])
def test_every_year_offers_the_scale(
    client: TestClient, session: Session, settings: Settings, france: Envelope, year: int
) -> None:
    receive(session, france, "interet", date(year, 5, 5), 1000)
    household(client, year, "50000")
    # 1 000 - 68, at 30 %.
    assert compared(session, settings, year).income_tax_eur == pytest.approx(279.60)


# ---- foreign tax credit --------------------------------------------------------------------


def test_the_credit_is_limited_by_the_average_rate(
    client: TestClient, session: Session, settings: Settings, abroad: Envelope
) -> None:
    """As the calculator of the tax authority: the income tax x net income / whole income, then
    the social charges on that income."""
    # Without a treaty, the Danish tax counts in full, up to 30 %.
    receive(session, abroad, "dividende", date(2023, 5, 5), 1000, 300, "DK0000000001")
    household(client, 2023, "9400")
    scale = compared(session, settings, 2023)
    # 10 000 of income: no income tax. The credit stops at the social charges.
    assert scale.credit_eur == pytest.approx(172)
    assert scale.tax_eur == pytest.approx(0)

    household(client, 2023, "49400")
    scale = compared(session, settings, 2023)
    # Tax on 50 000: 15 000 - 6 713.77 = 8 286.23, for 700 net out of 50 000.
    assert scale.credit_eur == pytest.approx(172 + 8_286.23 * 700 / 50_000, abs=0.01)


def test_the_credit_of_an_account_in_france_stops_at_the_income_tax(
    client: TestClient, session: Session, settings: Settings, france: Envelope
) -> None:
    receive(session, france, "dividende", date(2024, 5, 5), 1000, 150, "US0000000001")
    household(client, 2024, "0")
    scale = compared(session, settings, 2024)
    assert (scale.credit_eur, scale.tax_eur) == pytest.approx((0, 172))
    # At the flat rate, the credit stops at the 128 of income tax: it is not paid back.
    assert (scale.flat_credit_eur, scale.flat_eur) == pytest.approx((128, 172))
    assert scale.lower is None
    assert "22,00 €" in text_of(section_of(client.get(url(2024)).text, TITLE)).replace(NBSP, " ")
    household(client, 2024, "50000")
    assert compared(session, settings, 2024).credit_eur == pytest.approx(150)


def test_the_two_credits_share_the_income_tax(
    client: TestClient, session: Session, settings: Settings, france: Envelope, abroad: Envelope
) -> None:
    for envelope in (france, abroad):
        receive(session, envelope, "dividende", date(2024, 5, 5), 1000, 150, "US0000000001")
    household(client, 2024, "0")
    scale = compared(session, settings, 2024)
    # Income tax of 256 at the flat rate: 128 go to the credit abroad (150), 128 are left.
    assert scale.flat_credit_eur == pytest.approx(150 + 128)
    # None at the scale: the credit abroad still lowers the social charges.
    assert scale.credit_eur == pytest.approx(150)


# ---- shares bought before 2018 --------------------------------------------------------------


@pytest.mark.parametrize(
    ("bought", "allowance"), [("05/01/2015", 650), ("05/01/2017", 500), ("05/01/2018", 0)]
)
def test_the_holding_allowance_of_a_share(
    client: TestClient, session: Session, settings: Settings, france: Envelope, bought: str,
    allowance: float,
) -> None:  # fmt: skip
    trade(session, settings, france, SHARE, bought, "01/07/2024", "10", "100", "200")
    household(client, 2024, "50000")
    scale = compared(session, settings, 2024)
    assert scale.holding_allowance_eur == pytest.approx(allowance)
    assert scale.income_tax_eur == pytest.approx((1000 - allowance) * 0.30)
    # Social charges ignore it, and so does the part that can be deducted.
    assert scale.social_eur == pytest.approx(172)
    assert scale.social_to_deduct_next_year_eur == pytest.approx(68)


def test_a_sale_over_two_purchases_follows_the_average_price(
    client: TestClient, session: Session, settings: Settings, france: Envelope
) -> None:
    first = add_lot(session, settings, lot(france, SHARE, "05/01/2015", "10", "100"))
    add_lot(session, settings, lot(france, SHARE, "05/01/2020", "10", "300"))
    sell(session, first, {"trade_date": "01/07/2024", "quantity": "15", "unit_price": "260"})
    household(client, 2024, "50000")
    scale = compared(session, settings, 2024)
    # Average 200, gain 15 x 60 = 900: ten shares of 2015 (600), five of 2020 (300).
    assert [(s.bought_on.year, s.quantity, s.gain_eur, s.rate) for s in scale.slices] == [
        (2015, pytest.approx(10), pytest.approx(600), 0.65),
        (2020, pytest.approx(5), pytest.approx(300), 0),
    ]
    assert scale.holding_allowance_eur == pytest.approx(390)


def test_losses_lower_first_the_gains_without_an_allowance(
    client: TestClient, session: Session, settings: Settings, france: Envelope
) -> None:
    trade(session, settings, france, SHARE, "05/01/2015", "01/07/2024", "10", "100", "200")
    recent = {**SHARE, "isin": "FR0000120578", "name": "Récente"}
    trade(session, settings, france, recent, "05/01/2023", "01/07/2024", "10", "100", "130")
    losing = {**SHARE, "isin": "US5949181045", "name": "Perdante"}
    trade(session, settings, france, losing, "05/01/2015", "01/07/2024", "10", "100", "80")
    fill(client, 2024, household_income="50000", household_couple="0", household_parts="1",
         prior_losses="300")  # fmt: skip
    scale = compared(session, settings, 2024)
    # Losses: 200 of the year and 300 before. 300 on the recent share, 200 on the old one.
    assert scale.holding_allowance_eur == pytest.approx(0.65 * 800)


def test_a_net_loss_gives_no_allowance(
    client: TestClient, session: Session, settings: Settings, france: Envelope
) -> None:
    trade(session, settings, france, SHARE, "05/01/2015", "01/07/2024", "10", "100", "110")
    losing = {**SHARE, "isin": "US5949181045", "name": "Perdante"}
    trade(session, settings, france, losing, "05/01/2023", "01/07/2024", "10", "100", "50")
    household(client, 2024, "50000")
    scale = compared(session, settings, 2024)
    assert (scale.holding_allowance_eur, scale.tax_eur) == (0, 0)
    assert scale.lower is None


def test_a_fund_is_listed_and_gets_no_allowance(
    client: TestClient, session: Session, settings: Settings, france: Envelope
) -> None:
    trade(session, settings, france, ETF, "05/01/2015", "01/07/2024", "10", "100", "200")
    household(client, 2024, "50000")
    scale = compared(session, settings, 2024)
    assert scale.holding_allowance_eur == 0
    assert scale.unknown_funds == [ETF["name"]]
    assert ETF["name"] in text_of(section_of(client.get(url(2024)).text, TITLE))


# ---- what the owner types ---------------------------------------------------------------------


@pytest.mark.parametrize("missing", ["household_income", "household_couple", "household_parts"])
def test_without_the_three_details_the_report_is_the_same(
    client: TestClient, session: Session, settings: Settings, france: Envelope, missing: str
) -> None:
    trade(session, settings, france, SHARE, "05/01/2015", "01/07/2024", "10", "100", "200")
    fill(client, 2024, prior_losses="0", already_paid="0")
    pages = [client.get(url(2024, page)).text for page in ("", "/imprimer", "/rapport.csv")]
    details = {"household_income": "50000", "household_couple": "0", "household_parts": "1"}
    del details[missing]
    fill(client, 2024, prior_losses="0", already_paid="0", **details)
    assert [client.get(url(2024, p)).text for p in ("", "/imprimer", "/rapport.csv")] == pages
    report = build(session, settings, 2024)
    assert report.scale is None


def test_the_situation_and_the_parts_come_from_the_nearest_year(client: TestClient) -> None:
    household(client, 2021, "40000", "0", "1")
    household(client, 2024, "60000", "1", "2,5")

    def fields(year: int) -> tuple[str, str, str]:
        page = client.get(url(year, "/details")).text
        income, parts = (
            re.findall(rf'name="household_{name}" value="([^"]*)"', page)[0]
            for name in ("income", "parts")
        )
        select = re.findall(r'<select id="household_couple".*?</select>', page, flags=re.S)[0]
        return income, re.findall(r'value="([^"]*)" selected', select)[0], parts

    # Never the income: a wrong amount would go unnoticed.
    assert fields(2025) == ("", "1", "2,5")
    assert fields(2020) == ("", "0", "1")
    assert fields(2022) == ("", "0", "1")
    assert fields(2024) == ("60000", "1", "2,5")
    assert "repris de 2024" in text_of(client.get(url(2025, "/details")).text)
    assert "repris de" not in text_of(client.get(url(2024, "/details")).text)

    # A year that has one of the two keeps it, and takes the other.
    fill(client, 2025, household_parts="3")
    assert fields(2025) == ("", "1", "3")


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"household_income": "-1"}, "Ne peut pas être négatif"),
        ({"household_parts": "0,5"}, "Au moins une part"),
        ({"household_parts": "1,3"}, "par quarts"),
        ({"household_couple": "1", "household_parts": "1,5"}, "Au moins deux parts"),
        ({"household_couple": "2"}, "Valeur invalide"),
    ],
)
def test_an_impossible_household_is_refused(client: TestClient, data: dict, message: str) -> None:
    answer = client.post(url(2024, "/details"), data=data)
    assert answer.status_code == 422
    assert message in text_of(answer.text)


# ---- the page, the paper, the CSV ------------------------------------------------------------


@pytest.fixture
def filled(
    client: TestClient, session: Session, settings: Settings, france: Envelope
) -> TestClient:
    trade(session, settings, france, SHARE, "05/01/2015", "01/07/2024", "10", "100", "200")
    household(client, 2024, "50123")
    return client


def test_the_page_compares_the_two_without_advice(filled: TestClient) -> None:
    card = text_of(section_of(filled.get(url(2024)).text, TITLE))
    # 1 000 - 650, at 30 %, and 172 of social charges, against 300.
    assert "277,00 €" in card and "300,00 €" in card
    assert "le barème progressif donne 23,00 € de moins" in card
    assert "pas un conseil" in card
    assert "250 000 €" in card and "500 000 €" in card
    page = text_of(filled.get(url(2024)).text)
    assert "(case 2OP) et la contribution sur les hauts revenus ne sont pas calculées" not in page
    assert "Calculateur de la DGFiP" in page


def test_private_mode_hides_the_household_and_both_amounts(filled: TestClient) -> None:
    files = filled.get(url(2024, "/rapport.csv")).text
    filled.cookies.set(PRIVATE_COOKIE, "1")
    card = section_of(filled.get(url(2024)).text, TITLE)
    assert HIDDEN in card
    text = text_of(card)
    for hidden in ("50 123", "277,00", "300,00", "23,00"):
        assert hidden not in text
    printed = text_of(filled.get(url(2024, "/imprimer")).text)
    for amount in ("50 123,00 €", "277,00 €", "300,00 €", "650,00 €"):
        assert amount in printed
    assert f"277,00{NBSP}€" in unescape(filled.get(url(2024, "/imprimer")).text)
    assert filled.get(url(2024, "/rapport.csv")).text == files


def test_the_csv_holds_everything(filled: TestClient) -> None:
    rows = list(csv.DictReader(filled.get(url(2024, "/rapport.csv")).text.splitlines()))
    [parts] = [row for row in rows if row["kind"] == "household_parts"]
    assert (parts["name"], parts["quantity"]) == ("single", "1.0")
    amounts = {row["kind"]: float(row["amount_eur"]) for row in rows
               if row["kind"].startswith(("household_income", "scale", "flat"))}  # fmt: skip
    assert amounts == pytest.approx(
        {
            "household_income": 50_123,
            "scale_dividend_allowance": 0,
            "scale_holding_allowance": 650,
            "scale_deducted_social": 0,
            "scale_deducted_social_next_year": 68,
            "scale_taxable_income": 50_473,
            "scale_income_tax_with": 50_473 * 0.30 - 6_834.52,
            "scale_income_tax_without": 50_123 * 0.30 - 6_834.52,
            "scale_social": 172,
            "scale_credit": 0,
            "scale_tax": 277,
            "flat_tax": 300,
        },
        abs=0.01,
    )
    [held] = [row for row in rows if row["kind"] == "holding_period"]
    assert (held["date"], held["quantity"], held["taxable_gain_eur"]) == (
        "2015-01-05",
        "10.0",
        "1000.0",
    )
    assert held["holding_allowance_pct"] == "65.0"
