"""Past closes around a share split or an allotment of bonus shares."""

from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import ShareSplitEvent, Transaction
from app.providers.base import PricePoint, PriceSeries, ProviderError, ShareSplit
from app.providers.mock import MockFxProvider, MockProvider
from app.services import backfill, curves, lots, pricing
from app.services.portfolio import PortfolioView, build_portfolio
from app.splits import Close, Trade, match_quantities
from tests.conftest import EUR_ETF_LOT, add_lot, lot_form

NOON = datetime(2026, 11, 16, 11, 0)
TODAY = NOON.date()
END_OF_2025 = date(2025, 12, 31)
BONUS = ShareSplit(date(2026, 6, 8), 1.1)
BOUGHT = date(2024, 3, 13)


def quoted(day: date) -> float:
    """What the mock really quoted that day."""
    return MockProvider(TODAY).get_history("IWDA.AS", day, day).points[0].close


class Prices(MockProvider):
    """The mock, whose closes before a split are divided like those of Yahoo."""

    def __init__(self, *splits: ShareSplit) -> None:
        super().__init__(TODAY)
        self.splits = list(splits)
        self.splits_asked = 0
        self.splits_are_down = False

    def get_history(self, ticker: str, start: date, end: date) -> PriceSeries:
        series = super().get_history(ticker, start, end)
        points = []
        for point in series.points:
            close = point.close
            for split in self.splits:
                close /= split.ratio if point.day < split.ex_date else 1
            points.append(PricePoint(point.day, close))
        return PriceSeries(points, series.currency, series.price_scale)

    def get_splits(self, ticker: str) -> list[ShareSplit]:
        self.splits_asked += 1
        if self.splits_are_down:
            raise ProviderError("network down")
        return self.splits


@pytest.fixture
def view(app: FastAPI, session: Session, settings: Settings):
    def build(prices: Prices, now: datetime = NOON) -> PortfolioView:
        rates = MockFxProvider(TODAY)
        pricing.refresh_all(session, prices, rates, settings, now=now)
        backfill.run(app.state.session_factory, prices, rates, settings, now)
        session.expire_all()
        return build_portfolio(session, settings, now)

    return build


def buy(session: Session, settings: Settings, quantity: float, price: float) -> int:
    typed = {"trade_date": BOUGHT.strftime("%d/%m/%Y"), "fees": "0"}
    lot = {**EUR_ETF_LOT, **typed, "quantity": str(quantity), "unit_price": f"{price:.4f}"}
    return add_lot(session, settings, lot)


def test_bonus_shares_paid_in_cash_are_no_gain(view, session: Session, settings: Settings) -> None:
    """4 shares give no whole new one: the quantity never changes."""
    buy(session, settings, 4, quoted(BOUGHT))
    result = view(Prices(BONUS))
    gain = result.progress.gains["ytd"]
    assert gain.invested_eur == pytest.approx(4 * quoted(END_OF_2025))
    assert gain.gain_eur == pytest.approx(result.totals.value_eur - 4 * quoted(END_OF_2025))


def test_purchases_corrected_after_a_split_keep_the_divided_closes(
    view, session: Session, settings: Settings
) -> None:
    buy(session, settings, 40, quoted(BOUGHT) / 4)
    gain = view(Prices(ShareSplit(BONUS.ex_date, 4.0))).progress.gains["ytd"]
    assert gain.invested_eur == pytest.approx(40 * quoted(END_OF_2025) / 4)


def test_correcting_a_purchase_is_enough(view, session: Session, settings: Settings) -> None:
    split = ShareSplit(BONUS.ex_date, 4.0)
    lot = buy(session, settings, 10, quoted(BOUGHT))
    before = view(Prices(split)).progress.gains["ytd"].invested_eur
    corrected = {"quantity": "40", "unit_price": f"{quoted(BOUGHT) / 4:.4f}", "fees": "0"}
    form = lot_form({**EUR_ETF_LOT, **corrected, "trade_date": BOUGHT.strftime("%d/%m/%Y")})
    lots.update_lot(session, session.get(Transaction, lot), form, settings)
    after = view(Prices(split)).progress.gains["ytd"].invested_eur
    assert before == pytest.approx(after) == pytest.approx(10 * quoted(END_OF_2025))


def test_each_split_is_judged_on_its_own() -> None:
    bonus, split = ShareSplit(date(2024, 6, 10), 1.1), ShareSplit(date(2026, 6, 8), 4.0)
    first, second = date(2023, 5, 2), date(2025, 5, 2)
    # Quoted 110 then 120. Corrected for the split in four, not for the bonus shares.
    closes = [Close(first, 110 / 4.4, TODAY), Close(second, 120 / 4, TODAY)]
    trades = [Trade(first, 27.6), Trade(second, 29.9)]
    assert match_quantities(closes, [bonus, split], trades) == pytest.approx([27.5, 30])


