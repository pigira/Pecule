"""Share splits recorded as dated events: what the replay of a history makes of them, and the past
prices around them. Pure functions; test_recorded_splits_app.py is about the pages and the files."""

from datetime import date, timedelta

import pytest

from app.calc import (
    KnownValues,
    Lot,
    Market,
    Movement,
    Sale,
    Split,
    allocate,
    compute_lot,
    in_last_unit,
    open_quantities,
)
from app.providers.base import ShareSplit
from app.splits import Close, Trade, match_quantities, price_today

BOUGHT, SPLIT_DAY = date(2026, 1, 5), date(2026, 6, 8)
BY_60 = Movement("split", SPLIT_DAY, Split(60.0))


def bought(
    quantity: float, price: float, day: date = BOUGHT, key: str = "lot", **other
) -> Movement:
    return Movement(key, day, Lot(quantity, price, other.pop("fees", 0.0), 1.0, **other))


def sold(
    quantity: float, price: float, day: date, key: str = "sale", fees: float = 0.0
) -> Movement:
    return Movement(key, day, Sale(quantity, price, fees, 1.0))


# ---- the replay --------------------------------------------------------------------


def test_a_split_multiplies_the_shares_at_an_unchanged_cost() -> None:
    allocation = allocate([bought(2, 300, fees=6), BY_60])
    lot = allocation.open_lots["lot"]
    assert (lot.quantity, lot.unit_price, lot.fees) == (120, 5, 6)
    assert lot.cost_eur == 606
    assert allocation.realized == {}
    assert open_quantities([bought(2, 300), BY_60]) == [(BOUGHT, 2), (SPLIT_DAY, 120)]


def test_a_sale_before_and_a_sale_after() -> None:
    """Bought 4 at 300; sold 1 at 330, then 60 of the new shares (1 old one) at 6."""
    history = [
        bought(4, 300),
        sold(1, 330, SPLIT_DAY - timedelta(days=1), "before"),
        sold(60, 6, SPLIT_DAY + timedelta(days=1), "after"),
        BY_60,
    ]
    allocation = allocate(history)
    assert allocation.oversold == []
    assert allocation.realized["before"].pl_eur == pytest.approx(30)
    assert allocation.realized["after"].pl_eur == pytest.approx(60)
    assert allocation.open_lots["lot"].quantity == pytest.approx(120)


def test_the_rows_of_the_day_are_in_the_new_unit() -> None:
    history = [
        bought(2, 300),
        bought(10, 5, SPLIT_DAY, "same day"),
        sold(130, 5, SPLIT_DAY),
        BY_60,  # entered last, it still comes first
    ]
    allocation = allocate(history)
    assert allocation.oversold == [] and allocation.open_lots == {}
    assert allocation.realized["sale"].pl_eur == pytest.approx(0)


def test_fewer_shares_and_the_discount_of_a_lot() -> None:
    grouped = [bought(100, 9, market_price=10), Movement("split", SPLIT_DAY, Split(0.1))]
    lot = allocate(grouped).open_lots["lot"]
    assert (lot.quantity, lot.unit_price, lot.market_price) == pytest.approx((10, 90, 100))
    assert compute_lot(lot, Market(110, 1.0, 1.0)).discount_gain_eur == pytest.approx(100)


def test_a_split_changes_nothing_while_nothing_is_held() -> None:
    late = bought(2, 5, SPLIT_DAY + timedelta(days=1))
    assert open_quantities([BY_60, late]) == [(late.trade_date, 2)]
    assert allocate([BY_60, late]).open_lots["lot"].quantity == 2


def test_quantities_in_the_unit_of_today() -> None:
    quantities = [(BOUGHT, 2.0), (SPLIT_DAY, 120.0)]
    assert in_last_unit(quantities, [(SPLIT_DAY, 60.0)]) == [(BOUGHT, 120), (SPLIT_DAY, 120)]


