"""Create demo data:

    PRICE_PROVIDER=mock python -m app.seed_demo

Six assets covering every case the app handles: a USD stock with two lots
(one from an ESPP, one from an RSU),
an Amsterdam-listed EUR ETF, the same ETF bought in London where it is quoted
in pence (GBX), and an unlisted fund whose price is typed by hand. With PRICE_PROVIDER=mock the
resulting figures are exactly the reference values of the specification.
Two more ETFs show Sales, and leave those figures alone: one sold in part, over two
purchases, and one bought and sold in USD, now a Closed position.
They are spread over three envelopes: two CTOs at two brokers and a PER, each with
the exit tax its type suggests.
A fourth one, an assurance-vie, holds two made-up funds in units: a purchase, a Fee in units, a
Share split, then part of the first fund exchanged for the second one.

Every date is fixed and in the past, so the data stays valid whatever day it is created.

The command refuses to run on a database that already contains transactions.
"""

import sys
from datetime import date

from sqlalchemy import func, select

from app.config import get_settings
from app.db import init_db, make_engine, make_session_factory
from app.models import Envelope, RecordedSplit, Transaction, UnitFee
from app.providers import build_fx_provider, build_price_provider
from app.schemas import EnvelopeForm, LotForm, SaleForm
from app.services import backfill, envelopes, lots, pricing, sales
from app.timeutil import utc_now

DEMO_FUND_ISIN = "ZZ000PECULE5"  # made-up ISIN ("ZZ" is not a country) with a valid check digit

MICROSOFT = {
    "isin": "US5949181045",
    "name": "Microsoft Corporation",
    "asset_type": "stock",
    "ticker": "MSFT",
    "exchange": "NMS",
    "currency": "USD",
}
MSCI_WORLD = {
    "isin": "IE00B4L5Y983",
    "name": "iShares Core MSCI World UCITS ETF USD (Acc)",
    "asset_type": "etf",
    "ticker": "IWDA.AS",
    "exchange": "AMS",
    "currency": "EUR",
}
MSCI_WORLD_LONDON = {
    # Same ISIN as above on another exchange: a distinct asset (other price, other currency).
    **MSCI_WORLD,
    "ticker": "SWDA.L",
    "exchange": "LSE",
    "currency": "GBX",  # quoted in pence: stored as GBP with price_scale 0.01
}
ALL_WORLD = {
    "isin": "IE00BK5BQT80",
    "name": "Vanguard FTSE All-World UCITS ETF USD Accumulation",
    "asset_type": "etf",
    "ticker": "VWCE.DE",
    "exchange": "GER",
    "currency": "EUR",
}
ALL_WORLD_LONDON = {**ALL_WORLD, "ticker": "VWRA.L", "exchange": "LSE", "currency": "USD"}
PENSION_FUND = {
    "isin": DEMO_FUND_ISIN,
    "name": "Fonds de pension employeur (démo)",
    "asset_type": "fund",
    "currency": "EUR",
    "manual_price": True,
}
# The funds of the assurance-vie. 100 units bought at 99 EUR; 1 is taken as a fee: 99 are left, at
# 100 EUR each. Each becomes 10: 990 at 10 EUR. 500 are sold at 12 EUR, for 6,000 EUR that buy 100
# units of the other fund. At today's prices: 490 x 13 + 100 x 65 = 12,870 EUR for 9,900 EUR paid
# in, a gain of 2,970 EUR, exactly 30 %.
HORIZON_FUND = {
    "isin": "ZZ00HORIZON9",
    "name": "Fonds Horizon (démo)",
    "asset_type": "fund",
    "currency": "EUR",
    "manual_price": True,
}
BALANCE_FUND = {**HORIZON_FUND, "isin": "ZZ00BALANCE1", "name": "Fonds Équilibre (démo)"}