@pytest.mark.parametrize(("quantity", "price"), [(2, 300), (120, 5)], ids=["kept", "corrected"])
def test_a_split_leaves_the_past_value_unchanged(quantity: float, price: float) -> None:
    """The divided closes and the past quantities must be in the same unit: only one of the two is
    ever adjusted, whether the purchase was kept as it was or corrected."""
    split, bought = ShareSplit(BONUS.ex_date, 60.0), date(2026, 1, 5)
    # Quoted 300 then 306, and 5.1 from the split on.
    days = [bought, split.ex_date - timedelta(days=3), split.ex_date]
    closes = [Close(day, close, TODAY) for day, close in zip(days, [5, 5.1, 5.1], strict=True)]
    prices = match_quantities(closes, [split], [Trade(bought, price)])
    before = [quantity * price for price in prices[:2]]
    assert before == pytest.approx([600, 612])
    assert 120 * prices[2] == pytest.approx(612)


def test_a_close_read_before_the_split_was_not_divided() -> None:
    day = date(2026, 6, 1)
    closes = [Close(day, 110, day), Close(date(2026, 6, 2), 100, TODAY)]
    assert match_quantities(closes, [BONUS], [Trade(day, 110)]) == pytest.approx([110, 110])


def test_free_shares_say_nothing_about_the_unit() -> None:
    day = date(2026, 6, 1)
    assert match_quantities([Close(day, 100, TODAY)], [BONUS], [Trade(day, 0)]) == pytest.approx(
        [110]
    )


def test_a_purchase_on_a_day_without_a_close_still_tells() -> None:
    """Shares vested on a Sunday, corrected since: compared with the close of the Friday."""
    split = ShareSplit(BONUS.ex_date, 4.0)
    closes = [Close(date(2025, 8, 29), 25, TODAY)]
    assert match_quantities(closes, [split], [Trade(date(2025, 8, 31), 25)]) == [25]
    assert match_quantities(closes, [split], [Trade(date(2025, 8, 31), 100)]) == [100]


def test_a_close_from_before_a_split_is_compared_in_the_unit_of_the_purchase() -> None:
    split = ShareSplit(date(2026, 6, 8), 4.0)
    closes = [Close(date(2026, 6, 5), 25, TODAY)]
    # Bought on the day of the split, at the new price: nothing had to be corrected.
    assert match_quantities(closes, [split], [Trade(split.ex_date, 25)]) == [100]


def test_a_discount_is_not_taken_for_bonus_shares() -> None:
    first, drip = date(2024, 3, 13), date(2025, 3, 13)
    closes = [Close(first, 100 / 1.1, TODAY), Close(drip, 100 / 1.1, TODAY)]
    trades = [Trade(first, 100), Trade(drip, 90, may_be_discounted=True)]
    assert match_quantities(closes, [BONUS], trades) == pytest.approx([100, 100])


def test_a_discounted_purchase_tells_a_large_split() -> None:
    day, split = date(2024, 3, 13), ShareSplit(BONUS.ex_date, 4.0)
    for typed, quoted_then in ((85, 100), (21.25, 25)):
        trades = [Trade(day, typed, may_be_discounted=True)]
        assert match_quantities([Close(day, 25, TODAY)], [split], trades) == [quoted_then]


def test_the_price_moves_of_a_day_are_not_a_correction() -> None:
    day, small = date(2024, 3, 13), ShareSplit(BONUS.ex_date, 1.05)
    closes = [Close(day, 100 / 1.05, TODAY)]
    assert match_quantities(closes, [small], [Trade(day, 97)]) == pytest.approx([100])


@pytest.mark.parametrize("origin", ["espp", "drip"])
def test_only_a_price_without_its_market_price_may_be_discounted(
    session: Session, settings: Settings, origin: str
) -> None:
    lot = add_lot(session, settings, {**EUR_ETF_LOT, "origin": origin, "market_price": "90"})
    row = session.get(Transaction, lot)
    assert curves.market_prices(row.asset) == [Trade(row.trade_date, 90)]
    row.market_price = None  # as entered before the field existed
    assert curves.market_prices(row.asset) == [Trade(row.trade_date, 80, may_be_discounted=True)]


def test_the_splits_are_read_once_a_day_and_replaced(
    view, session: Session, settings: Settings, etf_lot: int
) -> None:
    prices = Prices(BONUS)
    view(prices)
    view(prices)
    assert prices.splits_asked == 1
    prices.splits = []  # published by mistake
    view(prices, NOON + timedelta(days=1))
    assert prices.splits_asked == 2
    assert session.scalars(select(ShareSplitEvent)).all() == []