# ---- prices of their day -------------------------------------------------------------


@pytest.mark.parametrize("is_quoted", [False, True])
def test_the_line_between_two_typed_prices_does_not_cross_a_split(is_quoted: bool) -> None:
    typed = [(BOUGHT, 300.0), (SPLIT_DAY, 5.10)]
    recorded = KnownValues([], typed, is_quoted, splits=[(SPLIT_DAY, 60.0)])
    corrected = KnownValues([], [(BOUGHT, 5.0), (SPLIT_DAY, 5.10)], is_quoted)
    day = BOUGHT - timedelta(days=2)
    while day < SPLIT_DAY:
        assert 2 * recorded.on(day) == pytest.approx(120 * corrected.on(day)), day
        day += timedelta(days=1)
    assert recorded.on(SPLIT_DAY - timedelta(days=1)) == pytest.approx(305.96, abs=0.01)
    assert recorded.on(SPLIT_DAY) == 5.10
    assert recorded.on(SPLIT_DAY + timedelta(days=9)) == 5.10


def test_a_price_holds_across_a_split_in_the_new_unit() -> None:
    """The close of the Friday, when nothing is quoted on the day of the split."""
    friday = SPLIT_DAY - timedelta(days=3)
    prices = KnownValues([(friday, 306.0)], splits=[(SPLIT_DAY, 60.0)])
    assert prices.on(SPLIT_DAY - timedelta(days=1)) == pytest.approx(306)
    assert prices.on(SPLIT_DAY) == pytest.approx(5.1)


# ---- the closes of the provider ------------------------------------------------------

TODAY = date(2026, 11, 16)
START, END = date(2026, 5, 25), date(2026, 6, 26)
DAYS = [START + timedelta(days=n) for n in range((END - START).days + 1)]


def market_value(day: date) -> float:
    """What the 2 shares of before the split are worth, whatever the unit: 600, then +1 a day."""
    return 600.0 + (day - START).days


def divided_closes() -> list[Close]:
    """As the provider gives them once it knows the split: all in the new unit."""
    return [Close(day, market_value(day) / 120, TODAY) for day in DAYS]


def values(closes: list[Close], published: list[ShareSplit], recorded: list[ShareSplit]) -> list:
    """What the shares held are worth each day, 2 before the recorded split and 120 from it on."""
    prices = match_quantities(closes, published, [Trade(START, 300.0)], recorded)
    return [
        price * (2 if day < recorded[0].ex_date else 120)
        for day, price in zip(DAYS, prices, strict=True)
    ]


@pytest.mark.parametrize("days_apart", [-30, -3, 0, 3, 30])
def test_a_split_published_on_another_day_is_counted_once(days_apart: int) -> None:
    recorded = ShareSplit(SPLIT_DAY, 60.0)
    published = ShareSplit(SPLIT_DAY + timedelta(days=days_apart), 60.0)
    expected = [market_value(day) for day in DAYS]
    assert values(divided_closes(), [published], [recorded]) == pytest.approx(expected)


@pytest.mark.parametrize("days_apart", [-3, 3])
def test_closes_read_day_by_day_around_the_split(days_apart: int) -> None:
    """Each close was read on its own day: those before the published split were not divided."""
    recorded = ShareSplit(SPLIT_DAY, 60.0)
    published = ShareSplit(SPLIT_DAY + timedelta(days=days_apart), 60.0)
    closes = [
        Close(day, market_value(day) / (120 if day >= published.ex_date else 2), day)
        for day in DAYS
    ]
    expected = [market_value(day) for day in DAYS]
    assert values(closes, [published], [recorded]) == pytest.approx(expected)


