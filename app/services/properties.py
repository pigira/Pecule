"""Properties ("biens"): what each one cost, with its Acquisition costs and its Works, and how its
Loans pay for it. Apart from the portfolio: nothing here is read by its figures."""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.i18n import N_, name_key, t
from app.models import (
    ACQUISITION,
    NOTARY,
    NOTARY_LOAN,
    NOTARY_PURCHASE,
    WORKS,
    Loan,
    Property,
    PropertyCost,
    WozValue,
)
from app.schemas import PropertyCostForm, PropertyForm, WozValueForm
from app.services.errors import FormError
from app.services.loans import LoanFigures, PropertyLoans, loans_of

# To read Properties with every row they hold, in a few queries.
WITH_ALL_ROWS = (
    selectinload(Property.costs),
    selectinload(Property.woz_values),
    selectinload(Property.loans).selectinload(Loan.changes),
    selectinload(Property.loans).selectinload(Loan.interests),
)

# Labels of models.PROPERTY_USES and COST_CATEGORIES, in the order the forms offer them.
USE_LABELS = {
    "main_home": N_("Résidence principale"),
    "second_home": N_("Résidence secondaire"),
    "rental": N_("Location"),
}
CATEGORY_LABELS = {
    ACQUISITION: {
        "estate_agent": N_("Agent immobilier (makelaar)"),
        "financial_adviser": N_("Conseiller financier"),
        NOTARY_LOAN: N_("Notaire : acte de prêt"),
        NOTARY_PURCHASE: N_("Notaire : acte d'achat"),
        NOTARY: N_("Notaire (à préciser)"),
        "transfer_tax": N_("Taxe d'achat"),
        "valuation": N_("Expertise"),
        "guarantee": N_("Garantie"),
        "other": N_("Autre"),
    },
    WORKS: {
        "kitchen": N_("Cuisine"),
        "bathroom": N_("Salle de bains"),
        "heating_insulation": N_("Chauffage et isolation"),
        "electricity_plumbing": N_("Électricité et plomberie"),
        "roof_facade": N_("Toiture et façade"),
        "floors_walls": N_("Sols et murs"),
        "outdoor": N_("Extérieur"),
        "other": N_("Autre"),
    },
}


@dataclass(frozen=True)
class CostBreakdown:
    """The Total cost and what it is made of, in EUR."""

    price_eur: float
    acquisition_eur: float
    works_eur: float

    @property
    def total_eur(self) -> float:
        return self.price_eur + self.acquisition_eur + self.works_eur

    def share(self, share_pct: float) -> "CostBreakdown":
        """The same for an Ownership share."""
        ratio = share_pct / 100
        return CostBreakdown(
            self.price_eur * ratio, self.acquisition_eur * ratio, self.works_eur * ratio
        )


@dataclass(frozen=True)
class PropertyView:
    """A Property as the page shows it."""

    property: Property
    acquisition: list[PropertyCost]
    works: list[PropertyCost]
    loans: PropertyLoans | None  # None without any Loan

    @property
    def whole(self) -> CostBreakdown:
        return CostBreakdown(
            self.property.price_eur,
            sum(cost.amount_eur for cost in self.acquisition),
            sum(cost.amount_eur for cost in self.works),
        )

    @property
    def owned(self) -> CostBreakdown | None:
        """The part of the owner of the app; None when it is the whole Property."""
        share_pct = self.property.share_pct
        return None if share_pct == 100 else self.whole.share(share_pct)

    @property
    def owned_loans(self) -> LoanFigures | None:
        """As `owned`; None without any Loan too."""
        share_pct = self.property.share_pct
        return None if share_pct == 100 or not self.loans else self.loans.whole.share(share_pct)


def out_of_pocket(cost: CostBreakdown, loans: LoanFigures) -> float:
    """What the owner has paid without borrowing it, interest apart. Negative when more is still
    owed than the Property cost."""
    return cost.total_eur - loans.borrowed_eur + loans.repaid_eur


def all_properties(session: Session, today: date) -> list[PropertyView]:
    """By name."""
    found = session.scalars(
        select(Property).options(
            *WITH_ALL_ROWS,
        )
    )
    return [
        PropertyView(
            row,
            [cost for cost in row.costs if cost.kind == ACQUISITION],
            [cost for cost in row.costs if cost.kind == WORKS],
            loans_of(row, today),
        )
        for row in sorted(found, key=lambda row: name_key(row.name))
    ]


def create_property(session: Session, form: PropertyForm) -> Property:
    """Names are unique."""
    _check_name_is_free(session, form.name)
    created = new_property(form)
    session.add(created)
    session.commit()
    return created


def update_property(session: Session, stored: Property, form: PropertyForm) -> None:
    _check_name_is_free(session, form.name, own_id=stored.id)
    _apply(stored, form)
    session.commit()


def delete_property(session: Session, stored: Property) -> None:
    """With its Acquisition costs, its Works and its Loans."""
    session.delete(stored)
    session.commit()


def create_cost(session: Session, stored: Property, form: PropertyCostForm) -> PropertyCost:
    created = new_cost(stored, form)
    session.commit()
    return created


def update_cost(session: Session, stored: PropertyCost, form: PropertyCostForm) -> None:
    _apply(stored, form)
    session.commit()


def delete_cost(session: Session, stored: PropertyCost) -> None:
    session.delete(stored)
    session.commit()


def create_woz_value(session: Session, stored: Property, form: WozValueForm) -> WozValue:
    """One per year."""
    _check_year_is_free(stored, form.year)
    created = new_woz_value(stored, form)
    session.commit()
    return created


def update_woz_value(session: Session, stored: WozValue, form: WozValueForm) -> None:
    _check_year_is_free(stored.property, form.year, own=stored)
    _apply(stored, form)
    session.commit()


def delete_woz_value(session: Session, stored: WozValue) -> None:
    session.delete(stored)
    session.commit()


def new_property(form: PropertyForm) -> Property:
    """Not saved."""
    created = Property()
    _apply(created, form)
    return created


def new_cost(parent: Property, form: PropertyCostForm) -> PropertyCost:
    """Added to its Property, not saved."""
    created = PropertyCost()
    _apply(created, form)
    parent.costs.append(created)
    return created


def new_woz_value(parent: Property, form: WozValueForm) -> WozValue:
    """Added to its Property, not saved."""
    created = WozValue()
    _apply(created, form)
    parent.woz_values.append(created)
    return created


def _check_year_is_free(parent: Property, year: int, own: WozValue | None = None) -> None:
    if any(row.year == year and row is not own for row in parent.woz_values):
        raise FormError("year", t("Il y a déjà un montant pour cette année"))


def _apply(
    row: Property | PropertyCost | WozValue, form: PropertyForm | PropertyCostForm | WozValueForm
) -> None:
    """The fields of a form have the names of the columns."""
    for name in type(form).model_fields:
        setattr(row, name, getattr(form, name))


def _check_name_is_free(session: Session, name: str, own_id: int | None = None) -> None:
    other = session.scalar(select(Property).where(Property.name == name))
    if other is not None and other.id != own_id:
        raise FormError("name", t("Un bien porte déjà ce nom"))
