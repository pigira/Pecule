"""The French Tax reports of 2020 to 2024, on fictional accounts. The rates per country are those
of the notices 2047-NOT of each year (DECISIONS.md), typed here from the notices, not from the
app. Every expected amount is worked out by hand in the comments."""

import csv
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Envelope
from app.services import tax_report
from tests.conftest import add_lot, sell
from tests.test_tax_report import ETF, account, amounts, lot, receive, text_of

YEARS = [2020, 2021, 2022, 2023, 2024]


def build(session: Session, settings: Settings, year: int) -> tax_report.FrenchReport:
    session.expire_all()
    report = tax_report.build(session, settings, "fr", year)
    assert report is not None
    return report


@pytest.fixture
def abroad(session: Session) -> Envelope:
    return account(session, "CTO Berlin", "cto", "DE")


@pytest.mark.parametrize("year", YEARS)
def test_each_year_has_its_report(
    session: Session, settings: Settings, abroad: Envelope, year: int
) -> None:
    bought = add_lot(session, settings, lot(abroad, ETF, f"05/01/{year}", "10", "100"))
    sell(session, bought, {"trade_date": f"01/07/{year}", "quantity": "10", "unit_price": "130"})
    # 30 % withheld on 100, of which the treaty with the United States allows 15.
    receive(session, abroad, "dividende", date(year, 6, 12), 100, 30, "US0000000001", "Action")
    report = build(session, settings, year)

    # No box 8PL before 2025.
    assert amounts(report) == {"2DC": 100, "8VL": 15, "3VG": 300, "8UU": 1}
    # (300 + 100) x (12.8 % + 17.2 %) = 120, minus the credit of 15.
    assert report.tax_eur == pytest.approx(105)


# ---- treaties --------------------------------------------------------------------------


def received(
    session: Session, settings: Settings, envelope: Envelope, kind: str, day: date, country: str
) -> tuple[str, float]:
    """The box of 100 received from this country after 40 % of tax, and the credit it gives."""
    receive(session, envelope, kind, day, 100, 40, f"{country}0000000001", "Titre")
    row = build(session, settings, day.year).income[-1]
    assert row.box is not None
    return row.box.code, round(row.credit_eur, 2)


@pytest.mark.parametrize(
    ("year", "kind", "withheld", "credit"),
    [
        # Without a treaty, the doctrine (BOI-INT-CVB-DNK of 28 July 2016, § 170 to 200) gives back
        # the Danish tax, up to the French one: 12.8 % + 17.2 % of 100.
        (2020, "dividende", 27, 27),
        (2023, "dividende", 27, 27),
        (2023, "dividende", 40, 30),
        (2023, "interet", 22, 22),
        # The treaty: 15 % on dividends, and interest taxed in France only.
        (2024, "dividende", 27, 15),
        (2024, "interet", 22, 0),
    ],
)
def test_the_danish_tax_gives_a_credit_with_or_without_a_treaty(
    session: Session,
    settings: Settings,
    abroad: Envelope,
    year: int,
    kind: str,
    withheld: float,
    credit: float,
) -> None:
    receive(session, abroad, kind, date(year, 3, 1), 100, withheld, "DK0000000001", "Titre")
    [row] = build(session, settings, year).income
    assert row.box is not None
    assert row.box.code == ("2DC" if kind == "dividende" else "2TR")
    assert row.credit_eur == pytest.approx(credit)


@pytest.mark.parametrize(
    ("country", "day", "expected"),
    [
        # Suspended in part: the clause on administrative assistance that 2DC needs still applies.
        ("RU", date(2023, 8, 7), ("2DC", 15)),
        ("RU", date(2023, 8, 8), ("2DC", 0)),
        ("RU", date(2024, 1, 2), ("2DC", 0)),
        ("BY", date(2024, 5, 31), ("2DC", 15)),
        ("BY", date(2024, 6, 1), ("2DC", 0)),
        # The whole treaty stopped.
        ("ML", date(2024, 3, 4), ("2DC", 25)),
        ("ML", date(2024, 3, 5), ("2TS", 0)),
        ("NE", date(2024, 6, 4), ("2DC", 0)),  # a rule of its own, not applied here
        ("NE", date(2024, 6, 5), ("2TS", 0)),
        ("BF", date(2023, 11, 7), ("2DC", 0)),
        ("BF", date(2023, 11, 8), ("2TS", 0)),
        ("BF", date(2024, 1, 2), ("2TS", 0)),
    ],
)
def test_a_treaty_can_stop_within_a_year(
    session: Session,
    settings: Settings,
    abroad: Envelope,
    country: str,
    day: date,
    expected: tuple[str, float],
) -> None:
    assert received(session, settings, abroad, "dividende", day, country) == expected


