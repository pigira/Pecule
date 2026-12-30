"""CSV exports of the transactions (with the recorded Share splits and the Fees in units), the
envelopes, the Income and the Properties:
a plain-text backup of what the owner typed or imported. Each can be imported again
(transaction_import.py, envelope_import.py, income_import.py, property_import.py)."""

import csv
import io

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models import (
    LOAN,
    LOAN_INTEREST,
    PURCHASE,
    WOZ_VALUE,
    Asset,
    Envelope,
    Loan,
    LoanChange,
    PriceHistory,
    Property,
    RecordedSplit,
    Transaction,
    UnitFee,
)
from app.services import income, income_file
from app.services.csv_file import plain_number
from app.services.envelopes import COST_FIELDS

CSV_COLUMNS = [
    "transaction_id",
    "isin",
    "name",
    "asset_type",
    "ticker",
    "exchange",
    "currency",
    "type",
    "trade_date",
    "quantity",
    "unit_price",
    "fees",
    "fx_rate",
    "fx_source",
    "envelope",
    "created_at",
    # Added later: last, so older exports keep their columns.
    "ongoing_charges_pct",
    "origin",
    "market_price",
    "espp_discount_pct",
    "manual_price",
    "price_scale",
    # On the first row of an Asset without quotes, the prices typed for it, by date
    # ("2026-06-01=13.0 2026-11-16=14.1"): no provider can give them back.
    "typed_prices",
    "ratio",  # of a Share split, whose other figures are empty
]


def transactions_csv(session: Session) -> str:
    """Machine-readable CSV: comma separated, ISO dates, "." as decimal separator."""
    transactions = (
        select(Transaction)
        .options(joinedload(Transaction.asset), joinedload(Transaction.envelope))
        .order_by(Transaction.trade_date, Transaction.id)
    )
    splits = (
        select(RecordedSplit)
        .options(joinedload(RecordedSplit.asset))
        .order_by(RecordedSplit.split_date, RecordedSplit.id)
    )
    fees = (
        select(UnitFee)
        .options(joinedload(UnitFee.asset), joinedload(UnitFee.envelope))
        .order_by(UnitFee.fee_date, UnitFee.id)
    )
    typed_prices = _typed_prices(session)
    rows = [(row.split_date, _split_cells(row)) for row in session.scalars(splits)]
    for row in session.scalars(transactions):
        cells = {**_transaction_cells(row), "typed_prices": typed_prices.pop(row.asset_id, "")}
        rows.append((row.trade_date, cells))
    rows += [(row.fee_date, _fee_cells(row)) for row in session.scalars(fees)]
    rows.sort(key=lambda row: row[0])  # stable: in a day, the splits, the transactions, the fees

    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, CSV_COLUMNS, restval="", lineterminator="\n")
    writer.writeheader()
    writer.writerows(cells for _, cells in rows)
    return buffer.getvalue()


def _transaction_cells(transaction: Transaction) -> dict[str, object]:
    return {
        **_asset_cells(transaction.asset),
        "transaction_id": transaction.id,
        "type": transaction.type,
        "trade_date": transaction.trade_date.isoformat(),
        "quantity": plain_number(transaction.quantity),
        "unit_price": plain_number(transaction.unit_price),
        "fees": plain_number(transaction.fees),
        "fx_rate": plain_number(transaction.fx_rate),
        "fx_source": transaction.fx_source or "",
        "envelope": transaction.envelope.name,
        "created_at": transaction.created_at.isoformat(timespec="seconds"),
        # How a Lot was acquired: a Sale has none (the column holds its default).
        "origin": "" if transaction.is_sale else transaction.origin,
        "market_price": plain_number(transaction.market_price),
    }


def _split_cells(split: RecordedSplit) -> dict[str, object]:
    """Without an Envelope: it is about them all. Without an id, which would look like that of a
    transaction."""
    return {
        **_asset_cells(split.asset),
        "type": "split",
        "trade_date": split.split_date.isoformat(),
        "ratio": plain_number(split.ratio),
        "created_at": split.created_at.isoformat(timespec="seconds"),
    }


def _fee_cells(fee: UnitFee) -> dict[str, object]:
    return {
        **_asset_cells(fee.asset),
        # Not the id alone, which is also that of a transaction. It tells identical fees apart.
        "transaction_id": f"fee-{fee.id}",
        "type": "fee_units",
        "trade_date": fee.fee_date.isoformat(),
        "quantity": plain_number(fee.quantity),
        "unit_price": plain_number(fee.unit_price),
        "fx_rate": plain_number(fee.fx_rate),
        "fx_source": fee.fx_source or "",
        "envelope": fee.envelope.name,
        "created_at": fee.created_at.isoformat(timespec="seconds"),
    }


def _asset_cells(asset: Asset) -> dict[str, object]:
    return {
        "isin": asset.isin,
        "name": asset.name,
        "asset_type": asset.asset_type,
        "ticker": asset.ticker or "",
        "exchange": asset.exchange,
        "currency": asset.currency,
        "ongoing_charges_pct": plain_number(asset.ongoing_charges_pct),
        "espp_discount_pct": plain_number(asset.espp_discount_pct),
        "manual_price": int(asset.manual_price),
        "price_scale": plain_number(asset.price_scale),
    }


