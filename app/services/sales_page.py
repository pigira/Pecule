"""Builds what the "Ventes" page shows. Reads the database only, like portfolio.py."""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app import calc
from app.services import pricing
from app.services.history_lists import Filter, YearGroup, asset_filter, by_year, envelope_filter
from app.services.portfolio import SaleView, list_sales


@dataclass(frozen=True)
class SalesPageView:
    is_empty: bool  # nothing was ever sold, whatever the filters
    envelopes: Filter
    assets: Filter
    sales: list[SaleView]  # those of the filters, the most recent first
    years: list[YearGroup[SaleView]]  # empty: a short list
    realized: calc.RealizedResult


def build(
    session: Session, *, envelope_id: int | None = None, asset_id: int | None = None
) -> SalesPageView:
    """Unknown filters are ignored."""
    everything = list_sales(session, pricing.latest_fx_rates(session))
    sold = [sale.transaction for sale in everything]
    envelopes = envelope_filter(session, {row.envelope for row in sold}, envelope_id)
    assets = asset_filter(session, {row.asset for row in sold}, asset_id)
    sales = [
        sale
        for sale in everything
        if envelopes.chosen in (None, sale.transaction.envelope_id)
        and assets.chosen in (None, sale.transaction.asset_id)
    ]
    return SalesPageView(
        is_empty=not everything,
        envelopes=envelopes,
        assets=assets,
        sales=sales,
        years=sales_by_year(sales),
        realized=calc.compute_realized([sale.result for sale in sales]),
    )


def sales_by_year(sales: list[SaleView]) -> list[YearGroup[SaleView]]:
    """With the Realized P/L of each year."""
    return by_year(sales, lambda s: s.transaction.trade_date, lambda s: s.result.pl_eur)
