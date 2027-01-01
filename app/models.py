"""SQLAlchemy ORM models (the whole database schema)."""

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.loans import EFFECTS, MAX_MONTHS, REPAYMENT_TYPES
from app.timeutil import utc_now

ASSET_TYPES = ("etf", "stock", "fund")
ENVELOPE_TYPES = ("cto", "pea", "pea_pme", "assurance_vie", "per")
# The Exit-taxed Envelopes (GLOSSARY.md): only the money taken out is taxed. Not the PER.
EXIT_TAXED_TYPES = ("pea", "pea_pme", "assurance_vie")
# How a lot was acquired. "standard": an ordinary purchase.
ORIGINS = ("standard", "espp", "rsu", "drip")
# Every database holds at least this envelope until another one exists.
DEFAULT_ENVELOPE_NAME = "Compte par défaut"


# What an Envelope can receive, as spelled in the CSV file and in the database.
REINVESTED = "dividende_reinvesti"
INCOME_TYPES = ("dividende", "interet", "indemnite", REINVESTED)

# What a Property is used for.
PROPERTY_USES = ("main_home", "second_home", "rental")
# What was paid for a Property beside its price: Acquisition costs, or Works.
ACQUISITION = "acquisition"
WORKS = "works"
PURCHASE = "purchase"  # the `type` of a Property in its CSV file, where a cost has its kind
# The categories of each. Not checked by the database, where adding one would mean rebuilding
# the table.
NOTARY = "notary"  # from before the two below: which deed it paid for is not known
NOTARY_LOAN = "notary_loan_deed"
NOTARY_PURCHASE = "notary_purchase_deed"
COST_CATEGORIES = {
    ACQUISITION: (
        "estate_agent",
        "financial_adviser",
        NOTARY_LOAN,
        NOTARY_PURCHASE,
        NOTARY,
        "transfer_tax",
        "valuation",
        "guarantee",
        "other",
    ),
    WORKS: (
        "kitchen",
        "bathroom",
        "heating_insulation",
        "electricity_plumbing",
        "roof_facade",
        "floors_walls",
        "outdoor",
        "other",
    ),
}
# What may happen to a Loan during its term.
RATE_CHANGE = "rate_change"
EARLY_REPAYMENT = "early_repayment"
LOAN_CHANGE_KINDS = (RATE_CHANGE, EARLY_REPAYMENT)
LOAN = "loan"  # the `type` of a Loan in the CSV file of the Properties
WOZ_VALUE = "woz_value"  # the same for a WOZ value
LOAN_INTEREST = "loan_interest"  # and for the interest of a year, from the lender


