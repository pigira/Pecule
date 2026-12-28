"""What a Tax report computes: pure functions, no I/O, no database.

The Taxable gain is computed beside FIFO, never instead of it (docs/adr/0003). The rates and
the boxes of a return are in tax_rules.py.
"""

from collections.abc import Hashable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date

from app.calc import QUANTITY_TOLERANCE, Split, UnitFee, safe_ratio

HALF_A_CENT = 0.005  # below, an amount in EUR is shown as zero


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

    @property
    def kind(self) -> str:
        return _KINDS[type(self.content)]


PURCHASE, SALE, SPLIT, FEE = "purchase", "sale", "split", "fee"
# In the order of a day.
_KINDS = {Split: SPLIT, Purchase: PURCHASE, UnitFee: FEE, Disposal: SALE}


@dataclass(frozen=True)
class PoolStep:
    """One movement, and what it left."""

    key: Hashable
    day: date
    kind: str  # PURCHASE, SALE, SPLIT or FEE
    # Of a split: the shares it added, negative when it groups them. Of a fee: negative.
    quantity: float
    amount_eur: float  # cost of a purchase, net proceeds of a Sale; 0 for the others
    held: float
    average_eur: float


@dataclass(frozen=True)
class TaxableSale:
    quantity: float
    average_eur: float  # weighted average acquisition price, per share
    cost_eur: float
    proceeds_eur: float
    steps: list[PoolStep]  # from the first purchase to this Sale included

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
    in_a_day = list(_KINDS.values())
    steps: list[PoolStep] = []
    sales: dict[Hashable, TaxableSale] = {}
    for movement in sorted(history, key=lambda m: (m.day, in_a_day.index(m.kind))):
        content = movement.content
        average_eur = safe_ratio(cost_eur, held)
        if isinstance(content, Purchase):
            quantity, amount_eur = content.quantity, content.cost_eur
            held += quantity
            cost_eur += amount_eur
            held_on[movement.listing] = held_on.get(movement.listing, 0.0) + quantity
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
            held += quantity
            held_on[movement.listing] += quantity
            average_eur = safe_ratio(cost_eur, held)
        else:
            quantity = min(content.quantity, held)
            is_oversold = content.quantity - held > QUANTITY_TOLERANCE
            share = safe_ratio(quantity, content.quantity) if is_oversold else 1.0
            amount_eur = content.proceeds_eur * share
            held -= quantity
            held_on[movement.listing] = max(held_on.get(movement.listing, 0.0) - quantity, 0.0)
            if held <= QUANTITY_TOLERANCE:  # a float residue is not a share
                held = 0.0
                held_on.clear()
            cost_eur = held * average_eur
        steps.append(
            PoolStep(
                movement.key,
                movement.day,
                movement.kind,
                quantity,
                amount_eur,
                held,
                average_eur,
            )
        )
        if movement.kind == SALE:
            sales[movement.key] = TaxableSale(
                quantity, average_eur, quantity * average_eur, amount_eur, list(steps)
            )
    return sales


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
