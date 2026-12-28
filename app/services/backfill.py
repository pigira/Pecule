"""Past prices and FX rates, fetched once and stored for the curves.

Rules
-----
* An Asset needs its closes from its first purchase to yesterday (to its last Sale once
  everything is sold), and a foreign currency its rates over the same days. What is missing
  is read from the tables: a new Asset, an earlier purchase, or days without the app.
* Not every close is stored: see `calc.days_to_keep`.
* A backfilled row never replaces an existing one, and never counts as the current price or
  rate (`is_backfilled`). Today's row is left to the refresh (pricing.py).
* One exception: the last row of a past year, when the refresh wrote it that very day, maybe
  before the close. The Dutch Tax report values the whole portfolio with it.
* The splits of each Asset are read again once a day, and after a restart: the past closes
  depend on them (app/splits.py).
* A failed request is tried a second time at once (fetching.py). A failure never raises out of
  `run`: it is recorded in `failures`, shown under the chart, and tried again later.
"""

import logging
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app import calc
from app.calc import EUR
from app.config import Settings
from app.models import BACKFILL_SUFFIX, Asset, FxRate, PriceHistory, ShareSplitEvent
from app.providers.base import (
    FxProvider,
    FxQuote,
    PriceProvider,
    PriceSeries,
    ProviderError,
    ShareSplit,
)
from app.services import history, pricing
from app.services.fetching import fetch_all
from app.services.fx import is_fresh
from app.timeutil import local_today, to_local, utc_now

logger = logging.getLogger(__name__)

# Longest time without a close (Easter: Good Friday to Easter Monday). A history that starts
# this soon after the first purchase is complete.
LONGEST_CLOSURE = timedelta(days=4)

# Without any close over more days than this, the provider has no past for the security. Over
# fewer, it may only be late: a fund bought a few days ago, around a holiday.
LONGEST_SILENCE = timedelta(days=14)

# What a history belongs to: ("price", asset id), ("fx", currency) or ("split", asset id).
Key = tuple[str, int | str]


@dataclass(frozen=True)
class Gap:
    """A history to fetch."""

    key: Key
    start: date
    end: date
    trade_days: frozenset[date]  # their closes are stored, whatever their age
    is_first: bool  # nothing was ever fetched for this history
    to_confirm: frozenset[date] = frozenset()  # their rows are replaced by the close


@dataclass
class _Need:
    """The days a history must cover."""

    start: date
    end: date
    trade_days: set[date]


@dataclass
class _Stored:
    known: set[date] = field(default_factory=set)
    backfilled: set[date] = field(default_factory=set)
    same_day: set[date] = field(default_factory=set)  # written by the refresh, on that day

    @property
    def newest_current(self) -> date | None:
        """The row of the current price or rate."""
        return max(self.known - self.backfilled, default=None)


@dataclass(frozen=True)
class _Asked:
    start: date
    end: date
    trade_days: frozenset[date]
    to_confirm: frozenset[date]


@dataclass
class BackfillReport:
    fetched: int = 0  # histories of prices or rates, not rows
    failed: int = 0


# Both in memory only, like the failures of pricing.py: a restart asks again.
failures: dict[Key, pricing.FetchFailure] = {}
# The days already asked for: some never get a close (holidays, or a security that Yahoo
# knows only since later), and must not be asked for on every page.
_asked: dict[Key, _Asked] = {}

_backfill_lock = threading.Lock()


def clear_memory() -> None:
    failures.clear()
    _asked.clear()


def retry_failed() -> None:
    """Make the histories that just failed due again ("Actualiser", "Réessayer"). They stay
    known as failed: the curve drawn without them must not disappear meanwhile."""
    for key, failure in list(failures.items()):
        failures[key] = replace(failure, attempted_at=datetime.min)


def forget(session: Session, asset: Asset) -> None:
    """Drop the past closes and the splits of an Asset whose ticker changes."""
    session.execute(
        delete(PriceHistory).where(PriceHistory.asset_id == asset.id, PriceHistory.is_backfilled)
    )
    session.execute(delete(ShareSplitEvent).where(ShareSplitEvent.asset_id == asset.id))
    keys: list[Key] = [("price", asset.id), ("split", asset.id)]
    for key in keys:
        failures.pop(key, None)
        _asked.pop(key, None)


# ---- what is missing ---------------------------------------------------------