def _typed_prices(session: Session) -> dict[int, str]:
    """By Asset id. The gains of a Period depend on the older ones too."""
    statement = (
        select(PriceHistory, Asset.price_scale)
        .join(Asset, PriceHistory.asset_id == Asset.id)
        .where(Asset.manual_price, ~PriceHistory.is_backfilled)
        .order_by(PriceHistory.price_date)
    )
    texts: dict[int, list[str]] = {}
    for row, price_scale in session.execute(statement):
        text = f"{row.price_date.isoformat()}={plain_number(row.price * price_scale)}"
        texts.setdefault(row.asset_id, []).append(text)
    return {asset_id: " ".join(prices) for asset_id, prices in texts.items()}


ENVELOPE_COLUMNS = [
    "envelope_id",
    "name",
    "envelope_type",
    "broker",
    "opening_date",
    *COST_FIELDS,
    "created_at",
    "country",  # added later
]


def envelopes_csv(session: Session) -> str:
    """Every envelope with all its properties, same conventions as transactions_csv."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(ENVELOPE_COLUMNS)
    for envelope in session.scalars(select(Envelope).order_by(Envelope.id)):
        writer.writerow(
            [
                envelope.id,
                envelope.name,
                envelope.envelope_type,
                envelope.broker or "",
                envelope.opening_date.isoformat() if envelope.opening_date else "",
                *(plain_number(getattr(envelope, name)) for name in COST_FIELDS),
                envelope.created_at.isoformat(timespec="seconds"),
                envelope.country or "",
            ]
        )
    return buffer.getvalue()


def income_csv(session: Session) -> str:
    """All the Income, the oldest first."""
    return income_file.write(reversed(income.all_income(session)))


PROPERTY_COLUMNS = [
    "name",
    "type",
    "date",
    "category",
    "amount_eur",
    "note",
    "country",
    "use",
    "share_pct",
    "address",
    "created_at",
    # Added later, for the Loans: last, so older exports keep their columns.
    "loan",  # its name
    "months",
    "rate_pct",
    "repayment_type",
    "effect",  # of an early repayment
    # Then for the Dutch Tax report.
    "main_home_since",
    "interest_deductible",  # yes, no, or empty when it is worked out
]


def properties_csv(session: Session) -> str:
    """Each Property, followed by its WOZ values, its Acquisition costs, its Works and its Loans,
    each with its changes of rate, its early repayments and the interest typed for a year."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, PROPERTY_COLUMNS, restval="", lineterminator="\n")
    writer.writeheader()
    properties = (
        select(Property)
        .options(
            selectinload(Property.costs),
            selectinload(Property.woz_values),
            selectinload(Property.loans).selectinload(Loan.changes),
            selectinload(Property.loans).selectinload(Loan.interests),
        )
        .order_by(Property.id)
    )
    for row in session.scalars(properties):
        writer.writerow(
            {
                "name": row.name,
                "type": PURCHASE,
                "date": row.purchase_date.isoformat(),
                "amount_eur": plain_number(row.price_eur),
                "country": row.country,
                "use": row.use,
                "share_pct": plain_number(row.share_pct),
                "address": row.address or "",
                "created_at": row.created_at.isoformat(timespec="seconds"),
                "main_home_since": (row.main_home_since.isoformat() if row.main_home_since else ""),
            }
        )
        for woz in row.woz_values:
            writer.writerow(
                {
                    "name": row.name,
                    "type": WOZ_VALUE,
                    "date": f"{woz.year}-01-01",
                    "amount_eur": plain_number(woz.amount_eur),
                    "created_at": woz.created_at.isoformat(timespec="seconds"),
                }
            )
        for cost in row.costs:
            writer.writerow(
                {
                    "name": row.name,
                    "type": cost.kind,
                    "date": cost.cost_date.isoformat(),
                    "category": cost.category,
                    "amount_eur": plain_number(cost.amount_eur),
                    "note": cost.note or "",
                    "created_at": cost.created_at.isoformat(timespec="seconds"),
                }
            )
        for loan in row.loans:
            writer.writerow(_loan_cells(loan))
            writer.writerows(_loan_change_cells(change) for change in loan.changes)
            for interest in loan.interests:
                writer.writerow(
                    {
                        "name": row.name,
                        "type": LOAN_INTEREST,
                        "date": f"{interest.year}-12-31",
                        "amount_eur": plain_number(interest.amount_eur),
                        "created_at": interest.created_at.isoformat(timespec="seconds"),
                        "loan": loan.name,
                    }
                )
    return buffer.getvalue()


def _loan_cells(loan: Loan) -> dict[str, object]:
    return {
        "name": loan.property.name,
        "type": LOAN,
        "date": loan.start_date.isoformat(),
        "amount_eur": plain_number(loan.amount_eur),
        "created_at": loan.created_at.isoformat(timespec="seconds"),
        "loan": loan.name,
        "months": loan.months,
        "rate_pct": plain_number(loan.rate_pct),
        "repayment_type": loan.repayment_type,
        "interest_deductible": {None: "", True: "yes", False: "no"}[loan.interest_deductible],
    }


def _loan_change_cells(change: LoanChange) -> dict[str, object]:
    return {
        "name": change.loan.property.name,
        "type": change.kind,
        "date": change.change_date.isoformat(),
        "amount_eur": plain_number(change.amount_eur),
        "created_at": change.created_at.isoformat(timespec="seconds"),
        "loan": change.loan.name,
        "rate_pct": plain_number(change.rate_pct),
        "effect": change.effect or "",
    }