DEMO_ENVELOPES: list[dict[str, object]] = [
    {"name": "CTO Courtier A", "envelope_type": "cto", "broker": "Courtier A"},
    {"name": "CTO Courtier B", "envelope_type": "cto", "broker": "Courtier B"},
    {"name": "PER employeur", "envelope_type": "per", "opening_date": date(2021, 9, 1)},
    {
        "name": "Assurance-vie démo",
        "envelope_type": "assurance_vie",
        "opening_date": date(2015, 1, 12),  # more than 8 years ago: the lower rate, 24.7 %
    },
]

# Unit prices and fees are in the asset currency (pounds, not pence, for London).
DEMO_LOTS: list[dict[str, object]] = [
    {
        **MICROSOFT,
        "trade_date": date(2024, 3, 15),
        "quantity": 10,
        "unit_price": 400.00,
        "origin": "espp",
        "market_price": 444.44,
        "espp_discount_pct": 10,
        "fees": 1.00,
        "fx_rate": 1.0900,
        "fx_source": "ecb",
        "envelope": "CTO Courtier A",
    },
    {
        **MICROSOFT,
        "trade_date": date(2025, 6, 2),
        "quantity": 5,
        "unit_price": 450.00,
        "origin": "rsu",
        "fees": 1.00,
        "fx_rate": 1.1400,
        "fx_source": "ecb",
        "envelope": "CTO Courtier A",
    },
    {
        **MSCI_WORLD,
        "trade_date": date(2023, 9, 12),
        "quantity": 10,
        "unit_price": 80.00,
        "fees": 2.00,
        "envelope": "CTO Courtier B",
    },
    {
        **MSCI_WORLD_LONDON,
        "trade_date": date(2024, 11, 4),
        "quantity": 4,
        "unit_price": 78.40,
        "fees": 0.0,
        "fx_rate": 0.8400,
        "fx_source": "manual",
        "envelope": "CTO Courtier B",
    },
    {
        **PENSION_FUND,
        "trade_date": date(2022, 1, 31),
        "quantity": 120.5,
        "unit_price": 10.00,
        "fees": 0.0,
        "envelope": "PER employeur",
    },
    {
        **ALL_WORLD,
        "trade_date": date(2023, 10, 16),
        "quantity": 8,
        "unit_price": 98.50,
        "fees": 2.00,
        "envelope": "CTO Courtier B",
    },
    {
        **ALL_WORLD,
        "trade_date": date(2024, 8, 5),
        "quantity": 6,
        "unit_price": 112.40,
        "fees": 2.00,
        "envelope": "CTO Courtier B",
    },
    {
        **ALL_WORLD_LONDON,
        "trade_date": date(2024, 1, 15),
        "quantity": 12,
        "unit_price": 115.00,
        "fees": 3.00,
        "fx_rate": 1.0945,
        "fx_source": "ecb",
        "envelope": "CTO Courtier A",
    },
    {
        **HORIZON_FUND,
        "trade_date": date(2023, 1, 16),
        "quantity": 100,
        "unit_price": 99.00,
        "envelope": "Assurance-vie démo",
    },
    {
        **BALANCE_FUND,
        "trade_date": date(2025, 2, 3),
        "quantity": 100,
        "unit_price": 60.00,
        "envelope": "Assurance-vie démo",
    },
]
DEMO_UNIT_FEES: list[dict[str, object]] = [
    {
        **HORIZON_FUND,
        "fee_date": date(2023, 12, 29),
        "quantity": 1,
        "unit_price": 110.00,
        "envelope": "Assurance-vie démo",
    },
]
DEMO_SPLITS: list[dict[str, object]] = [
    {**HORIZON_FUND, "split_date": date(2024, 6, 3), "ratio": 10},
]
# Each one names the listing and the envelope of the Position it is sold from.
DEMO_SALES: list[dict[str, object]] = [
    {
        # All of the first purchase and part of the second (FIFO).
        **ALL_WORLD,
        "trade_date": date(2025, 3, 10),
        "quantity": 10,
        "unit_price": 121.00,
        "fees": 2.50,
        "envelope": "CTO Courtier B",
    },
    {
        # The whole Position: it is closed.
        **ALL_WORLD_LONDON,
        "trade_date": date(2024, 11, 18),
        "quantity": 12,
        "unit_price": 134.50,
        "fees": 3.00,
        "fx_rate": 1.0583,
        "fx_source": "ecb",
        "envelope": "CTO Courtier A",
    },
    {
        # The same day as the purchase of the other fund, for the same amount: an exchange.
        **HORIZON_FUND,
        "trade_date": date(2025, 2, 3),
        "quantity": 500,
        "unit_price": 12.00,
        "envelope": "Assurance-vie démo",
    },
]
# Of the funds without quotes, by ISIN.
CURRENT_PRICES = {DEMO_FUND_ISIN: 11.37, "ZZ00HORIZON9": 13.00, "ZZ00BALANCE1": 65.00}
# Typed at the time, each in the unit of its day: before and after the split.
OLDER_PRICES = {
    "ZZ00HORIZON9": {date(2023, 12, 29): 110.00, date(2024, 12, 31): 11.80},
}


