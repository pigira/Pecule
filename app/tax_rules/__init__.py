"""The tax rules, per Tax country and per year, each with its sources (docs/adr/0003): one module
per country, and one for the Dutch main home. The rest of the app imports them from here.

A year without rules has no Tax report: those of another year are never applied to it. To add
one, read its sources again, write them down in DECISIONS.md, then add it to `RULES`.
"""

from app.tax_rules.base import FRANCE, NETHERLANDS, TAX_COUNTRIES, Source
from app.tax_rules.dutch_home import HOME_RULES, REFUND_CHANGE_URL, HomeRules, IncomeTaxRules
from app.tax_rules.france import (
    CREDIT_ABROAD,
    CREDIT_BASE_ABROAD,
    CREDIT_IN_FRANCE,
    FOREIGN_ENVELOPES,
    FOREIGN_INSURANCE,
    FRANCE_2020,
    FRANCE_2021,
    FRANCE_2022,
    FRANCE_2023,
    FRANCE_2024,
    FRANCE_2025,
    GAIN,
    INTEREST,
    LOSS,
    OTHER_DISTRIBUTIONS,
    SHARE_DIVIDENDS,
    Box,
    FrenchRules,
    ProgressiveScale,
)
from app.tax_rules.netherlands import (
    NETHERLANDS_2020,
    NETHERLANDS_2021,
    NETHERLANDS_2022,
    NETHERLANDS_2023,
    NETHERLANDS_2024,
    NETHERLANDS_2025,
    NETHERLANDS_2026,
    DutchRules,
)

__all__ = [
    "Box",
    "CREDIT_ABROAD",
    "CREDIT_BASE_ABROAD",
    "CREDIT_IN_FRANCE",
    "DutchRules",
    "FOREIGN_ENVELOPES",
    "FOREIGN_INSURANCE",
    "FRANCE",
    "FrenchRules",
    "GAIN",
    "HOME_RULES",
    "HomeRules",
    "INTEREST",
    "IncomeTaxRules",
    "LOSS",
    "NETHERLANDS",
    "NETHERLANDS_2026",
    "OTHER_DISTRIBUTIONS",
    "ProgressiveScale",
    "REFUND_CHANGE_URL",
    "RULES",
    "Rules",
    "SHARE_DIVIDENDS",
    "Source",
    "TAX_COUNTRIES",
    "rules_of",
    "years_with_rules",
]

Rules = FrenchRules | DutchRules | HomeRules

# In the Netherlands, `HomeRules` alone: only the main home is worked out for that year.
RULES: dict[tuple[str, int], Rules] = {
    (FRANCE, 2020): FRANCE_2020,
    (FRANCE, 2021): FRANCE_2021,
    (FRANCE, 2022): FRANCE_2022,
    (FRANCE, 2023): FRANCE_2023,
    (FRANCE, 2024): FRANCE_2024,
    (FRANCE, 2025): FRANCE_2025,
    (NETHERLANDS, 2020): NETHERLANDS_2020,
    (NETHERLANDS, 2021): NETHERLANDS_2021,
    (NETHERLANDS, 2022): NETHERLANDS_2022,
    (NETHERLANDS, 2023): NETHERLANDS_2023,
    (NETHERLANDS, 2024): NETHERLANDS_2024,
    (NETHERLANDS, 2025): NETHERLANDS_2025,
    (NETHERLANDS, 2026): NETHERLANDS_2026,
    (NETHERLANDS, 2027): HOME_RULES[2027],
}


def rules_of(country: str, year: int) -> Rules | None:
    return RULES.get((country, year))


def years_with_rules(country: str) -> list[int]:
    return sorted(year for code, year in RULES if code == country)
