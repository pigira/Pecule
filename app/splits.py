"""Share splits and past closes: pure functions, no I/O, no database.

A provider divides every close before a split by its ratio, bonus shares included (one new
share for ten: 1.1). The quantities are used as typed, so a past value is only right with closes
in the same unit as them:

* quantities left as they were on the day (new shares are entered on their own, or were paid in
  cash): the close really quoted that day;
* purchases corrected after the split, as the README asks for: the divided close.

The prices typed with the purchases and Sales tell which: one of the two is close to them. When
they do not tell clearly, the quantities are taken as left as they were.

A split that was recorded (docs/adr/0005) is certain, and needs no such comparison: the quantities
are in the old unit before its date and in the new one from it on. The provider may date the same
split a few days earlier or later: the date recorded wins, and the closes between the two are
converted. A recorded split that the provider does not know leaves the closes as received.

Yahoo sometimes publishes a split without dividing the closes before it, and dates it a few days
after its closes changed unit. The closes themselves tell: read after the split, they should not
move by its ratio around its date. When they do, they are divided here, and the split counts from
the day they changed.
"""

import math
from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from itertools import combinations, pairwise

from app.providers.base import ShareSplit

# A smaller split cannot be told from the price moves of a day, or from a discount.
SMALLEST_RATIO_TOLD = 1.05  # not told itself
SMALLEST_RATIO_TOLD_DESPITE_A_DISCOUNT = 2.0  # told
# How far a typed price must be from the quote, towards the divided one, to be a corrected one:
# 1 is all the way. Half would be the nearest of the two.
CLEARLY_CORRECTED = 0.75
# The close of a Friday stands for the weekend, and for the holidays around it.
OLDEST_CLOSE = timedelta(days=7)
# A recorded split and a published one are the same: dates this close, and the same ratio but for
# its rounding (1.33 for four shares for three).
SAME_SPLIT_WITHIN = timedelta(days=30)
SAME_RATIO = 0.005
# Closes that should be divided and are not: near the date of the split, one is this far of the way
# from the one before it to that one divided. A smaller split looks like the moves of a price.
SMALLEST_RATIO_SEEN_IN_CLOSES = 2.0
CLEARLY_NOT_DIVIDED = 0.75


@dataclass(frozen=True)
class Close:
    day: date
    price: float
    read_on: date  # it is divided by the splits known by then, not by the later ones
    is_typed: bool = False  # by the owner: in the unit of the quantities of its day


@dataclass(frozen=True)
class Trade:
    """What a purchase or a Sale says of the market price of its day, per share."""

    day: date
    price: float
    may_be_discounted: bool = False  # a price paid below the market, by an unknown amount

    def tells(self, split: ShareSplit) -> bool:
        """Whether its price shows if it was corrected after `split`."""
        if self.day >= split.ex_date:
            return False
        ratio = max(split.ratio, 1 / split.ratio)
        if self.may_be_discounted:
            return ratio >= SMALLEST_RATIO_TOLD_DESPITE_A_DISCOUNT
        return ratio > SMALLEST_RATIO_TOLD


def match_quantities(
    closes: Sequence[Close],
    published: Iterable[ShareSplit],
    trades: Iterable[Trade],
    recorded: Iterable[ShareSplit] = (),
) -> list[float]:
    """The price of each of `closes` (oldest first), in the unit of the quantities of its day.
    `published`: the splits the provider knows; `recorded`: those the quantities follow."""
    closes, published = _divided(closes, published)
    recorded = list(recorded)
    same = _same_splits(published, recorded)
    unrecorded = [split for split in published if split not in same]
    days = [close.day for close in closes]
    quoted = [_as_recorded(close, published, same) for close in closes]

    def quoted_for(trade: Trade) -> float | None:
        """The last close by the day of `trade`, in the unit of that day."""
        last = bisect_right(days, trade.day) - 1
        if last < 0 or trade.day - days[last] > OLDEST_CLOSE:
            return None
        since = (s for s in [*unrecorded, *recorded] if days[last] < s.ex_date <= trade.day)
        return quoted[last] / _ratio(since)

    known = [(t, quote) for t in trades if t.price > 0 and (quote := quoted_for(t))]
    corrected = _corrected(unrecorded, known)
    return [
        price / _ratio(split for split in corrected if day < split.ex_date)
        for day, price in zip(days, quoted, strict=True)
    ]


