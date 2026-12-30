"""The Loans of a Property ("prêts"): what was typed about them, and what their schedule says
today. What is due is taken as paid: actual payments are not tracked."""

from bisect import bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import loans
from app.formatting import format_date, format_money
from app.i18n import N_, t
from app.loans import EarlyRepayment, Line, LoanTerms, RateChange
from app.models import RATE_CHANGE, Loan, LoanChange, LoanInterest, Property
from app.schemas import LoanChangeForm, LoanForm, LoanInterestForm
from app.services.errors import FormError

# In the order the form offers them, with the Dutch name: that of the contract.
REPAYMENT_LABELS = {
    loans.CONSTANT_INSTALMENT: N_("Mensualités constantes"),
    loans.CONSTANT_CAPITAL: N_("Capital constant"),
    loans.INTEREST_ONLY: N_("In fine"),
}
DUTCH_NAMES = {
    loans.CONSTANT_INSTALMENT: "annuïteit",
    loans.CONSTANT_CAPITAL: "lineair",
    loans.INTEREST_ONLY: "aflossingsvrij",
}
REPAYMENT_NOTES = {
    loans.CONSTANT_INSTALMENT: N_(
        "Le même montant chaque mois : la part d'intérêts baisse, "
        "la part de capital remboursé augmente."
    ),
    loans.CONSTANT_CAPITAL: N_(
        "La même part de capital chaque mois : les intérêts baissent, donc l'échéance aussi."
    ),
    loans.INTEREST_ONLY: N_(
        "Seulement des intérêts chaque mois : tout le capital est remboursé à la fin."
    ),
}
EFFECT_LABELS = {
    loans.LOWER_INSTALMENT: N_("Des échéances plus basses"),
    loans.SHORTER_TERM: N_("Une durée plus courte"),
}


@dataclass(frozen=True)
class LoanFigures:
    """In EUR, today."""

    borrowed_eur: float
    outstanding_eur: float
    interest_eur: float  # paid so far
    next_eur: float  # the next instalment of each Loan

    @property
    def repaid_eur(self) -> float:
        return self.borrowed_eur - self.outstanding_eur

    def share(self, share_pct: float) -> "LoanFigures":
        """The same for an Ownership share."""
        ratio = share_pct / 100
        return LoanFigures(
            self.borrowed_eur * ratio,
            self.outstanding_eur * ratio,
            self.interest_eur * ratio,
            self.next_eur * ratio,
        )


@dataclass(frozen=True)
class LoanView:
    """A Loan as the page shows it."""

    loan: Loan
    lines: list[Line]  # the whole schedule
    today: date

    @property
    def next_line(self) -> Line | None:
        """The next instalment; None once the Loan is repaid."""
        return next((row for row in self.lines if row.day > self.today and not row.is_early), None)

    @property
    def end(self) -> date:
        return self.lines[-1].day

    @property
    def rate_pct(self) -> float:
        """The one in force today."""
        rates = [
            change.rate_pct
            for change in self.loan.changes
            if change.kind == RATE_CHANGE and change.change_date <= self.today
        ]
        return rates[-1] if rates else self.loan.rate_pct

    @property
    def figures(self) -> LoanFigures:
        return LoanFigures(
            self.loan.amount_eur,
            loans.outstanding_on(terms_of(self.loan), self.lines, self.today),
            sum(row.interest for row in self.lines if row.day <= self.today),
            self.next_line.paid if self.next_line else 0.0,
        )


