"""The schedule of a Loan (GLOSSARY.md): what each monthly instalment repays (pure).

Exact fractions, rounded to the cent once per amount, as on the schedule of a bank: the capital
always ends at exactly zero. Interest counts one twelfth of the yearly rate for a month. A change
between two instalments counts by days for that month, whose instalment stays the same; the next
ones are worked out again.
"""

from calendar import monthrange
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from fractions import Fraction
from math import floor

CONSTANT_INSTALMENT = "constant_instalment"
CONSTANT_CAPITAL = "constant_capital"
INTEREST_ONLY = "interest_only"
REPAYMENT_TYPES = (CONSTANT_INSTALMENT, CONSTANT_CAPITAL, INTEREST_ONLY)

# What an early repayment changes. An interest-only Loan has no choice: its interest falls.
LOWER_INSTALMENT = "lower_instalment"
SHORTER_TERM = "shorter_term"
EFFECTS = (LOWER_INSTALMENT, SHORTER_TERM)

MAX_MONTHS = 600


@dataclass(frozen=True)
class RateChange:
    day: date
    rate_pct: float


@dataclass(frozen=True)
class EarlyRepayment:
    day: date
    amount: float
    effect: str  # one of EFFECTS


Change = RateChange | EarlyRepayment


@dataclass(frozen=True)
class LoanTerms:
    """What was typed about a Loan."""

    amount: float
    start: date
    months: int
    rate_pct: float  # yearly
    repayment_type: str
    changes: Sequence[Change] = ()


@dataclass(frozen=True)
class Line:
    """An instalment, or an early repayment."""

    day: date
    interest: float
    capital: float
    outstanding: float  # once paid
    is_early: bool = False

    @property
    def paid(self) -> float:
        return round(self.interest + self.capital, 2)


@dataclass(frozen=True)
class Problem:
    """A change that the Loan cannot have had."""

    change: Change
    kind: str  # "dates": not between its start and its end; "amount": more than what is left
    outstanding: float  # on that day
    end: date  # of the Loan, without this change


def schedule(terms: LoanTerms) -> list[Line]:
    """Every instalment and early repayment, in order. On one day, the instalment comes first."""
    balance = _cents(terms.amount)
    rate = _monthly(terms.rate_pct)
    left = terms.months
    part = _part(terms.repayment_type, balance, rate, left)
    waiting = sorted(terms.changes, key=_order)
    unsettled: list[_Applied] = []  # changes that the next instalments must follow
    lines: list[Line] = []
    previous, number = terms.start, 0

    while balance > 0 and left > 0:
        number += 1
        day = _months_later(terms.start, number)
        interest, since, is_settled = Fraction(0), previous, False
        while True:
            if not is_settled and not (waiting and waiting[0].day <= previous):
                part, left = _settle(terms.repayment_type, unsettled, balance, part, left)
                unsettled, is_settled = [], True
            if not (waiting and waiting[0].day < day):
                break
            change = waiting.pop(0)
            # One dated before the start counts from the start.
            on = max(change.day, previous)
            interest += balance * rate * Fraction((on - since).days, (day - previous).days)
            since, repaid = on, 0
            if isinstance(change, RateChange):
                rate = _monthly(change.rate_pct)
            else:
                repaid = min(_cents(change.amount), balance)
                balance -= repaid
                lines.append(Line(on, 0.0, repaid / 100, balance / 100, is_early=True))
            unsettled.append(_Applied(change, rate, repaid))
        interest += balance * rate * Fraction((day - since).days, (day - previous).days)
        due = _rounded(interest)
        if balance == 0 and due == 0:
            break  # repaid on the day of the instalment before
        if left == 1:
            capital = balance
        elif terms.repayment_type == CONSTANT_INSTALMENT:
            capital = min(max(part - due, 0), balance)
        else:
            capital = min(part, balance)
        balance -= capital
        left -= 1
        lines.append(Line(day, due / 100, capital / 100, balance / 100))
        previous = day
    return lines


def outstanding_on(terms: LoanTerms, lines: Iterable[Line], day: date) -> float:
    """The Outstanding capital at the end of a day; zero before the Loan starts."""
    left = terms.amount if day >= terms.start else 0.0
    for line in lines:
        if line.day > day:
            break
        left = line.outstanding
    return left


def first_problem(terms: LoanTerms) -> Problem | None:
    """The first change, by date, that the ones before it make impossible."""
    changes = sorted(terms.changes, key=_order)
    for index, change in enumerate(changes):
        before = replace(terms, changes=changes[:index])
        lines = schedule(before)
        left = outstanding_on(before, lines, change.day)
        if not terms.start < change.day < lines[-1].day:
            return Problem(change, "dates", left, lines[-1].day)
        if isinstance(change, EarlyRepayment) and _cents(change.amount) > _cents(left):
            return Problem(change, "amount", left, lines[-1].day)
    return None


@dataclass(frozen=True)
class _Applied:
    change: Change
    rate: Fraction  # in force after it
    repaid: int


def _settle(
    kind: str, applied: list[_Applied], balance: int, part: int, left: int
) -> tuple[int, int]:
    """The monthly part and the number of instalments left once these changes are followed, one
    after the other."""
    if kind == INTEREST_ONLY:
        return part, left
    then = balance + sum(one.repaid for one in applied)  # before all of them
    for one in applied:
        then -= one.repaid
        if then == 0 or left == 0:
            break
        if isinstance(one.change, RateChange):
            if kind == CONSTANT_INSTALMENT:
                part = _part(kind, then, one.rate, left)
        elif one.change.effect == LOWER_INSTALMENT:
            part = _part(kind, then, one.rate, left)
        else:
            left = _instalments_needed(kind, then, one.rate, part, left)
    return part, left


def _part(kind: str, balance: int, rate: Fraction, left: int) -> int:
    """What is the same every month, in cents: the instalment, or the capital in it."""
    if kind == INTEREST_ONLY:
        return 0
    if kind == CONSTANT_CAPITAL or rate == 0:
        return _rounded(Fraction(balance, left))
    return _rounded(balance * rate / (1 - (1 + rate) ** -left))


def _instalments_needed(kind: str, balance: int, rate: Fraction, part: int, left: int) -> int:
    """How many repay the balance with that monthly part, at most `left`."""
    for count in range(1, left):
        balance -= part - (_rounded(balance * rate) if kind == CONSTANT_INSTALMENT else 0)
        if balance <= 0:
            return count
    return left


def _order(change: Change) -> tuple[date, bool]:
    return change.day, isinstance(change, EarlyRepayment)


def _months_later(start: date, months: int) -> date:
    """The same day of the month, or the last one of a shorter month."""
    years, month = divmod(start.month - 1 + months, 12)
    year = start.year + years
    return date(year, month + 1, min(start.day, monthrange(year, month + 1)[1]))


def _monthly(rate_pct: float) -> Fraction:
    return Fraction(repr(rate_pct)) / 1200


def _cents(amount: float) -> int:
    return _rounded(Fraction(repr(amount)) * 100)


def _rounded(value: Fraction) -> int:
    """Half a cent goes up."""
    return floor(value + Fraction(1, 2))