class SchemaVersion(Base):
    """Single row holding the schema version, for future migrations."""

    __tablename__ = "schema_version"

    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    applied_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class Envelope(Base):
    """A named tax wrapper ("compte": PEA, CTO...) opened at one broker. Holds Lots,
    Sales and Income."""

    __tablename__ = "envelopes"
    __table_args__ = (
        UniqueConstraint("name", name="uq_envelopes_name"),
        CheckConstraint(
            f"envelope_type in ({', '.join(repr(code) for code in ENVELOPE_TYPES)})",
            name="ck_envelopes_type",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    envelope_type: Mapped[str] = mapped_column(String(20))
    broker: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # NULL: unknown, the date of the envelope's oldest lot stands in for it.
    opening_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Where it is held, as an ISO code of app/countries.py. NULL: not filled in. Only the Tax
    # report uses it.
    country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    # For the user and their AI tool, in free text: where the Statements are, and how to get
    # them. Never a login nor a password.
    site: Mapped[str | None] = mapped_column(String(200), nullable=True)
    how_to_get_statements: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)

    # Cost properties, as typed: percentages (0.5 = 0.5 %) and EUR amounts.
    # NULL is "not filled in": no such fee, or, for the exit tax, an unknown tax.
    management_fee_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    custody_fee_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    custody_fee_per_position_eur: Mapped[float | None] = mapped_column(Float, nullable=True)
    account_fee_eur: Mapped[float | None] = mapped_column(Float, nullable=True)
    order_fee_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    order_fee_min_eur: Mapped[float | None] = mapped_column(Float, nullable=True)
    entry_fee_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    exit_tax_rate_before_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    exit_tax_threshold_years: Mapped[int | None] = mapped_column(Integer, nullable=True)
    exit_tax_rate_after_pct: Mapped[float | None] = mapped_column(Float, nullable=True)

    transactions: Mapped[list["Transaction"]] = relationship(back_populates="envelope")
    income: Mapped[list["Income"]] = relationship(back_populates="envelope")

    @property
    def is_exit_taxed(self) -> bool:
        return self.envelope_type in EXIT_TAXED_TYPES


class Asset(Base):
    """A security as listed on one exchange. Identity = (isin, exchange).

    The same ISIN bought on two exchanges (e.g. Amsterdam in EUR and London in
    GBP) is two assets, because price and currency differ.
    """

    __tablename__ = "assets"
    __table_args__ = (
        UniqueConstraint("isin", "exchange", name="uq_assets_isin_exchange"),
        CheckConstraint("asset_type in ('etf', 'stock', 'fund')", name="ck_assets_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    isin: Mapped[str] = mapped_column(String(12))
    name: Mapped[str] = mapped_column(String(200))
    asset_type: Mapped[str] = mapped_column(String(10))
    # ISO 4217 code of the *major* unit: "GBP" even when the exchange quotes in pence.
    currency: Mapped[str] = mapped_column(String(3))
    ticker: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # Exchange code; empty string (not NULL) when there is no listing, so that
    # the unique constraint still applies.
    exchange: Mapped[str] = mapped_column(String(30), default="")
    # Multiplier from the quoted unit to `currency` (0.01 for a quote in pence).
    price_scale: Mapped[float] = mapped_column(Float, default=1.0)
    # True: no API quote; the owner types the current price by hand.
    manual_price: Mapped[bool] = mapped_column(Boolean, default=False)
    # Ongoing charges: the Asset's own yearly fee, in percent. NULL: not filled in.
    ongoing_charges_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Discount of the employer's share plan, in percent of the market price. It only
    # suggests the market price of a new ESPP lot. NULL: not filled in.
    espp_discount_pct: Mapped[float | None] = mapped_column(Float, nullable=True)

    transactions: Mapped[list["Transaction"]] = relationship(
        back_populates="asset",
        cascade="all, delete-orphan",
        order_by="Transaction.trade_date, Transaction.id",
    )
    recorded_splits: Mapped[list["RecordedSplit"]] = relationship(
        back_populates="asset",
        cascade="all, delete-orphan",
        order_by="RecordedSplit.split_date",
    )
    unit_fees: Mapped[list["UnitFee"]] = relationship(
        back_populates="asset",
        cascade="all, delete-orphan",
        order_by="UnitFee.fee_date, UnitFee.id",
    )


class Transaction(Base):
    """One acquisition ("lot", type 'buy') or one Sale (type 'sell', quantity positive).
    Which Lots a Sale consumes is derived, never stored (docs/adr/0001)."""

    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint("type in ('buy', 'sell')", name="ck_transactions_type"),
        CheckConstraint(
            f"origin in ({', '.join(repr(code) for code in ORIGINS)})",
            name="ck_transactions_origin",
        ),
        Index("ix_transactions_asset_date", "asset_id", "trade_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"))
    envelope_id: Mapped[int] = mapped_column(ForeignKey("envelopes.id"))
    type: Mapped[str] = mapped_column(String(4), default="buy")
    trade_date: Mapped[date] = mapped_column(Date)
    quantity: Mapped[float] = mapped_column(Float)
    unit_price: Mapped[float] = mapped_column(Float)  # asset currency
    fees: Mapped[float] = mapped_column(Float, default=0.0)  # asset currency
    # Asset-currency units per 1 EUR on trade_date. NULL for EUR assets.
    fx_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Where fx_rate came from: provider label ('ecb', ...) or 'manual'.
    fx_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    origin: Mapped[str] = mapped_column(String(10), default="standard", server_default="standard")
    # Market price per share on the acquisition date, asset currency. NULL: not filled
    # in, taken to be unit_price. Never part of the cost.
    market_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)

    asset: Mapped[Asset] = relationship(back_populates="transactions")
    envelope: Mapped[Envelope] = relationship(back_populates="transactions")
    # The Reinvested dividend that paid for this Lot: such a "linked Lot" is read-only.
    income: Mapped["Income | None"] = relationship(back_populates="lot")

    # Hybrids: they also work in a query, as in select(...).where(Transaction.is_lot).
    @hybrid_property
    def is_lot(self) -> bool:
        return self.type == "buy"

    @hybrid_property
    def is_sale(self) -> bool:
        return self.type == "sell"


class Income(Base):
    """Money an Envelope actually received without selling, as its broker reported it.
    Imported from a CSV file (services/income_import.py), never edited."""

    __tablename__ = "cash_movements"
    __table_args__ = (
        CheckConstraint(
            f"type in ({', '.join(repr(code) for code in INCOME_TYPES)})",
            name="ck_cash_movements_type",
        ),
        UniqueConstraint("lot_id", name="uq_cash_movements_lot"),
        Index("ix_cash_movements_envelope_date", "envelope_id", "pay_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    envelope_id: Mapped[int] = mapped_column(ForeignKey("envelopes.id"))
    # NULL: interest, or an ISIN never bought in this Envelope (yet).
    asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id"), nullable=True)
    isin: Mapped[str | None] = mapped_column(String(12), nullable=True)  # as in the file
    title: Mapped[str] = mapped_column(String(200))  # as in the file
    # The Lot of a Reinvested dividend, and whether the import created it (False: it was
    # already entered, and the import attached it).
    lot_id: Mapped[int | None] = mapped_column(ForeignKey("transactions.id"), nullable=True)
    lot_created: Mapped[bool] = mapped_column(Boolean, default=False)
    type: Mapped[str] = mapped_column(String(20))
    pay_date: Mapped[date] = mapped_column(Date)
    gross: Mapped[float] = mapped_column(Float)
    withholding: Mapped[float] = mapped_column(Float)  # negative: a refund
    net: Mapped[float] = mapped_column(Float)  # negative: a cancellation
    currency: Mapped[str] = mapped_column(String(3))
    # Currency units per 1 EUR on pay_date. NULL in EUR, as for the lots.
    fx_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    fx_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    source: Mapped[str] = mapped_column(String(200))  # where the row comes from
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)

    envelope: Mapped[Envelope] = relationship(back_populates="income")
    asset: Mapped[Asset | None] = relationship()
    lot: Mapped[Transaction | None] = relationship(back_populates="income")

    @property
    def net_eur(self) -> float:
        return self.net / (self.fx_rate or 1.0)


class TaxDetail(Base):
    """One amount the owner typed to complete a Tax report. Which ones a report asks for depends
    on its Tax country and its year. No row: not filled in, which is not zero."""

    __tablename__ = "tax_details"

    country: Mapped[str] = mapped_column(String(2), primary_key=True)  # a Tax country
    year: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    amount_eur: Mapped[float] = mapped_column(Float)


# Ends the `source` of a past price or rate fetched later, to draw the curves
# ("yahoo-history"). Such a row is never the current price or rate.
BACKFILL_SUFFIX = "-history"


class PriceHistory(Base):
    """Price cache: one row per asset and per day on which a price was obtained, plus past
    closes (services/backfill.py). Every row of an asset is in the unit of its price_scale."""

    __tablename__ = "price_history"

    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), primary_key=True)
    price_date: Mapped[date] = mapped_column(Date, primary_key=True)
    price: Mapped[float] = mapped_column(Float)  # raw quote, before price_scale
    source: Mapped[str] = mapped_column(String(20))
    fetched_at: Mapped[datetime] = mapped_column(DateTime)  # UTC

    @hybrid_property
    def is_backfilled(self) -> bool:
        return self.source.endswith(BACKFILL_SUFFIX)