@dataclass(frozen=True)
class PropertyLoans:
    """All the Loans of a Property."""

    views: list[LoanView]
    today: date

    @property
    def whole(self) -> LoanFigures:
        each = [view.figures for view in self.views]
        return LoanFigures(
            sum(one.borrowed_eur for one in each),
            sum(one.outstanding_eur for one in each),
            sum(one.interest_eur for one in each),
            sum(one.next_eur for one in each),
        )

    @property
    def next_days(self) -> list[date]:
        """Those of the next instalments, without repetition."""
        return sorted({view.next_line.day for view in self.views if view.next_line})

    @property
    def start(self) -> date:
        return min(view.loan.start_date for view in self.views)

    @property
    def end(self) -> date:
        return max(view.end for view in self.views)

    def outstanding_on(self, days: Iterable[date]) -> list[tuple[date, float]]:
        """The Outstanding capital of all the Loans at the end of each day."""
        steps = []
        for view in self.views:
            by_day = {view.loan.start_date: view.loan.amount_eur}
            by_day |= {row.day: row.outstanding for row in view.lines}  # the last one of a day
            steps.append((list(by_day), list(by_day.values())))
        found = []
        for day in days:
            places = [(bisect_right(dates, day), amounts) for dates, amounts in steps]
            found.append((day, sum(amounts[place - 1] for place, amounts in places if place)))
        return found

    @property
    def chart(self) -> dict[str, object]:
        """For `loanChart` in app.js. Days are UTC timestamps, in milliseconds."""
        days = {view.loan.start_date for view in self.views}
        days |= {row.day for view in self.views for row in view.lines}
        if self.start <= self.today <= self.end:
            days.add(self.today)
        return {
            "points": [
                [_timestamp(day), round(amount, 2)]
                for day, amount in self.outstanding_on(sorted(days))
            ],
            "today": _timestamp(self.today),
        }

    @property
    def yearly(self) -> list[tuple[date, float]]:
        """What the chart shows, in figures: at the start, at the end of each year and at the
        end."""
        years = range(self.start.year, self.end.year + 1)
        year_ends = {date(year, 12, 31) for year in years if date(year, 12, 31) < self.end}
        return self.outstanding_on(sorted({self.start, *year_ends, self.end}))


def loans_of(stored: Property, today: date) -> PropertyLoans | None:
    """None without any Loan."""
    if not stored.loans:
        return None
    return PropertyLoans(
        [LoanView(loan, loans.schedule(terms_of(loan)), today) for loan in stored.loans], today
    )


def _timestamp(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp()) * 1000


# ---- what was typed, for app/loans.py ----------------------------------------------


def terms_of(
    loan: Loan | LoanForm, changes: Sequence[LoanChange | LoanChangeForm] | None = None
) -> LoanTerms:
    """`changes`: instead of those recorded."""
    rows = loan.changes if changes is None else changes
    return LoanTerms(
        loan.amount_eur,
        loan.start_date,
        loan.months,
        loan.rate_pct,
        loan.repayment_type,
        [_change(row) for row in rows],
    )


def _change(row: LoanChange | LoanChangeForm) -> loans.Change:
    if row.kind == RATE_CHANGE:
        return RateChange(row.change_date, row.rate_pct)
    return EarlyRepayment(row.change_date, row.amount_eur, row.effect)


def check_changes(
    loan: Loan | LoanForm,
    others: Sequence[LoanChange | LoanChangeForm],
    own: LoanChangeForm | None = None,
) -> None:
    """Raises FormError when the Loan cannot have had these changes. `own`: the one being typed,
    whose fields are named; "form" is about another one."""
    if (
        own is not None
        and own.kind == RATE_CHANGE
        and any(row.kind == RATE_CHANGE and row.change_date == own.change_date for row in others)
    ):
        raise FormError("change_date", t("Un changement de taux existe déjà à cette date"))
    terms = terms_of(loan, [*others, own] if own else others)  # `own` last: see below
    problem = loans.first_problem(terms)
    if problem is None:
        return
    if own is None or problem.change is not terms.changes[-1]:
        texts = {
            RateChange: N_("Le changement de taux du {date} ne serait plus possible"),
            EarlyRepayment: N_("Le remboursement anticipé du {date} ne serait plus possible"),
        }
        date_text = format_date(problem.change.day)
        raise FormError("form", t(texts[type(problem.change)], date=date_text))
    if problem.kind == "dates":
        raise FormError(
            "change_date",
            t(
                "Entre le début du prêt ({start}) et sa fin ({end}), non compris",
                start=format_date(terms.start),
                end=format_date(problem.end),
            ),
        )
    raise FormError(
        "amount_eur",
        t(
            "Dépasse le capital restant dû à cette date ({amount})",
            amount=format_money(problem.outstanding),
        ),
    )


