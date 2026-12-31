"""The CSV of a Dutch Tax report: everything the page shows. The same in both languages."""

import csv
import io

from app.services.csv_file import plain_number
from app.services.dutch_home import (
    HomeOnlyReport,
    HomePart,
    HomeYear,
    LoanYear,
    RefundPart,
    SavingPart,
)
from app.services.dutch_report import DutchReport, IncomeRow, Valuation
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
    # Of the main home, whose `amount_eur` is for the whole Property.
    "property",
    "declared_eur",  # what the owner declares; with a tax partner, both together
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
                "credit_eur": number(line.credit_eur),
                "to_check": _income_check(report, line),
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
    _write_details(writer, report)
    provisional = "provisional_rate" if report.rules.has_provisional_rates else ""
    checks = {"savings_return": provisional, "debts_return": provisional}
    kept_tax = "old_notional_tax" if report.kept_method == "old" else "notional_tax"
    if report.kept_method:
        checks[kept_tax] = "kept_method"
    if report.lower:
        checks[kept_tax if report.lower == "notional" else "actual_tax"] = "lower"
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
    if report.home and report.saving and report.refund:  # all three, or none
        _write_homes(writer, report.home)
        _write_saving(writer, report.saving)
        _write_refund(writer, report.refund)
    return buffer.getvalue()


def _income_check(report: DutchReport, row: IncomeRow) -> str:
    if lacks_rate(row.income):
        return "fx_rate"
    return "no_treaty_table" if report.is_without_treaty_table(row) else ""