def find_gaps(session: Session, settings: Settings, now: datetime | None = None) -> list[Gap]:
    """The histories to fetch now, those that failed a moment ago left out."""
    now = now or utc_now()
    today = local_today(settings.display_timezone, now)
    # At least a minute: the page asks again as long as something is due.
    ttl = max(1, settings.price_ttl_minutes)

    def has_just_failed(key: Key) -> bool:
        failure = failures.get(key)
        return failure is not None and is_fresh(failure.attempted_at, now, ttl)

    assets = traded_assets(session).values()
    yesterday = today - timedelta(days=1)
    stored = _stored_days(session, settings.display_timezone)
    gaps = []
    for key, need in _needs(assets, yesterday).items():
        if has_just_failed(key):
            continue
        days = stored.get(key, _Stored())
        asked = _asked.get(key)
        to_confirm = _to_confirm(need, days, yesterday) - (asked.to_confirm if asked else set())
        starts = [day - LONGEST_CLOSURE for day in to_confirm]
        missing = _first_missing_day(need, days, asked)
        if missing is not None:
            starts.append(missing)
        if starts:
            trade_days = frozenset(need.trade_days)
            is_first = not days.backfilled and asked is None
            gaps.append(Gap(key, min(starts), need.end, trade_days, is_first, to_confirm))
    for asset in assets:
        key = ("split", asset.id)
        asked = _asked.get(key)
        is_read = asked is not None and asked.end >= today
        if pricing.has_api_price(asset) and not is_read and not has_just_failed(key):
            gaps.append(Gap(key, today, today, frozenset(), is_first=False))
    return gaps


def without_past(session: Session) -> set[int]:
    """The Assets, by id, whose past closes were asked for and do not exist at the provider.
    Asking again would change nothing, unlike a failure."""
    statement = select(PriceHistory.asset_id).where(PriceHistory.is_backfilled).distinct()
    with_closes = set(session.scalars(statement))
    return {
        int(owner)
        for (kind, owner), asked in _asked.items()
        if kind == "price"
        and owner not in with_closes
        and asked.end - asked.start > LONGEST_SILENCE
    }


def traded_assets(session: Session) -> dict[int, Asset]:
    """Every Asset with a purchase, sold in full or not, by id."""
    statement = (
        select(Asset)
        .where(Asset.transactions.any())
        .options(
            selectinload(Asset.transactions),
            selectinload(Asset.recorded_splits),
            selectinload(Asset.unit_fees),
        )
        .order_by(Asset.id)
    )
    return {asset.id: asset for asset in session.scalars(statement)}


def _needs(assets: Iterable[Asset], yesterday: date) -> dict[Key, _Need]:
    needs: dict[Key, _Need] = {}
    for asset in assets:
        trade_days = {row.trade_date for row in asset.transactions}
        start = min(trade_days)
        end = yesterday if history.open_lots(asset) else min(max(trade_days), yesterday)
        if start > end:
            continue
        keys: list[Key] = []
        if pricing.has_api_price(asset):
            keys.append(("price", asset.id))
        if asset.currency != EUR:
            keys.append(("fx", asset.currency))
        for key in keys:
            need = needs.setdefault(key, _Need(start, end, set()))
            need.start, need.end = min(need.start, start), max(need.end, end)
            need.trade_days |= trade_days
    return needs


def _stored_days(session: Session, tz_name: str) -> dict[Key, _Stored]:
    stored: dict[Key, _Stored] = {}
    prices = select(
        PriceHistory.asset_id, PriceHistory.price_date, PriceHistory.source, PriceHistory.fetched_at
    )
    rates = select(FxRate.currency, FxRate.rate_date, FxRate.source, FxRate.fetched_at)
    for kind, statement in (("price", prices), ("fx", rates)):
        for owner, day, source, fetched_at in session.execute(statement):
            days = stored.setdefault((kind, owner), _Stored())
            days.known.add(day)
            if source.endswith(BACKFILL_SUFFIX):
                days.backfilled.add(day)
            elif source != "manual" and to_local(fetched_at, tz_name).date() == day:
                days.same_day.add(day)
    return stored


def _to_confirm(need: _Need, stored: _Stored, yesterday: date) -> frozenset[date]:
    """The last row of each past year, when it may date from before the close. Not the one that
    is still the current price of an Asset held: a backfilled row never is."""
    last_of_year: dict[int, date] = {}
    for day in stored.known:
        last_of_year[day.year] = max(day, last_of_year.get(day.year, day))
    is_held = need.end == yesterday
    return frozenset(
        day
        for day in last_of_year.values()
        if day in stored.same_day
        and date(day.year, 12, 31) <= yesterday
        and need.start <= day <= need.end
        and not (is_held and day == stored.newest_current)
    )


def _first_missing_day(need: _Need, stored: _Stored, asked: _Asked | None) -> date | None:
    """Where to fetch from, None when nothing is missing. A fetch always goes on to the end:
    everything up to the last backfilled day has therefore been asked for."""
    missing = []
    check_from = need.start
    if stored.backfilled:
        check_from = max(need.start, max(stored.backfilled) + timedelta(days=1))
        if min(stored.backfilled) > need.start + LONGEST_CLOSURE:
            missing.append(need.start)  # an earlier purchase was entered
    missing += [day for day in _weekdays(check_from, need.end) if day not in stored.known]
    if asked:
        missing = [day for day in missing if not asked.start <= day <= asked.end]
    # A purchase entered later, on a day whose close was not kept.
    missing += [
        day
        for day in need.trade_days - stored.known
        if day <= need.end and day.weekday() < 5 and not (asked and day in asked.trade_days)
    ]
    return min(missing, default=None)


def _weekdays(start: date, end: date) -> list[date]:
    days = (start + timedelta(days=n) for n in range((end - start).days + 1))
    return [day for day in days if day.weekday() < 5]


