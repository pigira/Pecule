"""What the rules of every Tax country share."""

from dataclasses import dataclass

from app.i18n import N_

FRANCE = "fr"
NETHERLANDS = "nl"
TAX_COUNTRIES = {FRANCE: N_("France"), NETHERLANDS: N_("Pays-Bas")}


@dataclass(frozen=True)
class Source:
    subject: str  # what it was used for
    name: str
    url: str