def home_csv(report: HomeOnlyReport) -> str:
    """The same columns, for a year with the main home only."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, CSV_COLUMNS, restval="", lineterminator="\n")
    writer.writeheader()
    for name in report.missing_details:
        writer.writerow({"kind": "missing_detail", "name": name})
    _write_details(writer, report)
    _write_homes(writer, report.home)
    _write_saving(writer, report.saving)
    _write_refund(writer, report.refund)
    return buffer.getvalue()


def _write_details(writer: csv.DictWriter, report: DutchReport | HomeOnlyReport) -> None:
    for name, amount in report.details.model_dump().items():
        if amount is None:
            continue
        if name in ("partner", "contested"):
            column, value = "to_check", "yes" if amount else "no"
        elif name.endswith("_scheme"):
            column, value = "rate", number(amount / 100)
        else:
            column, value = "amount_eur", number(amount)
        writer.writerow({"kind": "detail", "name": name, column: value})


def _write_homes(writer: csv.DictWriter, part: HomePart) -> None:
    """Per main home: what it is made of, then each step of its Home balance ("home_step")."""
    for home in part.homes:
        for row in _home_rows(home):
            writer.writerow({"property": home.property.name, **row})


def _write_saving(writer: csv.DictWriter, saving: SavingPart) -> None:
    """The estimate of the tax saved, or why there is none. Nothing without a main home. `rate` is
    the part of the Home balance that the owner declares."""
    if not saving.home.homes:
        return
    for name in saving.obstacles:
        writer.writerow({"kind": "saving_not_estimated", "name": name})
    if saving.obstacles:
        return
    for income in saving.incomes:
        writer.writerow(
            {
                "kind": "saving_income",
                "name": income.person,
                "amount_eur": number(income.taxable_eur),
                "to_check": "estimate" if income.is_estimated else "annual_statement",
            }
        )
    if saving.owner_saving_eur is not None:
        amount = number(saving.owner_saving_eur)
        writer.writerow({"kind": "saving_step", "name": "owner_share", "amount_eur": amount})
    comparison = saving.comparison
    if comparison is None:
        return
    for name, split in (
        ("all_owner", comparison.all_owner),
        ("all_partner", comparison.all_partner),
        ("best", comparison.best),
    ):
        to_check = ""
        if name == "best" and comparison.makes_no_difference:
            to_check = "no_real_difference"
        elif name == "best" and comparison.is_tied:
            to_check = "tied"
        writer.writerow(
            {
                "kind": "saving_split",
                "name": name,
                "amount_eur": number(split.saving_eur),
                "rate": number(split.owner_pct / 100),
                "to_check": to_check,
            }
        )


def _write_refund(writer: csv.DictWriter, refund: RefundPart) -> None:
    """The check of the Provisional refund ("refund_step"), or why there is none. What the letters
    say is among the typed details."""
    for name in refund.obstacles:
        writer.writerow({"kind": "refund_not_comparable", "name": name})
    if refund.verdict is None:
        return
    for name, amount in (
        ("letters_home_balance", refund.letters_balance_eur),
        ("computed_home_balance", refund.computed_balance_eur),
        ("difference", refund.difference_eur),
    ):
        if amount is not None:
            to_check = refund.verdict if name == "difference" else ""
            writer.writerow(
                {
                    "kind": "refund_step",
                    "name": name,
                    "amount_eur": number(amount),
                    "to_check": to_check,
                }
            )


def _start_check(home: HomeYear) -> str:
    """`moved_in_later`: what was paid before that day may not be deductible."""
    if home.is_start_assumed:
        return "purchase_date"
    return "moved_in_later" if home.moved_in_later else ""


def _loan_check(home: HomeYear, one: LoanYear) -> str:
    if not one.is_deductible:
        return "not_deductible"
    if home.is_before_home:
        return "before_main_home"
    return "typed" if one.is_typed else "schedule"


def _home_rows(home: HomeYear) -> list[dict[str, str]]:
    valuation_day = f"{home.woz_year}-01-01"
    rows = []
    if home.woz:
        amount = number(home.woz.amount_eur)
        rows.append({"kind": "home_woz_value", "date": valuation_day, "amount_eur": amount})
    elif home.lacks_woz:
        rows.append({"kind": "missing_woz_value", "date": valuation_day})
    rows.append(
        {
            "kind": "home_since",
            "date": home.start.isoformat(),
            "to_check": _start_check(home),
        }
    )
    for one in home.loans:
        rows.append(
            {
                "kind": "home_loan_interest",
                "name": one.loan.name,
                "amount_eur": number(one.interest_eur),
                "to_check": _loan_check(home, one),
            }
        )
    deducted = "before_main_home" if home.is_before_home else "deducted"
    checks = {cost.id: deducted for cost in home.deducted_costs}
    checks |= {cost.id: "no_deductible_loan" for cost in home.costs_without_loan}
    checks |= {cost.id: "unspecified" for cost in home.unspecified_notary}
    checks |= {cost.id: "to_check" for cost in home.other_costs}
    for cost in home.costs:
        rows.append(
            {
                "kind": "home_cost",
                "name": cost.category,
                "date": cost.cost_date.isoformat(),
                "amount_eur": number(cost.amount_eur),
                "to_check": checks.get(cost.id, "not_deductible"),
            }
        )
    whole, declared = home.whole, home.declared
    for name, amount, own in (
        ("notional_amount", whole.notional_eur, declared.notional_eur),
        ("loan_interest", -whole.interest_eur, -declared.interest_eur),
        ("deductible_costs", -whole.costs_eur, -declared.costs_eur),
        ("home_balance", whole.balance_eur, declared.balance_eur),
        (
            "small_debt_deduction",
            -whole.small_debt_deduction_eur,
            -declared.small_debt_deduction_eur,
        ),
        ("to_declare", whole.declared_eur, declared.declared_eur),
    ):
        rows.append(
            {
                "kind": "home_step",
                "name": name,
                "amount_eur": "" if amount is None else number(amount),
                "declared_eur": "" if own is None else number(own),
            }
        )
    return rows


_Step = tuple[str, float | None, float | None]  # (name, amount, rate applied)


def _steps(report: DutchReport) -> list[_Step]:
    """In the order of the page. After the steps of each method, those of the one that is kept."""
    credit, due = report.notional_due
    has_actual = not report.has_old_method_only
    return [
        ("investments", report.wealth.investments_eur, None),
        *(_new_steps(report) if has_actual else []),
        *_old_steps(report),
        ("notional_foreign_credit", -credit, None),
        ("notional_left_to_pay", due, None),
        *(_actual_steps(report) if has_actual else []),
        ("dutch_dividend_tax", -report.dutch_withheld_eur, None),
        ("uncredited_withholding", report.uncredited_eur, None),
    ]


def _new_steps(report: DutchReport) -> list[_Step]:
    rules, notional = report.rules, report.notional
    taxed: _Step = ("taxed_share", None, notional.share)
    if notional.rate is not None:
        taxed = ("return_rate", None, notional.rate)
    return [
        ("savings_return", notional.savings_return_eur, rules.savings_rate),
        ("assets_return", notional.assets_return_eur, rules.assets_rate),
        ("deductible_debts", notional.deductible_debts_eur, None),
        ("debts_return", -notional.debts_return_eur, rules.debts_rate),
        ("taxable_return", notional.taxable_return_eur, None),
        ("base", notional.base_eur, None),
        ("allowance", notional.allowance_eur, None),
        ("taxed_base", notional.taxed_base_eur, None),
        taxed,
        ("notional_return", notional.income_eur, None),
        ("notional_tax", notional.tax_eur, rules.tax_rate),
    ]


def _old_steps(report: DutchReport) -> list[_Step]:
    """The brackets are those of one person, the rest is for both partners."""
    old = report.old
    if old is None:
        return []
    return [
        ("old_base", old.base_eur, None),
        ("old_allowance", old.allowance_eur, None),
        ("old_taxed_base", old.taxed_base_eur, None),
        ("old_base_per_person", old.base_per_person_eur, None),
        *((f"old_bracket_{n}", s.amount_eur, s.rate) for n, s in enumerate(old.steps, start=1)),
        ("old_return_per_person", old.income_per_person_eur, None),
        ("old_notional_return", old.income_eur, None),
        ("old_notional_tax", old.tax_eur, report.rules.tax_rate),
    ]


def _actual_steps(report: DutchReport) -> list[_Step]:
    actual = report.actual
    credit, due = report.actual_due
    taxed = "actual_return_to_date" if report.is_in_progress else "actual_return_taxed"
    return [
        ("changes_in_value", actual.changes_eur, None),
        ("income", actual.income_eur, None),
        ("actual_return", actual.total_eur, None),
        (taxed, actual.taxed_eur, None),
        ("actual_tax", report.actual_tax_eur, report.rules.tax_rate),
        ("actual_foreign_credit", -credit, None),
        ("actual_left_to_pay", due, None),
    ]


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
