"""What a Tax report computes: pure functions, no I/O, no database.

The Taxable gain is computed beside FIFO, never instead of it (docs/adr/0003). The rates and
the boxes of a return are in tax_rules.py.
"""

from collections.abc import Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date

from app.calc import QUANTITY_TOLERANCE, Split, UnitFee, safe_ratio

HALF_A_CENT = 0.005  # below, an amount in EUR is shown as zero
YEARS_TO_USE_A_LOSS = 10  # after its own


@dataclass(frozen=True)
class Purchase:
    quantity: float
    cost_eur: float  # fees included


@dataclass(frozen=True)
class Disposal:
    quantity: float
    proceeds_eur: float  # net of the fees


@dataclass(frozen=True)
class PoolMovement:
    """A purchase or a Sale of one security, or a Share split or a Fee in units of one of its
    listings, among those that share one average price."""

    key: Hashable  # how the caller recognises it
    day: date
    content: Purchase | Disposal | Split | UnitFee
    # A split recorded on a listing is that of its own shares, not of those bought on another.
    listing: Hashable = None


PURCHASE, SALE, SPLIT = "purchase", "sale", "split"
_KINDS = {Purchase: PURCHASE, Disposal: SALE, Split: SPLIT}
_SAME_DAY_ORDER = (Split, Purchase, UnitFee, Disposal)


@dataclass(frozen=True)
class PoolStep:
    """One movement, and what it left. A Fee in units has no step of its own: only what the next
    one leaves shows it."""

    key: Hashable
    day: date
    kind: str  # PURCHASE, SALE or SPLIT
    # Of a split: the shares it added, negative when it groups them.
    quantity: float
    amount_eur: float  # cost of a purchase, net proceeds of a Sale; 0 for a split
    held: float
    average_eur: float


@dataclass(frozen=True)
class PurchasePart:
    """What is left of a purchase, or what a Sale took from it."""

    day: date
    quantity: float
    listing: Hashable


@dataclass(frozen=True)
class TaxableSale:
    quantity: float
    average_eur: float  # weighted average acquisition price, per share
    cost_eur: float
    proceeds_eur: float
    steps: list[PoolStep]  # from the first purchase to this Sale included
    # Which shares left, for their holding period only: first in, first out, even though the gain
    # follows the average price.
    consumed: tuple[PurchasePart, ...] = ()

    @property
    def gain_eur(self) -> float:
        return self.proceeds_eur - self.cost_eur


def taxable_sales(history: Sequence[PoolMovement]) -> dict[Hashable, TaxableSale]:
    """The Sales of `history` at the weighted average acquisition price, by key. A Sale leaves
    the average as it was; a Share split divides it and a Fee in units raises it, the cost being
    unchanged. As for FIFO, splits, purchases then fees count before the Sales of the same day,
    other ties follow the order given, only what was held counts as sold, and a fee that would
    leave nothing takes nothing."""
    held_on: dict[Hashable, float] = {}  # by listing
    held = cost_eur = 0.0  # over all of them
    bought: list[PurchasePart] = []  # what is left of each purchase, the oldest first
    steps: list[PoolStep] = []
    sales: dict[Hashable, TaxableSale] = {}
    for movement in sorted(history, key=_rank):
        content = movement.content
        average_eur = safe_ratio(cost_eur, held)
        if isinstance(content, Purchase):
            quantity, amount_eur = content.quantity, content.cost_eur
            held += quantity
            cost_eur += amount_eur
            held_on[movement.listing] = held_on.get(movement.listing, 0.0) + quantity
            bought.append(PurchasePart(movement.day, quantity, movement.listing))
            average_eur = safe_ratio(cost_eur, held)
        elif isinstance(content, Split | UnitFee):
            on_listing, amount_eur = held_on.get(movement.listing, 0.0), 0.0
            if isinstance(content, Split):
                quantity = on_listing * (content.ratio - 1)
            elif on_listing - content.quantity > QUANTITY_TOLERANCE:
                quantity = -content.quantity
            else:
                quantity = 0.0
            if not quantity:
                continue
            bought = _resized(bought, movement.listing, quantity)
            held += quantity
            held_on[movement.listing] += quantity
            average_eur = safe_ratio(cost_eur, held)
            if isinstance(content, UnitFee):
                continue
        else:
            quantity = min(content.quantity, held)
            is_oversold = content.quantity - held > QUANTITY_TOLERANCE
            share = safe_ratio(quantity, content.quantity) if is_oversold else 1.0
            amount_eur = content.proceeds_eur * share
            consumed, bought = _take_oldest(bought, quantity)
            held -= quantity
            held_on[movement.listing] = max(held_on.get(movement.listing, 0.0) - quantity, 0.0)
            if held <= QUANTITY_TOLERANCE:  # a float residue is not a share
                held = 0.0
                held_on.clear()
                bought = []
            cost_eur = held * average_eur
        kind = _KINDS[type(content)]
        steps.append(
            PoolStep(movement.key, movement.day, kind, quantity, amount_eur, held, average_eur)
        )
        if kind == SALE:
            sales[movement.key] = TaxableSale(
                quantity, average_eur, quantity * average_eur, amount_eur, list(steps), consumed
            )
    return sales


