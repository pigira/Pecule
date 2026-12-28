"""Fees in units: what the replay of a history makes of them, and the weighted average price of the
French Tax report. Pure functions; test_unit_fees_app.py is about the pages and the files."""

from datetime import date, timedelta

import pytest

from app import taxation
from app.calc import Movement as Move
from app.calc import Split, UnitFee, allocate, open_quantities
from app.gains import Holdings, PositionHistory
from tests.test_recorded_splits import BOUGHT, KnownValues, bought, sold

FEE_DAY = date(2026, 6, 30)


def fee(quantity: float, day: date = FEE_DAY, key: str = "fee") -> Move:
    return Move(key, day, UnitFee(quantity))


def test_a_fee_lowers_the_shares_at_an_unchanged_cost() -> None:
    history = [bought(10, 100), fee(0.1)]
    allocation = allocate(history)
    lot = allocation.open_lots["lot"]
    assert (lot.quantity, lot.cost_eur) == pytest.approx((9.9, 1000))
    assert lot.cost_eur / lot.quantity == pytest.approx(101.0101, abs=1e-4)
    assert (allocation.realized, allocation.oversold) == ({}, [])
    assert allocation.fee_quantities == {"fee": pytest.approx((10, 9.9))}
    assert open_quantities(history) == [(BOUGHT, 10), (FEE_DAY, 9.9)]


def test_every_open_lot_loses_the_same_proportion() -> None:
    """20 are left once the Sale has emptied the first Lot and half of the second."""
    history = [
        bought(10, 100, key="first"),
        bought(20, 50, key="second", fees=8),
        bought(10, 80, key="third", market_price=90),
        sold(20, 60, FEE_DAY - timedelta(days=1)),
        fee(2),
    ]
    lots = allocate(history).open_lots
    assert {key: lot.quantity for key, lot in lots.items()} == pytest.approx(
        {"second": 9, "third": 9}
    )
    assert {key: lot.cost_eur for key, lot in lots.items()} == pytest.approx(
        {"second": 504, "third": 800}
    )
    third = lots["third"]
    assert (third.market_price - third.unit_price) * third.quantity == pytest.approx(100)


def test_the_order_of_a_day() -> None:
    """Split, purchase, fee, Sale, whatever the order of entry: 10 become 20, and 10 are bought."""
    history = [
        sold(29.7, 6, FEE_DAY),
        fee(0.3),
        bought(10, 5, FEE_DAY, "same day"),
        Move("split", FEE_DAY, Split(2)),
        bought(10, 10),
    ]
    allocation = allocate(history)
    assert allocation.fee_quantities["fee"] == pytest.approx((30, 29.7))
    assert (allocation.open_lots, allocation.oversold) == ({}, [])
    assert allocation.realized["sale"].pl_eur == pytest.approx(29.7 * 6 - 150)
    assert open_quantities(history)[-1] == (FEE_DAY, 0)


@pytest.mark.parametrize("quantity", [10, 10.5, 10 - 1e-9])
def test_a_fee_not_below_the_open_quantity_is_not_taken(quantity: float) -> None:
    too_much = fee(quantity)
    allocation = allocate([bought(10, 100), too_much])
    assert allocation.oversold == [too_much]
    assert allocation.open_lots["lot"].quantity == 10
    assert open_quantities([bought(10, 100), too_much])[-1][1] == 10
    assert allocate([too_much]).oversold == [too_much]


def test_the_value_falls_on_the_day_of_the_fee_and_nothing_else_moves() -> None:
    prices = KnownValues([(BOUGHT, 100.0)])
    history = PositionHistory([bought(10, 100), fee(0.1)], prices, None)
    curve = Holdings([history], [], date(2026, 12, 1)).curve([])
    values = {point.day: point for point in curve.points}
    before, after = values[FEE_DAY - timedelta(days=1)], values[FEE_DAY]
    assert (before.value_eur, after.value_eur) == pytest.approx((1000, 990))
    assert (after.contributions_eur, after.bought_eur, after.income_eur) == (1000, 1000, 0)
    total = curve.gains["all"][-1]
    assert (total.gain_eur, total.invested_eur) == pytest.approx((-10, 1000))


def test_a_fee_raises_the_average_price_of_the_french_report() -> None:
    history = [
        taxation.PoolMovement("sale", FEE_DAY, taxation.Disposal(9.9, 1100)),
        taxation.PoolMovement("fee", FEE_DAY, UnitFee(0.1)),
        taxation.PoolMovement("lot", BOUGHT, taxation.Purchase(10, 1000)),
    ]
    sales = taxation.taxable_sales(history)
    assert sales.keys() == {"sale"}
    assert sales["sale"].gain_eur == pytest.approx(100)
    assert sales["sale"].average_eur == pytest.approx(101.0101, abs=1e-4)
    assert [(s.kind, s.quantity, s.held) for s in sales["sale"].steps] == [
        ("purchase", 10, 10),
        ("sale", 9.9, 0),
    ]
