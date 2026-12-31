"""The Carried-forward losses that Pécule works out from the earlier years, on fictional accounts.
Every expected amount is worked out by hand in the comments."""

import csv
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import taxation
from app.config import Settings
from app.formatting import HIDDEN, NBSP
from app.models import Envelope, Transaction
from app.services import tax_report
from app.taxation import CarriedLoss
from app.web import PRIVATE_COOKIE
from tests.conftest import MSFT, add_lot, sell
from tests.test_tax_report import ETF, account, lot, section_of, text_of

# ---- the rule: nothing but amounts per year ----------------------------------------------


@pytest.mark.parametrize(
    ("gain", "taxable", "used", "left"),
    [(20_000, 0, [8_000, 2_000], [0, 2_000]), (40_000, 18_000, [8_000, 4_000], [0, 0])],
)
def test_the_official_example(
    gain: float, taxable: float, used: list[float], left: list[float]
) -> None:
    """BOI-RPPM-PVBMI-20-10-40, example 3: a gain of 20 000 or 40 000 in N, a loss of 10 000 in
    the same year, 8 000 left from N-8 and 4 000 from N-3."""
    nets = {2017: -8_000, 2022: -4_000, 2025: gain - 10_000}
    losses = taxation.carried_losses(nets, {}, 2025)
    assert [loss.year for loss in losses] == [2017, 2022]
    assert [loss.used_eur for loss in losses] == used
    assert [loss.left_eur for loss in losses] == left
    available = sum(loss.available_eur for loss in losses)
    assert taxation.offset_losses([gain, -10_000], available).taxable_eur == taxable


@pytest.mark.parametrize(("year", "used"), [(2020, 100), (2021, 0)])
def test_a_loss_serves_for_ten_years(year: int, used: float) -> None:
    losses = taxation.carried_losses({2010: -100, year: 500}, {}, year)
    assert sum(loss.used_eur for loss in losses) == used


def test_a_typed_amount_goes_with_the_last_loss_it_may_hold() -> None:
    """Typed for 2011, it holds losses of 2010 at the latest."""
    assert taxation.carried_losses({2011: 0, 2020: 50}, {2011: 100}, 2020) == [
        CarriedLoss(2011, True, 100, used_eur=50)
    ]
    assert taxation.carried_losses({2011: 0, 2021: 50}, {2011: 100}, 2021) == []


def test_what_is_typed_stands_for_all_that_came_before() -> None:
    nets = {2020: -100, 2021: -30, 2022: 40, 2023: 500}
    # 70 typed for 2021 replace the 100 of 2020. The loss of 2021 comes on top.
    assert taxation.carried_losses(nets, {2021: 70}, 2023) == [
        CarriedLoss(2021, True, 70, used_before_eur=40, used_eur=30),
        CarriedLoss(2021, False, 30, used_eur=30),
    ]
    assert taxation.carried_losses(nets, {2023: 0}, 2023) == []


def test_a_float_residue_is_not_a_loss_that_is_left() -> None:
    """420 - 270.90 - 149.10 leaves 1.1e-13 in floats."""
    nets = {2022: 7 * 138.7 - 700, 2023: 7 * 121.3 - 700, 2024: 350}
    [loss] = taxation.carried_losses(nets, {2022: 420}, 2024)
    assert (loss.available_eur, loss.used_eur) == (0, 0)


# ---- through the report ------------------------------------------------------------------


@pytest.fixture
def broker(session: Session) -> Envelope:
    session.get(Envelope, 1).country = "FR"
    return account(session, "CTO Paris", "cto", "FR")


@pytest.fixture
def three_years(session: Session, settings: Settings, broker: Envelope) -> int:
    """At an average of 100: -400 in 2021, +150 in 2022, +500 in 2023. Gives the Lot."""
    bought = add_lot(session, settings, lot(broker, ETF, "05/01/2021", "100", "100"))
    for day, unit_price in (("01/07/2021", "60"), ("01/07/2022", "115"), ("01/07/2023", "150")):
        sell(session, bought, {"trade_date": day, "quantity": "10", "unit_price": unit_price})
    return bought


def build(session: Session, settings: Settings, year: int) -> tax_report.FrenchReport:
    session.expire_all()
    report = tax_report.build(session, settings, "fr", year)
    assert report is not None
    return report


def url(year: int, page: str = "") -> str:
    return f"/fiscalite{page}?country=fr&year={year}"


def fill(client: TestClient, year: int, **details: str) -> None:
    answer = client.post(url(year, "/details"), data=details, follow_redirects=False)
    assert answer.status_code == 303, answer.text


