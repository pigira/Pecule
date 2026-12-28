"""The Latent exit tax of an Exit-taxed Envelope, on its Total gain (the maths: test_calc.py)."""

import re
from datetime import date
from html import unescape

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Envelope, Income, RecordedSplit, Transaction
from app.schemas import EnvelopeForm
from app.services import envelopes, pricing
from app.services.portfolio import PortfolioView, build_portfolio
from tests.conftest import MANUAL_FUND_LOT, add_lot, sell

FUND = {**MANUAL_FUND_LOT, "trade_date": "02/01/2026", "fees": "0"}
OTHER_FUND = {"isin": "FR0000120271", "name": "Autre fonds"}
OPEN_ONLY = "sur les positions ouvertes uniquement"
TOTAL_GAIN = "sur le gain total du compte"


def new_envelope(session: Session, envelope_type: str, rate: str = "30") -> Envelope:
    """Without fees; its gains are taxed at one rate."""
    form = EnvelopeForm(
        name=f"Compte {envelope_type}", envelope_type=envelope_type, exit_tax_rate_before_pct=rate
    )
    return envelopes.create_envelope(session, form)


@pytest.fixture
def buy(session: Session, settings: Settings):
    def _buy(envelope: Envelope, quantity: str, price: str, **values: str) -> int:
        """Priced by hand: worth its last purchase price until `reprice`."""
        lot = {**FUND, "envelope_id": str(envelope.id), "quantity": quantity, "unit_price": price}
        return add_lot(session, settings, {**lot, **values})

    return _buy


@pytest.fixture
def reprice(session: Session, settings: Settings):
    def _reprice(lot_id: int, price: float) -> None:
        asset = session.get(Transaction, lot_id).asset
        pricing.set_manual_price(session, asset, price, settings)

    return _reprice


@pytest.fixture
def portfolio(session: Session, settings: Settings):
    def _portfolio(**selection) -> PortfolioView:
        session.expire_all()
        return build_portfolio(session, settings, **selection)

    return _portfolio


def sell_at(session: Session, lot_id: int, quantity: str, price: str) -> None:
    day = {"trade_date": "01/06/2026", "fees": "0"}
    sell(session, lot_id, {**day, "quantity": quantity, "unit_price": price})


def receive(
    session: Session, envelope: Envelope, net: float, kind: str, lot_id: int | None = None
) -> None:
    lot = session.get(Transaction, lot_id) if lot_id else None
    session.add(
        Income(
            envelope_id=envelope.id,
            asset_id=lot.asset_id if lot else None,
            lot_id=lot_id if kind == "dividende_reinvesti" else None,
            type=kind,
            title="Revenu fictif",
            pay_date=date(2026, 6, 1),
            gross=net,
            withholding=0,
            net=net,
            currency="EUR",
            source="test",
        )
    )
    session.commit()


def exchange(session: Session, buy, envelope: Envelope) -> None:
    """1 000 € paid in, all moved to another fund once worth 1 200 €."""
    sell_at(session, buy(envelope, "100", "10"), "100", "12")
    buy(envelope, "60", "20", **OTHER_FUND, trade_date="01/06/2026")


@pytest.mark.parametrize("envelope_type", ["pea", "pea_pme", "assurance_vie"])
def test_an_exchange_leaves_the_gain_to_tax(
    session: Session, buy, portfolio, envelope_type: str
) -> None:
    exchange(session, buy, new_envelope(session, envelope_type))
    assert portfolio().costs.exit_tax_eur == pytest.approx(60)  # 30 % of 200


@pytest.mark.parametrize("envelope_type", ["cto", "per"])
def test_a_cto_and_a_per_are_taxed_on_their_open_positions_only(
    session: Session, buy, reprice, portfolio, envelope_type: str
) -> None:
    envelope = new_envelope(session, envelope_type)
    exchange(session, buy, envelope)
    receive(session, envelope, 40, "interet")
    assert portfolio().costs.exit_tax_eur == 0
    lot = buy(envelope, "10", "10", trade_date="01/07/2026")
    reprice(lot, 15)
    winner, loser = sorted(portfolio().envelope_groups[0].positions, key=lambda p: -p.result.pl_eur)
    assert winner.costs.exit_tax_eur == pytest.approx(15)  # all of 30 % of 50
    assert loser.costs.exit_tax_eur == 0