def main() -> int:
    settings = get_settings()
    engine = make_engine(settings.database_url)
    init_db(engine)

    session_factory = make_session_factory(engine)
    price_provider = build_price_provider(settings)
    fx_provider = build_fx_provider(settings)

    with session_factory() as session:
        existing = session.scalar(select(func.count()).select_from(Transaction))
        if existing:
            print(f"The database already contains {existing} transaction(s): nothing was changed.")
            print("Point DATABASE_URL at a new file to create a separate demo database.")
            return 1

        envelope_by_name: dict[str, Envelope] = {}
        for values in DEMO_ENVELOPES:
            envelope = envelopes.create_envelope(
                session,
                EnvelopeForm.model_validate(
                    {
                        **values,
                        **envelopes.default_exit_tax_fields(str(values["envelope_type"])),
                    }
                ),
            )
            envelope_by_name[envelope.name] = envelope

        for values in DEMO_LOTS:
            lot = {**values, "envelope_id": envelope_by_name[str(values["envelope"])].id}
            asset = lots.create_lot(session, LotForm.model_validate(lot), settings).asset
            if asset.manual_price:
                pricing.set_manual_price(session, asset, CURRENT_PRICES[asset.isin], settings)
            for day, price in OLDER_PRICES.get(asset.isin, {}).items():
                pricing.store_price(session, asset.id, day, price, "manual", utc_now())

        # Only an import adds these two in the app: they have no form.
        for values in DEMO_SPLITS:
            session.add(
                RecordedSplit(
                    asset=lots.find_asset(session, str(values["isin"]), ""),
                    split_date=values["split_date"],
                    ratio=values["ratio"],
                )
            )
        for values in DEMO_UNIT_FEES:
            session.add(
                UnitFee(
                    asset=lots.find_asset(session, str(values["isin"]), ""),
                    envelope=envelope_by_name[str(values["envelope"])],
                    fee_date=values["fee_date"],
                    quantity=values["quantity"],
                    unit_price=values["unit_price"],
                )
            )
        session.commit()

        for values in DEMO_SALES:
            asset = lots.find_asset(session, str(values["isin"]), str(values.get("exchange", "")))
            envelope = envelope_by_name[str(values["envelope"])]
            sales.create_sale(session, asset, envelope, SaleForm.model_validate(values))

        asset_count = len(lots.all_assets(session))
        report = pricing.refresh_all(session, price_provider, fx_provider, settings)
    backfill.run(session_factory, price_provider, fx_provider, settings)

    print(
        f"Demo data created in {settings.database_url}: {len(DEMO_LOTS)} purchases, "
        f"{len(DEMO_SALES)} sales, {len(DEMO_SPLITS)} split, {len(DEMO_UNIT_FEES)} fee in units, "
        f"{asset_count} assets."
    )
    print(
        f"Prices: {report.prices_updated} fetched, {report.prices_failed} failed "
        f"(provider: {settings.price_provider})."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