def test_a_later_year_uses_only_what_is_left(
    session: Session, settings: Settings, three_years: int
) -> None:
    assert build(session, settings, 2021).gains.loss_eur == pytest.approx(400)
    second = build(session, settings, 2022)
    assert (second.gains.prior_used_eur, second.gains.taxable_eur) == pytest.approx((150, 0))
    third = build(session, settings, 2023)
    # 400 - 150 = 250 are left: 500 - 250.
    assert (third.gains.prior_used_eur, third.gains.taxable_eur) == pytest.approx((250, 250))
    assert third.tax_eur == pytest.approx(75)  # 30 %
    [loss] = third.carried_losses
    assert (loss.year, loss.amount_eur, loss.used_before_eur, loss.used_eur, loss.left_eur) == (
        pytest.approx((2021, 400, 150, 250, 0))
    )


def test_a_typed_amount_replaces_the_computed_one_and_the_next_year_follows(
    client: TestClient, session: Session, settings: Settings, three_years: int
) -> None:
    fill(client, 2022, prior_losses="200")
    assert build(session, settings, 2022).gains.prior_used_eur == pytest.approx(150)
    # 200 - 150 = 50 are left: 500 - 50.
    assert build(session, settings, 2023).gains.taxable_eur == pytest.approx(450)
    fill(client, 2022, prior_losses="0")
    assert build(session, settings, 2022).gains.taxable_eur == pytest.approx(150)
    assert build(session, settings, 2023).gains.taxable_eur == pytest.approx(500)


def test_a_sale_added_or_corrected_in_an_earlier_year_changes_the_later_reports(
    client: TestClient, session: Session, settings: Settings, three_years: int
) -> None:
    sale = sell(
        session, three_years, {"trade_date": "02/11/2021", "quantity": "10", "unit_price": "90"}
    )
    # 100 more: 350 are left for 2023.
    assert build(session, settings, 2023).gains.taxable_eur == pytest.approx(150)
    row = session.get(Transaction, getattr(sale, "id", sale))
    assert row is not None and row.is_sale
    row.unit_price = 80
    session.commit()
    assert build(session, settings, 2023).gains.taxable_eur == pytest.approx(50)


def test_a_computed_amount_is_marked_and_leaves_the_report_incomplete(
    client: TestClient, session: Session, settings: Settings, three_years: int
) -> None:
    fill(client, 2023, already_paid="0")
    assert not build(session, settings, 2023).is_complete
    page = client.get(url(2023)).text
    assert "Incomplet" in text_of(page)
    card = text_of(section_of(page, "Moins-values des années précédentes"))
    assert "calculé par Pécule, à vérifier" in card
    assert "2021 400,00 € 150,00 € 250,00 € 0,00 €" in card
    # What Pécule cannot know.
    assert "autre courtier" in card and "avant 2020" in card

    fill(client, 2023, already_paid="0", prior_losses="250")
    assert build(session, settings, 2023).is_complete
    page = client.get(url(2023)).text
    assert "calculé par Pécule" not in text_of(page)
    assert "plus de dix ans" in text_of(section_of(page, "Moins-values des années précédentes"))


def test_a_loss_that_no_gain_uses_is_still_to_be_checked(
    client: TestClient, session: Session, settings: Settings, three_years: int
) -> None:
    """Nothing was sold in 2024 at a gain, but the next years depend on the amount."""
    sell(session, three_years, {"trade_date": "02/11/2021", "quantity": "10", "unit_price": "10"})
    fill(client, 2024, already_paid="0")
    report = build(session, settings, 2024)
    # 400 + 900 - 150 - 500 = 650, in one loss of 1 300.
    assert [loss.left_eur for loss in report.carried_losses] == pytest.approx([650])
    assert not report.is_complete
    fill(client, 2024, already_paid="0", prior_losses="650")
    assert build(session, settings, 2024).is_complete


def test_without_any_loss_nothing_changes(
    client: TestClient, session: Session, settings: Settings, broker: Envelope
) -> None:
    report = build(session, settings, 2023)
    assert report.carried_losses == [] and report.is_complete
    assert "Moins-values des années précédentes" not in client.get(url(2023)).text


def test_an_earlier_sale_without_its_rate_is_named_until_an_amount_is_typed(
    client: TestClient, session: Session, settings: Settings, broker: Envelope
) -> None:
    dollars = {"fx_rate": "1", "fx_source": "manual"}
    bought = add_lot(session, settings, lot(broker, MSFT, "05/01/2021", "10", "400", **dollars))
    sell(session, bought, {"trade_date": "01/07/2021", "quantity": "5", "unit_price": "300",
                           "fx_rate": "1"})  # fmt: skip
    assert build(session, settings, 2022).rows_without_rate == 0
    session.get(Transaction, getattr(bought, "id", bought)).fx_rate = None
    session.commit()
    assert build(session, settings, 2021).rows_without_rate == 1
    report = build(session, settings, 2022)
    assert (report.rows_without_rate, report.earlier_rows_without_rate) == (0, 1)
    assert "derrière les ventes des années précédentes" in text_of(client.get(url(2022)).text)
    fill(client, 2022, prior_losses="500")
    assert build(session, settings, 2022).earlier_rows_without_rate == 0