@pytest.mark.parametrize(("sold_at", "tax"), [("13", 105), ("8", 80), ("1", 45)])
def test_the_realized_pl_of_a_pea_is_taxed_a_loss_included(
    session: Session, buy, reprice, portfolio, sold_at: str, tax: float
) -> None:
    lot = buy(new_envelope(session, "pea", "50"), "100", "10")
    sell_at(session, lot, "10", sold_at)
    reprice(lot, 12)
    # 90 shares left gained 180 €; the 10 sold realized +30, -20 or -90 €.
    assert portfolio().costs.exit_tax_eur == pytest.approx(tax)


def test_income_is_taxed_even_without_an_asset(session: Session, buy, portfolio) -> None:
    pea = new_envelope(session, "pea")
    lot = buy(pea, "100", "10")
    receive(session, pea, 50, "dividende", lot)
    receive(session, pea, 20, "interet")
    receive(session, new_envelope(session, "cto"), 500, "interet")  # another Envelope
    assert portfolio().costs.exit_tax_eur == pytest.approx(21)  # 30 % of 70


def test_a_reinvested_dividend_is_taxed_once(session: Session, buy, portfolio) -> None:
    pea = new_envelope(session, "pea")
    buy(pea, "100", "10")
    paid_for = buy(pea, "5", "10", trade_date="01/06/2026", origin="drip")
    receive(session, pea, 50, "dividende_reinvesti", paid_for)
    assert portfolio().costs.exit_tax_eur == pytest.approx(15)  # 30 % of 50


def test_the_shares_follow_the_values_whatever_the_selection(
    session: Session, buy, reprice, portfolio
) -> None:
    pea = new_envelope(session, "pea")
    first = buy(pea, "100", "10")
    second = buy(pea, "50", "10", **OTHER_FUND)
    reprice(first, 15)  # +500
    reprice(second, 6)  # -200
    receive(session, pea, 60, "interet")

    # 30 % of 500 - 200 + 60 = 108, for 1 500 € and 300 €.
    view = portfolio(envelope_id=pea.id)
    assert [p.costs.exit_tax_eur for p in view.positions] == pytest.approx([90, 18])
    assert view.costs.exit_tax_eur == pytest.approx(108)
    loser = session.get(Transaction, second).asset_id
    for selection in ({}, {"envelope_id": pea.id}):
        assert portfolio(**selection, asset_id=loser).costs.exit_tax_eur == pytest.approx(18)
    assert portfolio(envelope_id=pea.id, origin="espp").costs == view.costs


def test_a_missing_rate_leaves_the_tax_unknown(session: Session, buy, portfolio) -> None:
    exchange(session, buy, new_envelope(session, "assurance_vie", ""))
    assert portfolio().costs.exit_tax_eur is None


def test_without_an_open_position_there_is_no_tax_to_show(session: Session, buy, portfolio) -> None:
    pea = new_envelope(session, "pea")
    sell_at(session, buy(pea, "100", "10"), "100", "12")
    view = portfolio(envelope_id=pea.id)
    assert (view.envelope_groups, view.positions, view.costs.exit_tax_eur) == ([], [], 0)


# ---- the discount of an ESPP, taxed as income when the shares are acquired ------------------


def buy_espp(buy, reprice, envelope: Envelope) -> int:
    """100 shares at 8, worth 10 on that day and today: the gain of 200 is all discount."""
    lot = buy(envelope, "100", "8", origin="espp", market_price="10")
    reprice(lot, 10)
    return lot


def test_the_discount_of_the_shares_sold_is_not_taxed_again(
    session: Session, buy, reprice, portfolio
) -> None:
    lot = buy_espp(buy, reprice, new_envelope(session, "pea"))
    assert portfolio().costs.exit_tax_eur == 0
    sell_at(session, lot, "50", "10")
    assert portfolio().costs.exit_tax_eur == pytest.approx(0)
    sell_at(session, lot, "20", "15")
    assert portfolio().costs.exit_tax_eur == pytest.approx(30)  # 30 % of 20 x 5


def test_the_discount_of_a_closed_position_is_not_taxed_again(
    session: Session, buy, reprice, portfolio
) -> None:
    pea = new_envelope(session, "pea")
    sell_at(session, buy_espp(buy, reprice, pea), "100", "10")
    buy(pea, "10", "20", **OTHER_FUND)
    assert portfolio().costs.exit_tax_eur == pytest.approx(0)