@pytest.mark.parametrize(
    ("country", "kind", "year", "credit"),
    [
        # Notice, on the net amount: 14.7 % until 2023 (12.8 % of the gross), then 17.6 % (15 %).
        ("GR", "dividende", 2020, 12.8),
        ("GR", "dividende", 2023, 12.8),
        ("GR", "dividende", 2024, 15),
        ("GR", "interet", 2023, 10),
        ("GR", "interet", 2024, 5),
        # Absent until 2022.
        ("CO", "dividende", 2022, 0),
        ("CO", "dividende", 2023, 15),
        # "4 % ou 5 %, selon la nature du prêt": which one is unknown.
        ("CL", "interet", 2022, 0),
        ("CL", "interet", 2023, 10),
        # 17.7 %, but the text of the notice stops it at 10 % of the gross.
        ("KZ", "dividende", 2022, 10),
        ("KZ", "dividende", 2023, 10),
        ("KG", "dividende", 2022, 10),
        ("KG", "dividende", 2023, 15),
        # The text of the notices, until 2022: only the interest of "obligations participatives",
        # which Pécule cannot tell; and 10 % on dividends, below the 17.7 % of the table.
        ("NL", "interet", 2022, 0),
        ("NL", "interet", 2023, 10),
        ("PH", "dividende", 2022, 10),
        ("PH", "dividende", 2023, 15),
        ("XK", "dividende", 2024, 15),
        ("MD", "dividende", 2024, 0),
        ("MD", "dividende", 2025, 10),
    ],
)
def test_the_treaty_rate_is_that_of_the_year(
    session: Session,
    settings: Settings,
    abroad: Envelope,
    country: str,
    kind: str,
    year: int,
    credit: float,
) -> None:
    found = received(session, settings, abroad, kind, date(year, 2, 1), country)
    assert found[1] == credit


def test_the_report_says_what_was_paid_after_the_end_of_a_treaty(
    client: TestClient, session: Session, abroad: Envelope
) -> None:
    # Decided before that day, a dividend keeps its credit: Pécule only knows when it was paid.
    sentence = "après l'arrêt de la convention fiscale"
    url = "/fiscalite?country=fr&year=2023"
    receive(session, abroad, "dividende", date(2023, 8, 7), 100, 15, "RU0000000001", "Avant")
    assert sentence not in text_of(client.get(url).text)
    receive(session, abroad, "dividende", date(2023, 8, 8), 100, 15, "RU0000000001", "Après")
    assert f"1 revenu a été payé {sentence}" in text_of(client.get(url).text)


# ---- the page, on paper and in a file --------------------------------------------------


@pytest.mark.parametrize("year", [*YEARS, 2025])
def test_the_downloads_and_the_notes_of_each_year(
    client: TestClient, session: Session, abroad: Envelope, year: int
) -> None:
    receive(session, abroad, "dividende", date(year, 6, 12), 100, 30, "US0000000001", "Action")
    query = f"country=fr&year={year}"
    page = client.get(f"/fiscalite?{query}").text
    printed = client.get(f"/fiscalite/imprimer?{query}").text
    for text in (text_of(page), text_of(printed)):
        assert "15,00 €" in text  # 100 x 30 % - 15 of credit
        # The two social rates only differ in 2025, and only its return has a box 8PL.
        assert ("Les prélèvements sociaux de 2025" in text) == (year == 2025)
        assert ("pourrait être celui des plus-values" in text) == (year == 2025)
        assert ("8PL" in text) == (year == 2025)
    assert f"notices{year}/2047" in page

    rows = list(csv.DictReader(client.get(f"/fiscalite/rapport.csv?{query}").text.splitlines()))
    [row] = [row for row in rows if row["kind"] == "dividend"]
    assert (row["box"], row["credit_box"], float(row["credit_eur"])) == ("2DC", "8VL", 15)
    assert row["net_box"] == ("8PL" if year == 2025 else "")


@pytest.mark.parametrize(("year", "is_marked"), [(2020, True), (2021, True), (2022, False)])
def test_a_box_that_could_not_be_read_is_marked(
    client: TestClient, abroad: Envelope, year: int, is_marked: bool
) -> None:
    page = text_of(client.get(f"/fiscalite?country=fr&year={year}").text)
    assert "8UU" in page
    assert ("numéro de case à vérifier" in page) == is_marked