def _divided(
    closes: Sequence[Close], published: Iterable[ShareSplit]
) -> tuple[Sequence[Close], list[ShareSplit]]:
    """The same, as if the provider had divided every close before each split. A split whose closes
    were not is dated on the day they changed unit."""
    splits = []
    for split in published:
        changed_on = _undivided_until(closes, split)
        if changed_on is not None:
            split = replace(split, ex_date=changed_on)
            closes = [
                replace(close, price=close.price / split.ratio)
                if not close.is_typed and close.day < changed_on <= close.read_on
                else close
                for close in closes
            ]
        splits.append(split)
    return closes, splits


def _undivided_until(closes: Sequence[Close], split: ShareSplit) -> date | None:
    """The first day in the new unit, when the closes before it were left in the old one. None when
    they were divided, or when nothing tells."""
    if max(split.ratio, 1 / split.ratio) < SMALLEST_RATIO_SEEN_IN_CLOSES:
        return None
    # Those read before the split are in the old unit anyway.
    read_after = [c for c in closes if not c.is_typed and c.read_on >= split.ex_date]
    moves = [
        (math.log(before.price / after.price) / math.log(split.ratio), after.day)
        for before, after in pairwise(read_after)
        if before.day <= split.ex_date + SAME_SPLIT_WITHIN
        and after.day >= split.ex_date - SAME_SPLIT_WITHIN
    ]
    move, day = min(moves, key=lambda found: abs(found[0] - 1), default=(0.0, None))
    return day if abs(move - 1) <= 1 - CLEARLY_NOT_DIVIDED else None


def price_today(
    close: Close, published: Iterable[ShareSplit], recorded: Iterable[ShareSplit]
) -> float:
    """The last known price, `close`, in the unit of today's quantities."""
    published, recorded = list(published), list(recorded)
    price = _as_recorded(close, published, _same_splits(published, recorded))
    return price / _ratio(split for split in recorded if close.day < split.ex_date)


def _as_recorded(
    close: Close, published: Sequence[ShareSplit], same: Mapping[ShareSplit, ShareSplit]
) -> float:
    """What was really quoted on its day, but for the splits of `same`, which count from the day
    they were recorded on."""
    if close.is_typed:
        return close.price
    price = close.price * _ratio(s for s in published if close.day < s.ex_date <= close.read_on)
    for split, own in same.items():
        if own.ex_date <= close.day < split.ex_date:
            price /= split.ratio
        elif split.ex_date <= close.day < own.ex_date:
            price *= split.ratio
    return price


def _same_splits(
    published: Sequence[ShareSplit], recorded: Sequence[ShareSplit]
) -> dict[ShareSplit, ShareSplit]:
    """The recorded split that each published one is, for those that were recorded. The closest
    dates go together first."""
    pairs = sorted(
        (
            (abs(split.ex_date - own.ex_date), split, own)
            for split in published
            for own in recorded
            if abs(split.ex_date - own.ex_date) <= SAME_SPLIT_WITHIN
            and math.isclose(split.ratio, own.ratio, rel_tol=SAME_RATIO)
        ),
        key=lambda pair: (pair[0], pair[1].ex_date, pair[2].ex_date),
    )
    same: dict[ShareSplit, ShareSplit] = {}
    for _, split, own in pairs:
        if split not in same and own not in same.values():
            same[split] = own
    return same


def _corrected(
    splits: Sequence[ShareSplit], trades: Sequence[tuple[Trade, float]]
) -> tuple[ShareSplit, ...]:
    """The splits for which the trades before them were corrected: those that bring the quotes
    clearly closer to the typed prices. `trades`: each with the price quoted for its day."""
    told = [split for split in splits if any(trade.tells(split) for trade, _ in trades)]
    # What a split must bring them closer by, to count as corrected.
    margin = {
        split: (2 * CLEARLY_CORRECTED - 1)
        * abs(math.log(split.ratio))
        * sum(trade.tells(split) for trade, _ in trades)
        for split in told
    }

    def distance(chosen: tuple[ShareSplit, ...]) -> float:
        return sum(margin[split] for split in chosen) + sum(
            abs(math.log(trade.price * _ratio(s for s in chosen if trade.tells(s)) / quote))
            for trade, quote in trades
        )

    choices = (chosen for size in range(len(told) + 1) for chosen in combinations(told, size))
    return min(choices, key=distance)  # the first, hence the fewest, when equal


def _ratio(splits: Iterable[ShareSplit]) -> float:
    return math.prod(split.ratio for split in splits)