@pytest.mark.parametrize("split_day", [date(2026, 5, 4), date(2026, 6, 15)])
def test_the_discount_sold_stays_the_same_around_a_split(
    session: Session, buy, reprice, portfolio, split_day: date
) -> None:
    lot = buy_espp(buy, reprice, new_envelope(session, "pea"))
    asset = session.get(Transaction, lot).asset
    session.add(RecordedSplit(asset=asset, split_date=split_day, ratio=2))
    session.commit()
    quantity, price = ("100", "5") if split_day < date(2026, 6, 1) else ("50", "10")
    sell_at(session, lot, quantity, price)
    reprice(lot, 5)
    view = portfolio()
    assert view.totals.value_eur == pytest.approx(500)
    assert view.costs.exit_tax_eur == pytest.approx(0)


def test_only_the_espp_part_of_a_sale_has_a_discount_already_taxed(
    session: Session, buy, reprice, portfolio
) -> None:
    """One Sale takes ordinary shares bought under the market, then ESPP ones; and an ESPP Lot
    bought above the market takes nothing from the discount of another one."""
    pea = new_envelope(session, "pea")
    buy(pea, "50", "8", market_price="10")
    espp = {"origin": "espp", "market_price": "10"}
    buy(pea, "10", "12", trade_date="03/01/2026", **espp)
    lot = buy(pea, "100", "8", trade_date="04/01/2026", **espp)
    reprice(lot, 10)
    # Gain: 100 on the ordinary shares, -20 on the dearer ones, and 200 that is all discount.
    assert portfolio().costs.exit_tax_eur == pytest.approx(24)
    sell_at(session, lot, "110", "10")
    assert portfolio().costs.exit_tax_eur == pytest.approx(24)


# ---- what the pages say --------------------------------------------------------------------


def exit_tips(client: TestClient, url: str = "/") -> list[str]:
    """The key figure first, then the Positions."""
    tips = re.findall(r'data-tip="([^"]*)"', unescape(client.get(url).text))
    return [tip for tip in tips if "Courtage à la vente" in tip or "Order fee" in tip]


def test_the_tooltip_of_an_exit_taxed_envelope_names_its_total_gain(
    session: Session, buy, client: TestClient
) -> None:
    pea = new_envelope(session, "pea")
    exchange(session, buy, pea)
    asset_id = session.query(Transaction).order_by(Transaction.id.desc()).first().asset_id
    for url in ("/", f"/?envelope={pea.id}", f"/assets/{asset_id}"):
        tips = exit_tips(client, url)
        assert tips, url
        for tip in tips:
            assert TOTAL_GAIN in tip and "retraits déjà effectués ignorés" in tip
            assert "c'est un majorant" in tip
            assert OPEN_ONLY not in tip and "plus-values déjà réalisées" not in tip


def test_the_tooltip_tells_the_two_rules_apart_when_both_apply(
    session: Session, buy, client: TestClient
) -> None:
    exchange(session, buy, new_envelope(session, "pea"))
    cto = new_envelope(session, "cto")
    lot = buy(cto, "10", "20", **OTHER_FUND)
    key_figure = exit_tips(client)[0]
    assert "en PEA, PEA-PME et assurance-vie, " + TOTAL_GAIN in key_figure
    assert "c'est un majorant" in key_figure  # nothing was sold outside the PEA
    assert OPEN_ONLY in exit_tips(client, f"/?envelope={cto.id}")[0]

    sell_at(session, lot, "5", "25")
    key_figure = exit_tips(client)[0]
    assert "plus-values déjà réalisées hors PEA, PEA-PME et assurance-vie" in key_figure
    assert "majorant" not in key_figure


def test_a_lower_bound_still_says_what_the_known_tax_ignores(
    session: Session, buy, client: TestClient
) -> None:
    exchange(session, buy, new_envelope(session, "pea"))
    buy(new_envelope(session, "cto", ""), "10", "20", **OTHER_FUND)
    key_figure = exit_tips(client)[0]
    assert "Impôt latent connu" in key_figure and TOTAL_GAIN in key_figure
    assert "hors fiscalité de : Compte cto" in key_figure
    assert "retraits déjà effectués ignorés" in key_figure and "majorant" not in key_figure
    assert "positions ouvertes" not in key_figure  # the known part is the one of the PEA


def test_the_texts_exist_in_english(session: Session, buy, client: TestClient) -> None:
    exchange(session, buy, new_envelope(session, "pea"))
    client.post("/settings/language", data={"language": "en"})
    tip = exit_tips(client)[0]
    assert "Latent exit tax: €60.00, on the total gain of the account (unreal" in tip
    assert "withdrawals" in tip
    form = unescape(client.get("/settings/envelopes/new").text)
    assert "on the total gain of a PEA" in form