# ---- fetch and store -----------------------------------------------------------


def run(
    session_factory: sessionmaker[Session],
    price_provider: PriceProvider,
    fx_provider: FxProvider,
    settings: Settings,
    now: datetime | None = None,
) -> BackfillReport:
    """Fetch whatever is missing: two requests per Asset, one per currency. Never raises
    because of a provider: failures are counted in the report."""
    now = now or utc_now()
    report = BackfillReport()
    # A second caller waits, then finds nothing left to fetch.
    with _backfill_lock, session_factory() as session:
        gaps = find_gaps(session, settings, now)
        if not gaps:
            return report
        assets = traded_assets(session)
        tickers = {asset.id: asset.ticker or "" for asset in assets.values()}
        session.rollback()  # nothing stays open in the database during the requests

        def fetch(gap: Gap) -> PriceSeries | list[FxQuote] | list[ShareSplit]:
            kind, owner = gap.key
            if kind == "split":
                return price_provider.get_splits(tickers[owner])
            if kind == "price":
                return price_provider.get_history(tickers[owner], gap.start, gap.end)
            return fx_provider.get_rates(str(owner), gap.start, gap.end)

        results = fetch_all(fetch, gaps)

        today = local_today(settings.display_timezone, now)
        with pricing.refresh_lock:
            for gap, result in zip(gaps, results, strict=True):
                if gap.key[0] == "split":
                    error = _store_splits(session, gap, result, tickers)
                else:
                    error = _store(session, gap, result, tickers, price_provider.name, today, now)
                if error is None:
                    failures.pop(gap.key, None)
                    _remember(gap)
                    report.fetched += gap.key[0] != "split"
                else:
                    logger.warning("history of %s failed: %s", gap.key, error)
                    failures[gap.key] = pricing.FetchFailure(error, now)
                    report.failed += 1
            session.commit()
    return report


def _remember(gap: Gap) -> None:
    before = _asked.get(gap.key)
    start, end = gap.start, gap.end
    if before is not None:
        start, end = min(start, before.start), max(end, before.end)
    confirmed = gap.to_confirm | (before.to_confirm if before else frozenset())
    _asked[gap.key] = _Asked(start, end, gap.trade_days, confirmed)


def _store_splits(
    session: Session, gap: Gap, result: list[ShareSplit] | ProviderError, tickers: dict[int, str]
) -> str | None:
    """Replace the known splits of an Asset. Returns an error message, like `_store`."""
    if isinstance(result, ProviderError):
        return str(result)
    asset = session.get(Asset, gap.key[1], populate_existing=True)
    if asset is None or (asset.ticker or "") != tickers[asset.id]:
        return "the listing changed meanwhile"
    session.execute(delete(ShareSplitEvent).where(ShareSplitEvent.asset_id == asset.id))
    session.add_all(
        ShareSplitEvent(asset_id=asset.id, ex_date=s.ex_date, ratio=s.ratio) for s in result
    )
    return None


def _store(
    session: Session,
    gap: Gap,
    result: PriceSeries | list[FxQuote] | ProviderError,
    tickers: dict[int, str],
    price_source: str,
    today: date,
    now: datetime,
) -> str | None:
    """Save what was fetched. Returns an error message when it cannot be used."""
    if isinstance(result, ProviderError):
        return str(result)

    kind, owner = gap.key
    if isinstance(result, PriceSeries):
        asset = session.get(Asset, owner, populate_existing=True)
        if asset is None or (asset.ticker or "") != tickers[asset.id]:
            return "the listing changed meanwhile"
        if result.currency and result.currency != asset.currency:
            return f"quoted in {result.currency}, the asset is in {asset.currency}"
        if result.currency:
            pricing.set_price_scale(session, asset, result.price_scale)
        values = {point.day: point.close for point in result.points}
        source = price_source
    else:
        values = {quote.rate_date: quote.rate for quote in result}
        source = result[0].source if result else ""

    values = {day: v for day, v in values.items() if gap.start <= day <= gap.end and v > 0}
    kept = calc.days_to_keep(values, today, also=gap.trade_days)
    common = {"source": source + BACKFILL_SUFFIX, "fetched_at": now}
    if not kept:
        return None
    # A day without trading takes the last value before it.
    series = sorted(values.items())
    closes = {day: calc.last_at(series, day) for day in gap.to_confirm}
    for day, value in closes.items():
        if value is None:
            continue
        if kind == "price":
            session.execute(
                update(PriceHistory)
                .where(PriceHistory.asset_id == owner, PriceHistory.price_date == day)
                .values(price=value, **common)
            )
        else:
            session.execute(
                update(FxRate)
                .where(FxRate.currency == owner, FxRate.rate_date == day)
                .values(rate=value, **common)
            )
    if kind == "price":
        rows = [{"asset_id": owner, "price_date": d, "price": values[d], **common} for d in kept]
        session.execute(insert(PriceHistory).on_conflict_do_nothing(), rows)
    else:
        rows = [{"currency": owner, "rate_date": d, "rate": values[d], **common} for d in kept]
        session.execute(insert(FxRate).on_conflict_do_nothing(), rows)
    return None