def test_the_details_page_shows_the_computed_amount_beside_the_field(
    client: TestClient, session: Session, three_years: int
) -> None:
    page = text_of(client.get(url(2023, "/details")).text)
    assert "Pécule calcule 250,00 €" in page
    assert "Pécule n'en trouve aucune" in text_of(client.get(url(2021, "/details")).text)
    assert "Les moins-values servent aussi aux années suivantes" in page
    # Beside a typed one, it is still that of Pécule.
    fill(client, 2023, prior_losses="80")
    assert "Pécule calcule 250,00 €" in text_of(client.get(url(2023, "/details")).text)
    # A refused form keeps it.
    refused = client.post(url(2023, "/details"), data={"prior_losses": "-1"})
    assert "Pécule calcule 250,00 €" in text_of(refused.text)


def test_the_csv_and_the_printable_page_hold_the_detail(
    client: TestClient, session: Session, three_years: int
) -> None:
    client.cookies.set(PRIVATE_COOKIE, "1")
    for path in ("", "/details"):
        # The average price of one share says nothing of what is held.
        page = re.sub(r'data-label="Prix moyen">.*?</td>', "", client.get(url(2023, path)).text)
        assert re.findall(rf"\d{NBSP}€", page) == []
    assert HIDDEN in section_of(client.get(url(2023)).text, "Moins-values des années précédentes")
    assert "2021 400,00 € 150,00 € 250,00 € 0,00 €" in text_of(
        client.get(url(2023, "/imprimer")).text
    )

    rows = list(csv.DictReader(client.get(url(2023, "/rapport.csv")).text.splitlines()))
    found = {r["kind"]: r for r in rows if "loss" in r["kind"]}
    assert {kind: float(r["amount_eur"] or r["taxable_gain_eur"]) for kind, r in found.items()} == {
        "carried_loss": 400, "carried_loss_used_before": 150, "carried_loss_used": 250,
        "carried_loss_left": 0, "prior_losses_used": -250,
    }  # fmt: skip
    assert (found["carried_loss"]["date"], found["carried_loss"]["to_check"]) == (
        "2021",
        "computed",
    )


def test_a_typed_amount_is_named_in_the_later_years(client: TestClient, three_years: int) -> None:
    fill(client, 2022, prior_losses="200")
    page = section_of(client.get(url(2023)).text, "Moins-values des années précédentes")
    assert "Montant tapé pour 2022 200,00 € 150,00 € 50,00 € 0,00 €" in text_of(page)
    hint = text_of(client.get(url(2023, "/details")).text)
    assert "Pécule calcule 50,00 € d'après le montant tapé pour 2022 et vos ventes depuis" in hint

    def row() -> tuple[str, str, str]:
        rows = csv.DictReader(client.get(url(2023, "/rapport.csv")).text.splitlines())
        [found] = [r for r in rows if r["kind"] == "carried_loss"]
        return found["date"], found["name"], found["to_check"]

    # Typed for 2022, but what is left of it for 2023 is worked out.
    assert row() == ("2022", "typed_amount", "computed")
    fill(client, 2023, prior_losses="50")
    assert row() == ("2023", "typed_amount", "")


def test_the_english_page(client: TestClient, three_years: int) -> None:
    client.cookies.set("pecule_language", "en")
    page = section_of(client.get(url(2023)).text, "Losses of previous years")
    assert "worked out by Pécule, to be checked" in text_of(page)


def test_only_taxed_accounts_give_losses(session: Session, settings: Settings) -> None:
    pea = account(session, "PEA Test", "pea", "FR")
    bought = add_lot(session, settings, lot(pea, ETF, "05/01/2021", "10", "100"))
    sell(session, bought, {"trade_date": "01/07/2021", "quantity": "10", "unit_price": "10"})
    assert build(session, settings, 2022).carried_losses == []


def test_a_loss_from_before_2020_is_left_out(
    session: Session, settings: Settings, broker: Envelope
) -> None:
    """No rules for that year: it is for the owner to type."""
    bought = add_lot(session, settings, lot(broker, ETF, "05/01/2018", "20", "100"))
    sell(session, bought, {"trade_date": "01/07/2019", "quantity": "10", "unit_price": "10"})
    sell(session, bought, {"trade_date": "01/07/2020", "quantity": "10", "unit_price": "95"})
    [loss] = build(session, settings, 2021).carried_losses
    assert (loss.year, loss.amount_eur) == (2020, pytest.approx(50))
