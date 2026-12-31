"""The Dutch rules on wealth (box 3) of each year."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from app.i18n import N_
from app.tax_rules.base import Source


@dataclass(frozen=True)
class OldMethod:
    """The Notional return of 2020 to 2022 by brackets of wealth, whatever it is made of."""

    # (wealth above the allowance up to which it applies, rate), per person.
    brackets: tuple[tuple[float, float], ...]
    top_rate: float  # above the last bracket


@dataclass(frozen=True)
class DutchRules:
    """Box 3 of one year: a tax on the wealth held on 1 January. The rates and the amounts are
    those of one person."""

    savings_rate: float
    assets_rate: float  # investments and all other assets
    debts_rate: float
    tax_rate: float
    allowance_eur: float
    debt_threshold_eur: float
    # The most a country may withhold on dividends, by the start of the ISIN. A country that is
    # not there gives no credit. None: the table of that year was not found.
    treaty_rates: Mapping[str, float] | None
    dividend_tax_rate: float  # what a Dutch company withholds, an advance payment
    # The rates of savings and debts are only final after the end of the year.
    has_provisional_rates: bool
    sources: tuple[Source, ...]
    old_method: OldMethod | None = None  # the lower of both methods is the one that counts
    # Whether the new method and the Actual return depend on what became of the assessment.
    depends_on_contest: bool = False
    # How the official examples of the year round. The return on the debts: up, or to the nearest.
    rounds_debts_up: bool = True
    # The base is taxed at the return on the wealth, as a rate; later, the return is taxed for the
    # share of the wealth above the allowance.
    applies_rate_to_base: bool = False
    percent_decimals: int | None = 2  # of that rate, or of that share; None: not cut
    # The last day to declare the Actual return on its own form. None: no such form.
    actual_form_deadline: date | None = None
    counts_own_use: bool = False  # of a second home, in the Actual return


# "Verdragsstaten IB – Ingezetenen", January 2026: what is withheld on dividends "over brutobedrag
# verrekenbaar". For Thailand, the treaty in force, not the new one.
_DUTCH_TREATIES_2026 = {
    0.15: "AD AL AM AR AT AU AW BA BB BD BE BG BR BY CA CH CL CO CW CY DE DK DZ EE EG ES FI FR GE "
    "GR HR HU ID IE IL IQ IS IT JO KG KR KZ LI LK LT LU LV MD ME MK MT MX MY NG NO NZ PA PH PL RO "
    "RS SE SG SI SX UA UG US UZ VN XK ZM",
    0.10: "AE AZ BH CN CZ ET GB GH HK IN JP KW PT QA SA SK TW VE ZA",
    0.08: "OM",
    0.20: "PK SR TH TN TR ZW",
    0.25: "MA",
}
DUTCH_TREATY_RATES_2026 = {
    country: rate for rate, codes in _DUTCH_TREATIES_2026.items() for country in codes.split()
}

# The same table of January 2025. What differs from the one of 2026.
DUTCH_TREATY_RATES_2025 = DUTCH_TREATY_RATES_2026 | {"IN": 0.15}
# Of January 2024. Tajikistan still had the treaty of the Soviet Union. The one of Andorra is
# announced there for 2024, but only applies from 1 January 2025, as the next editions say.
DUTCH_TREATY_RATES_2024 = {
    country: rate for country, rate in DUTCH_TREATY_RATES_2025.items() if country != "AD"
} | {"TJ": 0.15}

_BOX3 = "https://www.belastingdienst.nl/wps/wcm/connect/nl/box-3/content"
_FISIN_2026 = "https://www.belastingdienst.nl/wps/wcm/connect/fisin/fisin2026"

_ALLOWANCE_SOURCE = Source(
    N_("Part exonérée"), "Heffingsvrij vermogen", f"{_BOX3}/heffingsvrij-vermogen"
)
# The Actual return is worked out in the same way for every year. The Dutch dividend tax is there
# because it is deducted from the tax on both returns.
_ACTUAL_RETURN_SOURCES = (
    Source(
        N_("Ce que compte le rendement réel"),
        "Wat is mijn werkelijk rendement?",
        f"{_BOX3}/wat-is-mijn-werkelijk-rendement",
    ),
    Source(
        N_("Exemples de rendement réel"),
        "Rekenvoorbeelden werkelijk rendement",
        f"{_BOX3}/rekenvoorbeelden-berekening-werkelijk-rendement",
    ),
    Source(
        N_("Achats, ventes, frais et retenues à la source"),
        "Formulier Opgaaf werkelijk rendement",
        "https://fiscaaldienstverleners.belastingdienst.nl/actueel/vraag-en-antwoord/"
        "formulier-opgaaf-werkelijk-rendement/",
    ),
    Source(
        N_("Impôt néerlandais sur les dividendes : 15 %"),
        "Dividendbelasting als u dividend uitkeert",
        "https://www.belastingdienst.nl/wps/wcm/connect/bldcontentnl/belastingdienst/zakelijk/"
        "winst/dividendbelasting/als_u_dividend_uitkeert/als_u_dividend_uitkeert",
    ),
)

NETHERLANDS_2026 = DutchRules(
    savings_rate=0.0128,
    assets_rate=0.06,
    debts_rate=0.027,
    tax_rate=0.36,
    allowance_eur=59_357,
    debt_threshold_eur=3_800,
    treaty_rates=DUTCH_TREATY_RATES_2026,
    dividend_tax_rate=0.15,
    has_provisional_rates=True,
    counts_own_use=True,
    sources=(
        Source(
            N_("Taux, seuils et calcul du rendement fictif"),
            "Berekening box 3-inkomen 2026",
            f"{_BOX3}/berekening-box-3-inkomen-2026",
        ),
        _ALLOWANCE_SOURCE,
        *_ACTUAL_RETURN_SOURCES,
        Source(
            N_("Biens à déclarer et cours du 1er janvier"),
            "Bezittingen en schulden (box 3)",
            f"{_FISIN_2026}/bezittingen_en_schulden_box_3_",
        ),
        Source(
            N_("Retenues à la source : taux des conventions"),
            "Verdragsstaten IB 2026",
            "https://download.belastingdienst.nl/belastingdienst/docs/"
            "verdragsstaten_ib_ingezetenen_ib4001z61fd.pdf",
        ),
    ),
)


# ---- the Netherlands, 2020 to 2025 -------------------------------------------------------

_ORDERS = "https://zoek.officielebekendmakingen.nl"
_TREATIES = "https://download.belastingdienst.nl/belastingdienst/docs/verdragsstaten_ib_ingezetenen"


def _past_dutch_sources(year: int, *more_sources: Source) -> tuple[Source, ...]:
    return (
        Source(
            N_("Taux du rendement fictif, année par année"),
            "Box 3-inkomen met het fictief rendement",
            f"{_BOX3}/berekening-box-3-inkomen-fictief-rendement",
        ),
        *more_sources,
        _ALLOWANCE_SOURCE,
        *_ACTUAL_RETURN_SOURCES,
        Source(
            N_("Qui peut déclarer son rendement réel, et jusqu'à quand"),
            "Veelgestelde vragen Opgaaf werkelijk rendement",
            f"{_BOX3}/veelgestelde-vragen-opgaaf-werkelijk-rendement",
        ),
        Source(
            N_("Biens à déclarer et cours du 1er janvier"),
            f"Bezittingen en schulden (box 3) {year}",
            f"https://www.belastingdienst.nl/wps/wcm/connect/fisin/fisin{year}/"
            "bezittingen_en_schulden_box_3_",
        ),
    )


def _example_source(year: int) -> Source:
    return Source(
        N_("Taux, seuils et calcul du rendement fictif"),
        f"Berekening box 3-inkomen {year}",
        f"{_BOX3}/berekening-box-3-inkomen-{year}",
    )


def _final_rates_source(order: str) -> Source:
    number = order.removeprefix("stcrt-").replace("-", ", ")
    return Source(
        N_("Taux définitifs de l'épargne et des dettes"),
        f"Staatscourant {number}",
        f"{_ORDERS}/{order}.html",
    )


def _treaties_source(year: int, edition: str) -> Source:
    return Source(
        N_("Retenues à la source : taux des conventions"),
        f"Verdragsstaten IB {year}",
        f"{_TREATIES}_{edition}.pdf",
    )


_OLD_METHOD_SOURCES = (
    Source(
        N_("Ancienne méthode du rendement fictif"),
        "Oude methode box 3-inkomen",
        f"{_BOX3}/oude-berekening-box-3-inkomen",
    ),
    Source(
        N_("Nouvelle méthode, et qui y a droit"),
        "Besluit rechtsherstel box 3",
        f"{_ORDERS}/stcrt-2022-17063.html",
    ),
)

NETHERLANDS_2020 = DutchRules(
    savings_rate=0.0004,
    assets_rate=0.0528,
    debts_rate=0.0274,
    tax_rate=0.3,
    allowance_eur=30_846,
    debt_threshold_eur=3_100,
    treaty_rates=None,
    dividend_tax_rate=0.15,
    has_provisional_rates=False,
    sources=_past_dutch_sources(2020, *_OLD_METHOD_SOURCES),
    old_method=OldMethod(((72_797, 0.01789), (1_005_572, 0.04185)), top_rate=0.0528),
    depends_on_contest=True,
    # No page with examples for this year: the decree is the only source, and does not cut the rate.
    applies_rate_to_base=True,
    percent_decimals=None,
    actual_form_deadline=date(2025, 12, 31),
)
NETHERLANDS_2021 = DutchRules(
    savings_rate=0.0001,
    assets_rate=0.0569,
    debts_rate=0.0246,
    tax_rate=0.31,
    allowance_eur=50_000,
    debt_threshold_eur=3_200,
    treaty_rates=None,
    dividend_tax_rate=0.15,
    has_provisional_rates=False,
    sources=_past_dutch_sources(2021, _example_source(2021), *_OLD_METHOD_SOURCES),
    old_method=OldMethod(((50_000, 0.01898), (950_000, 0.04501)), top_rate=0.0569),
    applies_rate_to_base=True,
    actual_form_deadline=date(2026, 12, 31),
)
NETHERLANDS_2022 = DutchRules(
    savings_rate=0.0,
    assets_rate=0.0553,
    debts_rate=0.0228,
    tax_rate=0.31,
    allowance_eur=50_650,
    debt_threshold_eur=3_200,
    treaty_rates=None,
    dividend_tax_rate=0.15,
    has_provisional_rates=False,
    sources=_past_dutch_sources(2022, _example_source(2022), *_OLD_METHOD_SOURCES),
    old_method=OldMethod(((50_650, 0.01818), (962_350, 0.04366)), top_rate=0.0553),
    rounds_debts_up=False,
    actual_form_deadline=date(2027, 12, 31),
)
NETHERLANDS_2023 = DutchRules(
    savings_rate=0.0092,
    assets_rate=0.0617,
    debts_rate=0.0246,
    tax_rate=0.32,
    allowance_eur=57_000,
    # The page "fisin2023" still says 3,200: the order of 27 December 2022 made it 3,400.
    debt_threshold_eur=3_400,
    treaty_rates=None,
    dividend_tax_rate=0.15,
    has_provisional_rates=False,
    sources=_past_dutch_sources(
        2023,
        _example_source(2023),
        _final_rates_source("stcrt-2024-12218"),
        Source(
            N_("Seuil des dettes"),
            "Bijstellingsregeling directe belastingen 2023",
            f"{_ORDERS}/stcrt-2022-32674.html",
        ),
    ),
    rounds_debts_up=False,
    actual_form_deadline=date(2028, 12, 31),
)
NETHERLANDS_2024 = DutchRules(
    savings_rate=0.0144,
    assets_rate=0.0604,
    debts_rate=0.0261,
    tax_rate=0.36,
    allowance_eur=57_000,
    debt_threshold_eur=3_700,
    treaty_rates=DUTCH_TREATY_RATES_2024,
    dividend_tax_rate=0.15,
    has_provisional_rates=False,
    sources=_past_dutch_sources(
        2024,
        _example_source(2024),
        _final_rates_source("stcrt-2025-8295"),
        _treaties_source(2024, "ib4001z42fd"),
    ),
    rounds_debts_up=False,
    percent_decimals=3,
    actual_form_deadline=date(2029, 12, 31),
)
NETHERLANDS_2025 = DutchRules(
    savings_rate=0.0137,
    assets_rate=0.0588,
    debts_rate=0.027,
    tax_rate=0.36,
    allowance_eur=57_684,
    debt_threshold_eur=3_800,
    treaty_rates=DUTCH_TREATY_RATES_2025,
    dividend_tax_rate=0.15,
    has_provisional_rates=False,
    sources=_past_dutch_sources(
        2025,
        _example_source(2025),
        _final_rates_source("stcrt-2026-3708"),
        _treaties_source(2025, "ib4001z51fd"),
    ),
    rounds_debts_up=False,
)