def test_a_failure_keeps_the_known_splits_and_is_said_once(
    view, session: Session, settings: Settings, etf_lot: int
) -> None:
    prices = Prices(BONUS)
    view(prices)
    prices.splits_are_down = True
    result = view(prices, NOON + timedelta(days=1))
    assert len(result.curve.failed) == 1
    (stored,) = session.scalars(select(ShareSplitEvent))
    assert (stored.ex_date, stored.ratio) == (BONUS.ex_date, 1.1)


# ---- closes that the provider did not divide -----------------------------------------------

# Dated a week after the closes changed unit.
LATE = ShareSplit(date(2026, 10, 19), 60)
CHANGED_ON = date(2026, 10, 12)
READ = date(2026, 11, 10)
UNDIVIDED = [
    Close(date(2026, 3, 2), 240.0, READ),
    Close(date(2026, 10, 9), 288.0, READ),
    Close(CHANGED_ON, 4.8, READ),
    Close(date(2026, 10, 16), 4.7, READ),
    Close(date(2026, 10, 19), 4.9, READ),
]
IN_NEW_UNIT = [4, 4.8, 4.8, 4.7, 4.9]


def test_undivided_closes_are_divided_for_corrected_purchases() -> None:
    trades = [Trade(date(2026, 3, 2), 4.0), Trade(date(2026, 10, 14), 4.75)]
    assert match_quantities(UNDIVIDED, [LATE], trades) == pytest.approx(IN_NEW_UNIT)


def test_undivided_closes_stay_for_purchases_kept_as_they_were() -> None:
    trades = [Trade(date(2026, 3, 2), 240.0)]
    assert match_quantities(UNDIVIDED, [LATE], trades) == pytest.approx([240, 288, 4.8, 4.7, 4.9])


@pytest.mark.parametrize("recorded_on", [CHANGED_ON, LATE.ex_date])
def test_undivided_closes_follow_a_recorded_split(recorded_on: date) -> None:
    """In the unit of the quantities of each day: the old one until the day recorded."""
    trades = [Trade(date(2026, 3, 2), 240.0)]
    prices = match_quantities(UNDIVIDED, [LATE], trades, [ShareSplit(recorded_on, 60)])
    assert prices == pytest.approx(
        [
            price * (60 if close.day < recorded_on else 1)
            for close, price in zip(UNDIVIDED, IN_NEW_UNIT, strict=True)
        ]
    )


def test_undivided_closes_read_before_and_after_the_split() -> None:
    """Read day by day by the refresh, or all at once by the backfill."""
    closes = [
        replace(close, read_on=close.day) if index in (1, 3) else close
        for index, close in enumerate(UNDIVIDED)
    ]
    trades = [Trade(date(2026, 3, 2), 4.0)]
    assert match_quantities(closes, [LATE], trades) == pytest.approx(IN_NEW_UNIT)


def test_a_group_of_shares_with_undivided_closes() -> None:
    split = ShareSplit(LATE.ex_date, 0.1)
    closes = [Close(date(2026, 10, 9), 3.0, READ), Close(CHANGED_ON, 31.0, READ)]
    trades = [Trade(date(2026, 10, 9), 30.0)]
    assert match_quantities(closes, [split], trades) == pytest.approx([30, 31])


def test_a_fall_far_from_the_split_is_no_change_of_unit() -> None:
    split = ShareSplit(LATE.ex_date, 2)
    closes = [
        Close(date(2026, 3, 2), 100.0, READ),
        Close(date(2026, 3, 9), 50.0, READ),
        Close(date(2026, 10, 9), 51.0, READ),
        Close(date(2026, 10, 19), 52.0, READ),
    ]
    trades = [Trade(date(2026, 3, 2), 100.0)]
    assert match_quantities(closes, [split], trades) == pytest.approx([100, 50, 51, 52])


def test_the_curve_has_no_loss_when_the_closes_were_not_divided(
    view, session: Session, settings: Settings
) -> None:
    class Undivided(Prices):
        def get_history(self, ticker: str, start: date, end: date) -> PriceSeries:
            series = MockProvider(TODAY).get_history(ticker, start, end)
            points = [
                PricePoint(p.day, p.close / (60 if p.day >= CHANGED_ON else 1))
                for p in series.points
            ]
            return PriceSeries(points, series.currency, series.price_scale)

        def get_quote(self, ticker: str):
            quote = super().get_quote(ticker)
            return replace(quote, price=quote.price / 60)

    buy(session, settings, 600, quoted(BOUGHT) / 60)
    prices = Undivided(LATE)
    points = {point.day: point.value_eur for point in view(prices).curve.points}
    assert min(points) < CHANGED_ON < max(points)
    # The close of a Friday stands for the weekend.
    weekdays = {day: value for day, value in points.items() if day.weekday() < 5}
    assert len(weekdays) > 15
    for day, value in weekdays.items():
        assert value == pytest.approx(10 * quoted(day), rel=1e-3) or day == TODAY, day