def test_a_recorded_split_unknown_to_the_provider_leaves_its_closes() -> None:
    closes = [
        Close(day, market_value(day) / (120 if day >= SPLIT_DAY else 2), TODAY) for day in DAYS
    ]
    recorded = [ShareSplit(SPLIT_DAY, 60.0)]
    assert values(closes, [], recorded) == pytest.approx([market_value(day) for day in DAYS])
    prices = match_quantities(closes, [], [], recorded)
    assert prices == [close.price for close in closes]


def test_typed_prices_are_those_of_their_day() -> None:
    published = [ShareSplit(SPLIT_DAY - timedelta(days=3), 60.0)]
    recorded = [ShareSplit(SPLIT_DAY, 60.0)]
    between = SPLIT_DAY - timedelta(days=1)
    closes = [Close(between, 306.0, between, is_typed=True)]
    assert match_quantities(closes, published, [], recorded) == [306]


def test_a_recorded_split_is_not_compared_with_the_typed_prices() -> None:
    """A purchase paid close to the divided price does not undo what was recorded."""
    split = ShareSplit(SPLIT_DAY, 2.0)
    closes = [Close(BOUGHT, 50.0, TODAY)]
    assert match_quantities(closes, [split], [Trade(BOUGHT, 52.0)]) == [50]
    assert match_quantities(closes, [split], [Trade(BOUGHT, 52.0)], [split]) == [100]


@pytest.mark.parametrize(("ratio", "days_apart"), [(4.0, 0), (60.0, 31)])
def test_another_split_is_still_judged_on_its_own(ratio: float, days_apart: int) -> None:
    """Another ratio, or too far: published but not recorded, it goes on as before."""
    recorded = [ShareSplit(SPLIT_DAY, 60.0)]
    other = [ShareSplit(SPLIT_DAY + timedelta(days=days_apart), ratio)]
    closes = [Close(BOUGHT, 300 / ratio, TODAY)]
    for paid in (300, 300 / ratio):  # left as it was, then corrected
        prices = match_quantities(closes, other, [Trade(BOUGHT, paid)], recorded)
        assert prices == [pytest.approx(paid)]


def test_each_recorded_split_takes_one_published_split_the_closest() -> None:
    first, second = ShareSplit(SPLIT_DAY, 2.0), ShareSplit(SPLIT_DAY + timedelta(days=20), 2.0)
    published = [
        ShareSplit(first.ex_date + timedelta(days=2), 2.0),
        ShareSplit(second.ex_date + timedelta(days=2), 2.0),
    ]
    days = [first.ex_date - timedelta(days=1), first.ex_date, second.ex_date, TODAY]
    closes = [Close(day, 25.0, TODAY) for day in days]
    assert match_quantities(closes, published, [], [first, second]) == [100, 50, 25, 25]


# ---- the current price ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("price", "day", "is_typed", "published"),
    [
        (306.0, SPLIT_DAY - timedelta(days=1), True, None),  # typed before the split
        (306.0, SPLIT_DAY - timedelta(days=1), False, None),  # the last one that was read
        (5.1, SPLIT_DAY - timedelta(days=1), False, -3),  # already divided on the market
        (306.0, SPLIT_DAY + timedelta(days=1), False, 3),  # not yet divided there
        (306.0, SPLIT_DAY - timedelta(days=9), False, -3),
        (5.1, SPLIT_DAY, True, None),
        (5.1, SPLIT_DAY + timedelta(days=9), False, 3),
    ],
)
def test_an_old_price_is_carried_over_the_split(
    price: float, day: date, is_typed: bool, published: int | None
) -> None:
    close = Close(day, price, day, is_typed)
    known = [] if published is None else [ShareSplit(SPLIT_DAY + timedelta(published), 60.0)]
    assert price_today(close, known, [ShareSplit(SPLIT_DAY, 60.0)]) == pytest.approx(5.1)


def test_an_old_price_without_a_recorded_split_stays() -> None:
    close = Close(BOUGHT, 300.0, BOUGHT)
    assert price_today(close, [ShareSplit(SPLIT_DAY, 60.0)], []) == 300
