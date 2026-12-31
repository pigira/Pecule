"""The CSV of a French Tax report: every row behind its amounts. The same in both languages."""

import csv
import io
from collections.abc import Iterator
from typing import Any

from app.models import REINVESTED, Envelope
from app.services.csv_file import plain_number
from app.services.french_scale import ScaleComparison
from app.services.tax_data import COMPENSATION
from app.services.tax_report import FrenchReport, foreign_box

CSV_COLUMNS = [
    "kind",
    "date",
    "envelope",
    "envelope_country",
    "isin",
    "name",
    "box",
    "currency",
    "fx_rate",
    "gross_eur",
    "withheld_eur",
    "net_eur",
    "credit_eur",
    "credit_box",
    "net_box",
    "quantity",
    "amount_eur",
    "held_after",
    "average_price_eur",
    "acquisition_cost_eur",
    "taxable_gain_eur",
    "realized_pl_fifo_eur",
    "sale_id",
    "to_check",
]
SCALE_COLUMNS = ["holding_allowance_pct"]  # only when the Progressive scale is compared
INCOME_KINDS = {
    "dividende": "dividend",
    REINVESTED: "reinvested_dividend",
    "interet": "interest",
    COMPENSATION: "compensation",
}


def report_csv(report: FrenchReport) -> str:
    """The detail: one row per Income, per Sale, per typed amount and per Envelope held
    abroad. The rows "average_purchase", "average_split" and "average_sale" that follow a Sale
    (same `sale_id`) are what its average price is made of; a Fee in units counts in it without a
    row. A Carried-forward loss has four rows ("carried_loss…"), with its year in `date`. The
    same in both languages, like the exports."""
    buffer = io.StringIO()
    columns = CSV_COLUMNS + (SCALE_COLUMNS if report.scale else [])
    writer = csv.DictWriter(buffer, columns, restval="", lineterminator="\n")
    writer.writeheader()
    for row in report.income:
        income = row.income
        writer.writerow(
            {
                "kind": INCOME_KINDS[income.type],
                "date": income.pay_date.isoformat(),
                **envelope_cells(income.envelope),
                "isin": income.isin or "",
                "name": income.title,
                "box": row.box.code if row.box else "",
                "currency": income.currency,
                "fx_rate": plain_number(income.fx_rate),
                "gross_eur": number(row.gross_eur),
                "withheld_eur": number(row.withheld_eur),
                "net_eur": number(row.net_eur),
                "credit_eur": number(row.credit_eur),
                "credit_box": row.credit_box.code if row.credit_box else "",
                "net_box": row.net_box.code if row.net_box else "",
                "to_check": "asset_type" if row.is_type_unknown else "",
            }
        )
    for row in report.sales:
        sale, result = row.sale, row.result
        shared = {
            **envelope_cells(sale.envelope),
            "isin": sale.asset.isin,
            "name": sale.asset.name,
            "sale_id": sale.id,
        }
        writer.writerow(
            {
                **shared,
                "kind": "sale",
                "date": sale.trade_date.isoformat(),
                "box": report.sales_box.code,
                "currency": sale.asset.currency,
                "fx_rate": plain_number(sale.fx_rate),
                "quantity": number(result.quantity),
                "amount_eur": number(result.proceeds_eur),
                "held_after": number(result.steps[-1].held),
                "average_price_eur": number(result.average_eur),
                "acquisition_cost_eur": number(result.cost_eur),
                "taxable_gain_eur": number(result.gain_eur),
                "realized_pl_fifo_eur": number(row.realized_pl_eur),
            }
        )
        for step in result.steps[:-1]:
            writer.writerow(
                {
                    **shared,
                    "kind": f"average_{step.kind}",
                    "date": step.day.isoformat(),
                    "quantity": number(step.quantity),
                    "amount_eur": number(step.amount_eur),
                    "held_after": number(step.held),
                    "average_price_eur": number(step.average_eur),
                }
            )
    for loss in report.carried_losses:
        for kind, amount in (
            ("carried_loss", loss.amount_eur),
            ("carried_loss_used_before", loss.used_before_eur),
            ("carried_loss_used", loss.used_eur),
            ("carried_loss_left", loss.left_eur),
        ):
            writer.writerow(
                {
                    "kind": kind,
                    "date": loss.year,
                    "amount_eur": number(amount),
                    "name": "typed_amount" if loss.is_typed else "",
                    "to_check": "computed" if report.has_computed_losses else "",
                }
            )
    if report.gains.prior_used_eur:
        writer.writerow(
            {
                "kind": "prior_losses_used",
                "box": report.sales_box.code,
                "taxable_gain_eur": number(-report.gains.prior_used_eur),
            }
        )
    if report.already_paid_eur is not None:
        writer.writerow({"kind": "tax_already_paid", "amount_eur": number(report.already_paid_eur)})
    for envelope in report.foreign_envelopes:
        box = report.rules.boxes[foreign_box(envelope)]
        writer.writerow({"kind": "foreign_envelope", "box": box.code, **envelope_cells(envelope)})
    if report.scale:
        writer.writerows(_scale_rows(report.scale))
    return buffer.getvalue()


def _scale_rows(scale: ScaleComparison) -> Iterator[dict[str, Any]]:
    """The household as it was typed, the shares sold at a gain by purchase, then each step of the
    estimate at the Progressive scale, and both totals."""
    household = scale.household
    yield {"kind": "household_income", "amount_eur": number(household.income_eur)}
    yield {
        "kind": "household_parts",
        "name": "couple" if household.is_couple else "single",
        "quantity": number(household.parts),
    }
    for one in scale.slices:
        sale = one.row.sale
        yield {
            "kind": "holding_period",
            "date": one.bought_on.isoformat(),
            **envelope_cells(sale.envelope),
            "isin": sale.asset.isin,
            "name": sale.asset.name,
            "sale_id": sale.id,
            "quantity": number(one.quantity),
            "taxable_gain_eur": number(one.gain_eur),
            "holding_allowance_pct": number(one.rate * 100),
        }
    for name in scale.unknown_funds:
        yield {"kind": "holding_period_unknown", "name": name, "to_check": "share_of_shares"}
    for kind, amount in (
        ("scale_holding_allowance", scale.holding_allowance_eur),
        ("scale_dividend_allowance", scale.dividend_allowance_eur),
        ("scale_deducted_social", scale.deducted_social_eur),
        ("scale_deducted_social_next_year", scale.social_to_deduct_next_year_eur),
        ("scale_taxable_income", scale.income_with_eur),
        ("scale_income_tax_with", scale.tax_with_eur),
        ("scale_income_tax_without", scale.tax_without_eur),
        ("scale_social", scale.social_eur),
        ("scale_credit", scale.credit_eur),
        ("scale_tax", scale.tax_eur),
        ("flat_tax", scale.flat_eur),
    ):
        yield {"kind": kind, "amount_eur": number(amount)}


def envelope_cells(envelope: Envelope) -> dict[str, str]:
    return {"envelope": envelope.name, "envelope_country": envelope.country or ""}


def number(value: float) -> str:
    """Without the residues of the floats: 187.00000000000003."""
    return plain_number(round(value, 6))