class FxRate(Base):
    """FX cache. rate = units of `currency` per 1 EUR, valid on `rate_date`.

    A row for a weekend or holiday holds the rate of the last business day before it.
    """

    __tablename__ = "fx_rates"

    currency: Mapped[str] = mapped_column(String(3), primary_key=True)
    rate_date: Mapped[date] = mapped_column(Date, primary_key=True)
    rate: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(20))
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)  # UTC

    @hybrid_property
    def is_backfilled(self) -> bool:
        return self.source.endswith(BACKFILL_SUFFIX)


class RecordedSplit(Base):
    """A Share split of an Asset, in every Envelope that holds it, as recorded by the owner. The
    Lots keep what was typed: it is applied when their history is replayed (docs/adr/0005). Not to
    be confused with ShareSplitEvent, which the provider publishes and which changes no quantity."""

    __tablename__ = "recorded_splits"
    __table_args__ = (
        UniqueConstraint("asset_id", "split_date", name="uq_recorded_splits_asset_date"),
        CheckConstraint("ratio > 0 and ratio != 1", name="ck_recorded_splits_ratio"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"))
    split_date: Mapped[date] = mapped_column(Date)  # from this day on, its rows included
    ratio: Mapped[float] = mapped_column(Float)  # shares after for one before
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)

    asset: Mapped[Asset] = relationship(back_populates="recorded_splits")


class UnitFee(Base):
    """A Fee in units: shares of an Asset that an Envelope took. It is not a Transaction, so that
    nothing can take it for a purchase or a Sale. Like a RecordedSplit, it is applied when the
    history is replayed: every open Lot of the Position loses the same proportion
    (docs/adr/0005)."""

    __tablename__ = "unit_fees"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_unit_fees_quantity"),
        Index("ix_unit_fees_asset_date", "asset_id", "fee_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"))
    envelope_id: Mapped[int] = mapped_column(ForeignKey("envelopes.id"))
    fee_date: Mapped[date] = mapped_column(Date)
    quantity: Mapped[float] = mapped_column(Float)  # the shares taken, in the unit of that day
    # Only to show an amount: NULL when it was not given, never guessed nor used in a gain.
    unit_price: Mapped[float | None] = mapped_column(Float, nullable=True)  # asset currency
    # Asset-currency units per 1 EUR on fee_date. NULL for EUR assets, and without a price.
    fx_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    fx_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)

    asset: Mapped[Asset] = relationship(back_populates="unit_fees")
    envelope: Mapped[Envelope] = relationship()

    @property
    def amount_eur(self) -> float | None:
        """None without a price."""
        if self.unit_price is None:
            return None
        return self.quantity * self.unit_price / (self.fx_rate or 1.0)


