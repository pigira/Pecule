"""The CSV of a Dutch Tax report: everything the page shows. The same in both languages."""

import csv
import io

from app.services.csv_file import plain_number
from app.services.dutch_report import DutchReport, Valuation
from app.services.tax_report import lacks_rate
from app.services.tax_report_file import INCOME_KINDS, envelope_cells, number

CSV_COLUMNS = [
    "kind",
    "name",
    "envelope",
    "envelope_country",
    "isin",
    "currency",
    "date",
    "fx_rate",
    "gross_eur",
    "withheld_eur",
    "credit_eur",
    "quantity_start",
    "price_start",
    "price_date_start",
    "fx_rate_start",
    "value_start_eur",
    "bought_eur",
    "sold_eur",
    "quantity_end",
    "price_end",
    "price_date_end",
    "fx_rate_end",
    "value_end_eur",
    "change_eur",
    "amount_eur",
    "rate",
    "to_check",
]


def report_csv(report: DutchReport) -> str:
    """One row per Position, per Income, per typed detail ("detail"), per step of both
    computations ("step") and per price, rate or detail that is missing ("missing_…")."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, CSV_COLUMNS, restval="", lineterminator="\n")
    writer.writeheader()
    for row in report.positions:
        change = "" if row.movement is None else number(row.movement.change_eur)
        to_check = "fx_rate" if row.rows_without_rate else ""
        writer.writerow(
            {
                "kind": "position",
                "name": row.asset.name,
                **envelope_cells(row.envelope),
                "isin": row.asset.isin,
                "currency": row.asset.currency,
                **_valuation(row.start, "start"),
                "bought_eur": number(row.bought_eur),
                "sold_eur": number(row.sold_eur),
                **_valuation(row.end, "end"),
                "change_eur": change,
                "to_check": to_check if change else "missing_price_or_rate",
            }
        )
    for line in report.income:
        income = line.income
        writer.writerow(
            {
                "kind": INCOME_KINDS[income.type],
                "name": income.title,
                **envelope_cells(income.envelope),
                "isin": income.isin or "",
                "currency": income.currency,
                "date": income.pay_date.isoformat(),
                "fx_rate": plain_number(income.fx_rate),
                "gross_eur": number(line.gross_eur),
                "withheld_eur": number(line.withheld_eur),
                "credit_eur": number(line.deducted_eur),
                "to_check": "fx_rate" if lacks_rate(income) else "",
            }
        )
    for missing in report.missing:
        writer.writerow(
            {
                "kind": f"missing_{missing.kind}",
                "name": missing.name,
                "date": missing.day.isoformat(),
            }
        )
    for name in report.missing_details:
        writer.writerow({"kind": "missing_detail", "name": name})
    for name, amount in report.details.model_dump().items():
        if amount is not None:
            column = "to_check" if name == "partner" else "amount_eur"
            value = ("yes" if amount else "no") if name == "partner" else number(amount)
            writer.writerow({"kind": "detail", "name": name, column: value})
    provisional = "provisional_rate" if report.rules.has_provisional_rates else ""
    checks = {"savings_return": provisional, "debts_return": provisional}
    if report.lower:
        checks[f"{report.lower}_tax"] = "lower"
    for name, amount, rate in _steps(report):
        writer.writerow(
            {
                "kind": "step",
                "name": name,
                "amount_eur": "" if amount is None else number(amount),
                "rate": "" if rate is None else number(rate),
                "to_check": checks.get(name, ""),
            }
        )
    return buffer.getvalue()


def _steps(report: DutchReport) -> list[tuple[str, float | None, float | None]]:
    """(name, amount, rate applied), in the order of the page."""
    rules, notional, actual = report.rules, report.notional, report.actual
    notional_credit, notional_due = report.notional_due
    actual_credit, actual_due = report.actual_due
    return [
        ("investments", report.wealth.investments_eur, None),
        ("savings_return", notional.savings_return_eur, rules.savings_rate),
        ("assets_return", notional.assets_return_eur, rules.assets_rate),
        ("deductible_debts", notional.deductible_debts_eur, None),
        ("debts_return", -notional.debts_return_eur, rules.debts_rate),
        ("taxable_return", notional.taxable_return_eur, None),
        ("base", notional.base_eur, None),
        ("allowance", notional.allowance_eur, None),
        ("taxed_base", notional.taxed_base_eur, None),
        ("taxed_share", None, notional.share),
        ("notional_return", notional.income_eur, None),
        ("notional_tax", notional.tax_eur, rules.tax_rate),
        ("notional_foreign_credit", -notional_credit, None),
        ("notional_left_to_pay", notional_due, None),
        ("changes_in_value", actual.changes_eur, None),
        ("income", actual.income_eur, None),
        ("actual_return", actual.total_eur, None),
        ("actual_return_to_date" if report.is_in_progress else "actual_return_taxed",
         actual.taxed_eur, None),
        ("actual_tax", report.actual_tax_eur, rules.tax_rate),
        ("actual_foreign_credit", -actual_credit, None),
        ("actual_left_to_pay", actual_due, None),
        ("dutch_dividend_tax", -report.dutch_withheld_eur, None),
        ("uncredited_withholding", report.uncredited_eur, None),
    ]  # fmt: skip


def _valuation(value: Valuation | None, when: str) -> dict[str, str]:
    if value is None:
        return {}
    return {
        f"quantity_{when}": number(value.quantity),
        f"price_{when}": plain_number(value.price),
        f"price_date_{when}": value.price_day.isoformat() if value.price_day else "",
        f"fx_rate_{when}": plain_number(value.fx_rate),
        f"value_{when}_eur": number(value.value_eur),
    }