# ---- writing -----------------------------------------------------------------------


def create_loan(session: Session, parent: Property, form: LoanForm) -> Loan:
    """Names are unique within a Property."""
    _check_name_is_free(session, parent, form.name)
    created = new_loan(parent, form)
    session.commit()
    return created


def update_loan(session: Session, stored: Loan, form: LoanForm) -> None:
    """Refused when a recorded change, or the interest of a year, would no longer be possible."""
    _check_name_is_free(session, stored.property, form.name, own_id=stored.id)
    check_changes(form, stored.changes)
    first = min((row.year for row in stored.interests), default=None)
    if first is not None and first < form.start_date.year:
        text = N_("Des intérêts sont enregistrés pour {year} : le prêt ne peut pas commencer après")
        raise FormError("start_date", t(text, year=first))
    _apply(stored, form)
    session.commit()


def delete_loan(session: Session, stored: Loan) -> None:
    """With its changes."""
    session.delete(stored)
    session.commit()


def create_change(session: Session, loan: Loan, form: LoanChangeForm) -> LoanChange:
    check_changes(loan, loan.changes, form)
    created = new_change(loan, form)
    session.commit()
    return created


def update_change(session: Session, stored: LoanChange, form: LoanChangeForm) -> None:
    others = [row for row in stored.loan.changes if row is not stored]
    check_changes(stored.loan, others, form)
    _apply(stored, form)
    session.commit()


def delete_change(session: Session, stored: LoanChange) -> None:
    """Refused when a later one would no longer be possible: that one is to be deleted first."""
    check_changes(stored.loan, [row for row in stored.loan.changes if row is not stored])
    session.delete(stored)
    session.commit()


def create_interest(session: Session, loan: Loan, form: LoanInterestForm) -> LoanInterest:
    """One per year, from the year the Loan starts."""
    check_interest(loan, loan.interests, form)
    created = new_interest(loan, form)
    session.commit()
    return created


def update_interest(session: Session, stored: LoanInterest, form: LoanInterestForm) -> None:
    others = [row for row in stored.loan.interests if row is not stored]
    check_interest(stored.loan, others, form)
    _apply(stored, form)
    session.commit()


def delete_interest(session: Session, stored: LoanInterest) -> None:
    session.delete(stored)
    session.commit()


def check_interest(
    loan: Loan | LoanForm,
    others: Iterable[LoanInterest | LoanInterestForm],
    own: LoanInterestForm,
) -> None:
    """Raises FormError."""
    if own.year < loan.start_date.year:
        raise FormError("year", t("Ce prêt ne commence qu'en {year}", year=loan.start_date.year))
    if any(row.year == own.year for row in others):
        raise FormError("year", t("Il y a déjà un montant pour cette année"))


def new_loan(parent: Property, form: LoanForm) -> Loan:
    """Added to its Property, not saved."""
    created = Loan()
    _apply(created, form)
    parent.loans.append(created)
    return created


def new_change(loan: Loan, form: LoanChangeForm) -> LoanChange:
    """Added to its Loan, not saved."""
    created = LoanChange()
    _apply(created, form)
    loan.changes.append(created)
    return created


def new_interest(loan: Loan, form: LoanInterestForm) -> LoanInterest:
    """Added to its Loan, not saved."""
    created = LoanInterest()
    _apply(created, form)
    loan.interests.append(created)
    return created


def _apply(
    row: Loan | LoanChange | LoanInterest, form: LoanForm | LoanChangeForm | LoanInterestForm
) -> None:
    """The fields of a form have the names of the columns."""
    for name in type(form).model_fields:
        setattr(row, name, getattr(form, name))


def _check_name_is_free(
    session: Session, parent: Property, name: str, own_id: int | None = None
) -> None:
    other = session.scalar(select(Loan).where(Loan.property_id == parent.id, Loan.name == name))
    if other is not None and other.id != own_id:
        raise FormError("name", t("Un prêt de ce bien porte déjà ce nom"))
