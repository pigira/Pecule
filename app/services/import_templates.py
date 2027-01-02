"""The templates to download: the format of each import, reduced to the columns worth filling in,
with example rows. Those are recognised by their Envelope (csv_file.EXAMPLE) and never imported.
The same in both Interface languages, like the exports."""

import csv
import io

from app.services import income_file
from app.services.csv_file import EXAMPLE


def transactions_template() -> str:
    """A purchase and a Sale in EUR, a Share split of the same Asset, an ESPP purchase in USD whose
    FX rate is left to the import, a fund without quotes, and a Fee in units of that fund."""
    purchase = {
        "isin": "ZZ000PECULE5",
        "name": "Exemple ETF",
        "asset_type": "etf",
        "ticker": "EXEMPLE.PA",
        "exchange": "PAR",
        "currency": "EUR",
        "type": "buy",
        "trade_date": "2024-03-15",
        "quantity": "10",
        "unit_price": "80.25",
        "fees": "1.99",
        "fx_rate": "",
        "envelope": EXAMPLE,
        "ongoing_charges_pct": "0.2",
        "origin": "standard",
        "market_price": "",
        "espp_discount_pct": "",
        "manual_price": "0",
        "ratio": "",
    }
    sale = {
        "type": "sell",
        "trade_date": "2025-06-02",
        "quantity": "4",
        "unit_price": "95",
        "origin": "",
    }
    split = {
        "type": "split",
        "trade_date": "2025-09-01",
        "ratio": "2",
        "quantity": "",
        "unit_price": "",
        "fees": "",
        "origin": "",
    }
    espp = {
        "name": "Exemple Inc",
        "asset_type": "stock",
        "ticker": "EXEMPLE",
        "exchange": "NMS",
        "currency": "USD",
        "unit_price": "90",
        "fees": "0",
        "ongoing_charges_pct": "",
        "origin": "espp",
        "market_price": "100",
        "espp_discount_pct": "10",
    }
    fund = {
        "name": "Exemple Fonds",
        "asset_type": "fund",
        "ticker": "",
        "exchange": "",
        "manual_price": "1",
    }
    fee = {
        **fund,
        "type": "fee_units",
        "trade_date": "2024-12-31",
        "quantity": "0.05",
        "unit_price": "",
        "fees": "",
        "ongoing_charges_pct": "",
        "origin": "",
    }
    changes: list[dict[str, str]] = [{}, sale, split, espp, fund, fee]
    return _csv(",", [{**purchase, **change} for change in changes])


def envelopes_template() -> str:
    return _csv(
        ",",
        [
            {
                "name": EXAMPLE,
                "envelope_type": "pea",
                "broker": "Exemple Bourse",
                "opening_date": "2019-02-04",
                "management_fee_pct": "",
                "custody_fee_pct": "0.1",
                "custody_fee_per_position_eur": "",
                "account_fee_eur": "",
                "order_fee_pct": "0.5",
                "order_fee_min_eur": "1.99",
                "entry_fee_pct": "",
                "exit_tax_rate_before_pct": "31.4",
                "exit_tax_threshold_years": "5",
                "exit_tax_rate_after_pct": "18.6",
                "country": "FR",
                "site": "www.exemple-bourse.fr",
                "how_to_get_statements": "Menu Documents : un fichier PDF par ordre",
            },
            {"name": EXAMPLE, "envelope_type": "cto", "exit_tax_rate_before_pct": "31.4"},
        ],
    )


def properties_template() -> str:
    """A Property held at 50 %, its WOZ value, one of its Acquisition costs, one row of its Works,
    and a Loan with a change of rate, an early repayment and the interest of a year."""
    purchase = {
        "name": EXAMPLE,
        "type": "purchase",
        "date": "2024-03-01",
        "category": "",
        "amount_eur": "300000",
        "note": "",
        "country": "NL",
        "use": "main_home",
        "share_pct": "50",
        "address": "",
        "loan": "",
        "months": "",
        "rate_pct": "",
        "repayment_type": "",
        "effect": "",
        "main_home_since": "2024-04-15",
        "interest_deductible": "",
    }
    woz = {"name": EXAMPLE, "type": "woz_value", "date": "2025-01-01", "amount_eur": "310000"}
    notary = {
        "name": EXAMPLE,
        "type": "acquisition",
        "date": "2024-03-01",
        "category": "notary_loan_deed",
        "amount_eur": "1500.50",
    }
    kitchen = {**notary, "type": "works", "date": "2024-06-10", "category": "kitchen"}
    kitchen |= {"amount_eur": "12000", "note": "Exemple"}
    loan = {
        "name": EXAMPLE,
        "type": "loan",
        "date": "2024-03-01",
        "amount_eur": "250000",
        "loan": "Exemple",
        "months": "360",
        "rate_pct": "3.8",
        "repayment_type": "constant_instalment",
    }
    of_loan = {"name": EXAMPLE, "loan": "Exemple"}
    rate = {**of_loan, "type": "rate_change", "date": "2025-03-01", "rate_pct": "3.5"}
    early = {**of_loan, "type": "early_repayment", "date": "2025-09-01", "amount_eur": "10000"}
    early |= {"effect": "shorter_term"}
    interest = {**of_loan, "type": "loan_interest", "date": "2025-12-31", "amount_eur": "9200"}
    return _csv(",", [purchase, woz, notary, kitchen, loan, rate, early, interest])


def income_template() -> str:
    dividend = {
        **dict.fromkeys(income_file.COLUMNS, ""),
        "date_paiement": "2025-05-14",
        "compte": EXAMPLE,
        "type": "dividende",
        "titre": "Exemple SA",
        "isin": "ZZ000PECULE5",
        "devise": "EUR",
        "brut": "30.00",
        "retenue": "4.50",
        "net": "25.50",
    }
    reinvested = {
        "type": "dividende_reinvesti",
        "brut": "12.00",
        "retenue": "",
        "net": "12.00",
        "parts_reinvesties": "0.2",
        "valeur_liquidative": "60.00",
    }
    interest = {"type": "interet", "titre": "Interets", "isin": "", "retenue": ""}
    return _csv(";", [dividend, {**dividend, **reinvested}, {**dividend, **interest, "net": "30"}])


def _csv(delimiter: str, rows: list[dict[str, str]]) -> str:
    """The first row has every column."""
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer, list(rows[0]), restval="", delimiter=delimiter, lineterminator="\n"
    )
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()