class ShareSplitEvent(Base):
    """What the provider published about one split of an Asset, bonus shares included. What it
    changes to the past closes is derived (app/splits.py). Rewritten at each reading."""

    __tablename__ = "share_splits"

    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), primary_key=True)
    ex_date: Mapped[date] = mapped_column(Date, primary_key=True)
    ratio: Mapped[float] = mapped_column(Float)  # shares after for one before


class DividendEvent(Base):
    """What the provider published about one dividend, nothing else: projections, quantities
    and statuses are derived (app/dividends.py). Rewritten at each refresh."""

    __tablename__ = "dividend_events"

    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), primary_key=True)
    ex_date: Mapped[date] = mapped_column(Date, primary_key=True)
    pay_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # In `currency` (major unit), adjusted for splits. NULL: announced without its amount.
    amount_per_share: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(3))
    fetched_at: Mapped[datetime] = mapped_column(DateTime)  # UTC


class Property(Base):
    """A home or other building ("bien"), apart from the portfolio: no Envelope holds it, and none
    of its amounts counts in a gain. They are in EUR and for the whole Property: the Ownership
    share is applied when they are shown."""

    __tablename__ = "properties"
    __table_args__ = (
        UniqueConstraint("name", name="uq_properties_name"),
        CheckConstraint(
            f"use in ({', '.join(repr(code) for code in PROPERTY_USES)})", name="ck_properties_use"
        ),
        CheckConstraint("price_eur > 0", name="ck_properties_price"),
        CheckConstraint("share_pct > 0 and share_pct <= 100", name="ck_properties_share"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    country: Mapped[str] = mapped_column(String(2))  # an ISO code of app/countries.py
    use: Mapped[str] = mapped_column(String(20))
    purchase_date: Mapped[date] = mapped_column(Date)
    price_eur: Mapped[float] = mapped_column(Float)
    share_pct: Mapped[float] = mapped_column(Float, default=100.0)  # Ownership share
    address: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    # The day of registration at the address; empty: the purchase date stands for it.
    main_home_since: Mapped[date | None] = mapped_column(Date, nullable=True)

    costs: Mapped[list["PropertyCost"]] = relationship(
        back_populates="property",
        cascade="all, delete-orphan",
        order_by="PropertyCost.cost_date, PropertyCost.id",
    )
    loans: Mapped[list["Loan"]] = relationship(
        back_populates="property",
        cascade="all, delete-orphan",
        order_by="Loan.start_date, Loan.id",
    )
    woz_values: Mapped[list["WozValue"]] = relationship(
        back_populates="property", cascade="all, delete-orphan", order_by="WozValue.year"
    )


class PropertyCost(Base):
    """One of the Acquisition costs of a Property, or one row of its Works."""

    __tablename__ = "property_costs"
    __table_args__ = (
        CheckConstraint(
            f"kind in ({', '.join(repr(code) for code in COST_CATEGORIES)})",
            name="ck_property_costs_kind",
        ),
        CheckConstraint("amount_eur > 0", name="ck_property_costs_amount"),
        Index("ix_property_costs_property_date", "property_id", "cost_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    property_id: Mapped[int] = mapped_column(ForeignKey("properties.id"))
    kind: Mapped[str] = mapped_column(String(20))
    category: Mapped[str] = mapped_column(String(40))  # of COST_CATEGORIES[kind]
    cost_date: Mapped[date] = mapped_column(Date)
    amount_eur: Mapped[float] = mapped_column(Float)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)

    property: Mapped[Property] = relationship(back_populates="costs")


class WozValue(Base):
    """The WOZ value of a Property on 1 January of a year, one per year."""

    __tablename__ = "woz_values"
    __table_args__ = (
        UniqueConstraint("property_id", "year", name="uq_woz_values_property_year"),
        CheckConstraint("amount_eur > 0", name="ck_woz_values_amount"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    property_id: Mapped[int] = mapped_column(ForeignKey("properties.id"))
    year: Mapped[int] = mapped_column(Integer)  # of the valuation date
    amount_eur: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)

    property: Mapped[Property] = relationship(back_populates="woz_values")


def _one_of(column: str, values: tuple[str, ...]) -> str:
    return f"{column} in ({', '.join(repr(value) for value in values)})"


class Loan(Base):
    """Money borrowed for a Property ("prêt"), for the whole of it. Only what was typed: its
    schedule is worked out on every read (app/loans.py)."""

    __tablename__ = "loans"
    __table_args__ = (
        UniqueConstraint("property_id", "name", name="uq_loans_property_name"),
        CheckConstraint("amount_eur > 0", name="ck_loans_amount"),
        CheckConstraint(f"months between 1 and {MAX_MONTHS}", name="ck_loans_months"),
        CheckConstraint("rate_pct >= 0 and rate_pct <= 100", name="ck_loans_rate"),
        CheckConstraint(_one_of("repayment_type", REPAYMENT_TYPES), name="ck_loans_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    property_id: Mapped[int] = mapped_column(ForeignKey("properties.id"))
    name: Mapped[str] = mapped_column(String(100))
    amount_eur: Mapped[float] = mapped_column(Float)
    start_date: Mapped[date] = mapped_column(Date)
    months: Mapped[int] = mapped_column(Integer)  # the term
    rate_pct: Mapped[float] = mapped_column(Float)  # yearly, at the start
    repayment_type: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    # Whether its interest can be deducted in the Netherlands; empty: worked out from its terms.
    interest_deductible: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    property: Mapped[Property] = relationship(back_populates="loans")
    changes: Mapped[list["LoanChange"]] = relationship(
        back_populates="loan",
        cascade="all, delete-orphan",
        order_by="LoanChange.change_date, LoanChange.id",
    )
    interests: Mapped[list["LoanInterest"]] = relationship(
        back_populates="loan", cascade="all, delete-orphan", order_by="LoanInterest.year"
    )


class LoanChange(Base):
    """A new rate of a Loan, or an early repayment (`kind`). The columns of the other kind are
    empty."""

    __tablename__ = "loan_changes"
    __table_args__ = (
        CheckConstraint(
            "(kind = 'rate_change' and rate_pct >= 0 and rate_pct <= 100 and rate_pct is not null"
            " and amount_eur is null and effect is null) or "
            "(kind = 'early_repayment' and amount_eur > 0 and amount_eur is not null"
            f" and rate_pct is null and effect is not null and {_one_of('effect', EFFECTS)})",
            name="ck_loan_changes_kind",
        ),
        Index("ix_loan_changes_loan_date", "loan_id", "change_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    loan_id: Mapped[int] = mapped_column(ForeignKey("loans.id"))
    kind: Mapped[str] = mapped_column(String(20))
    change_date: Mapped[date] = mapped_column(Date)
    rate_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    amount_eur: Mapped[float | None] = mapped_column(Float, nullable=True)
    effect: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)

    loan: Mapped[Loan] = relationship(back_populates="changes")


class LoanInterest(Base):
    """The interest paid on a Loan in one year, from the annual statement of the lender. In the Tax
    report, it replaces that of the schedule."""

    __tablename__ = "loan_interests"
    __table_args__ = (
        UniqueConstraint("loan_id", "year", name="uq_loan_interests_loan_year"),
        CheckConstraint("amount_eur >= 0", name="ck_loan_interests_amount"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    loan_id: Mapped[int] = mapped_column(ForeignKey("loans.id"))
    year: Mapped[int] = mapped_column(Integer)
    amount_eur: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)

    loan: Mapped[Loan] = relationship(back_populates="interests")


class McpSwitch(Base):
    """Whether the MCP server answers. At most one row; none means off."""

    __tablename__ = "mcp_switch"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    is_on: Mapped[bool] = mapped_column(Boolean, default=False)