def _resized(bought: list[PurchasePart], listing: Hashable, change: float) -> list[PurchasePart]:
    """After a Share split or a Fee in units, which changes alike the purchases of its listing. A
    Sale of one listing may have taken shares bought on the other: when what is left on this one
    cannot bear the change, all the purchases share it."""
    concerned = [part for part in bought if part.listing == listing]
    if not concerned or sum(part.quantity for part in concerned) + change <= QUANTITY_TOLERANCE:
        concerned = bought
    before = sum(part.quantity for part in concerned)
    ratio = (before + change) / before
    return [
        replace(part, quantity=part.quantity * ratio) if part in concerned else part
        for part in bought
    ]


def _take_oldest(
    bought: list[PurchasePart], quantity: float
) -> tuple[tuple[PurchasePart, ...], list[PurchasePart]]:
    """The purchases that `quantity` consumes, and what is left of them all."""
    taken, left = [], []
    for part in bought:
        used = min(part.quantity, quantity)
        quantity -= used
        if used > QUANTITY_TOLERANCE:
            taken.append(replace(part, quantity=used))
        if part.quantity - used > QUANTITY_TOLERANCE:
            left.append(replace(part, quantity=part.quantity - used))
    return tuple(taken), left


def _rank(movement: PoolMovement) -> tuple[date, int]:
    return movement.day, _SAME_DAY_ORDER.index(type(movement.content))


@dataclass(frozen=True)
class NetGains:
    taxable_eur: float
    prior_used_eur: float  # of the losses of the years before
    loss_eur: float  # of the year, to carry forward (positive)

    @property
    def net_eur(self) -> float:
        """Of the Sales of the year, before the losses of the years before."""
        return self.taxable_eur + self.prior_used_eur - self.loss_eur


def offset_losses(gains_eur: Iterable[float], prior_losses_eur: float) -> NetGains:
    """The losses of the year are taken off its gains first, then those of the years before.
    A net amount below half a cent is a float residue: neither a gain nor a loss."""
    net = sum(gains_eur, 0.0)
    if abs(net) < HALF_A_CENT:
        net = 0.0
    used = min(max(net, 0.0), prior_losses_eur)
    return NetGains(max(net, 0.0) - used, used, max(-net, 0.0))


@dataclass(frozen=True)
class CarriedLoss:
    """A net loss of an earlier year in the report of a later one, or an amount that the owner
    typed, which stands for every loss that came before."""

    year: int  # of the loss; that for which the amount was typed
    is_typed: bool
    amount_eur: float
    used_before_eur: float = 0.0  # by the gains of the years in between
    used_eur: float = 0.0  # by those of the year of the report

    @property
    def available_eur(self) -> float:
        """At the start of the year of the report."""
        return self.amount_eur - self.used_before_eur

    @property
    def left_eur(self) -> float:
        return self.available_eur - self.used_eur

    @property
    def last_year(self) -> int:
        """The last one it can serve. The latest loss in a typed amount is of the year before."""
        return self.year + YEARS_TO_USE_A_LOSS - self.is_typed


def carried_losses(
    nets_eur: Mapping[int, float], typed_eur: Mapping[int, float], year: int
) -> list[CarriedLoss]:
    """What `year` may use of the losses before it, the oldest first, and what it does use.

    `nets_eur`: by year, the Sales together; `typed_eur`: the amounts available at the start of a
    year, which replace what was worked out until then."""
    losses: list[CarriedLoss] = []
    for current in sorted(one for one in nets_eur if one <= year):
        if current in typed_eur:
            amount = typed_eur[current]
            losses = [CarriedLoss(current, True, amount)] if amount else []
        losses = [_a_year_later(loss) for loss in losses if loss.last_year >= current]
        gains = offset_losses([nets_eur[current]], available(losses))
        to_use = gains.prior_used_eur
        for index, loss in enumerate(losses):
            used = min(loss.available_eur, to_use)
            losses[index] = replace(loss, used_eur=used)
            to_use -= used
        if gains.loss_eur and current < year:
            losses.append(CarriedLoss(current, False, gains.loss_eur))
    return losses


def _a_year_later(loss: CarriedLoss) -> CarriedLoss:
    # Less than half a cent left is a float residue: all of it was used.
    is_over = loss.left_eur < HALF_A_CENT
    used = loss.amount_eur if is_over else loss.used_before_eur + loss.used_eur
    return replace(loss, used_before_eur=used, used_eur=0.0)


def available(losses: Iterable[CarriedLoss]) -> float:
    return sum(loss.available_eur for loss in losses)


def credit_for_foreign_tax(
    gross_eur: float, withheld_eur: float, *, treaty_rate: float | None, own_rate: float = 1.0
) -> float:
    """The part of the tax withheld abroad that lowers the tax of the Tax country: no more than
    the treaty allows, nor than its own tax on the same income (`own_rate`), where it has one.
    None: no treaty rate is known. Negative for a cancellation, which takes back a credit counted
    before."""
    if treaty_rate is None or gross_eur * withheld_eur <= 0:
        return 0.0
    sign = 1 if gross_eur > 0 else -1
    return sign * min(abs(withheld_eur), abs(gross_eur) * min(treaty_rate, own_rate))
