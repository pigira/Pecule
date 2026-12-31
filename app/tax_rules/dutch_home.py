"""The Dutch rules on the main home (box 1) of each year, and those of the income tax that its Home
balance lowers."""

from dataclasses import dataclass

from app.i18n import N_
from app.tax_rules.base import Source


@dataclass(frozen=True)
class IncomeTaxRules:
    """The tax on the income from work and the main home (box 1) in one year, below the state
    pension age. The first rate includes the national insurance contributions."""

    brackets: tuple[tuple[float, float], ...]  # (income up to which it applies, rate)
    top_rate: float  # above the last bracket
    # What the interest and costs of a home give back in the top bracket, by law ("tariefs-
    # aanpassing"): it brings their rate down to that of the bracket below.
    deduction_cut: float
    general_credit_eur: float
    general_credit_fall: tuple[float, float]  # (rate, income above which it applies)
    # The labour credit: (rate, work income above which it applies, highest total so far).
    labour_credit: tuple[tuple[float, float, float], ...]
    labour_credit_fall: tuple[float, float]
    expat_limit_eur: float  # the gross amount above which the expat scheme gives nothing more

    @property
    def top_from_eur(self) -> float:
        return self.brackets[-1][0]


@dataclass(frozen=True)
class HomeRules:
    """The main home (box 1) in one year."""

    # (WOZ value up to which it applies, rate on the whole value), then above the threshold.
    brackets: tuple[tuple[float, float], ...]
    threshold_amount_eur: float
    rate_above: float  # on what exceeds the threshold
    small_debt_rate: float  # the part of a positive Home balance that is deducted
    income_tax: IncomeTaxRules  # only to estimate what the Home balance saves
    sources: tuple[Source, ...]

    @property
    def threshold_eur(self) -> float:
        return self.brackets[-1][0]


_HOME = "https://www.belastingdienst.nl/wps/wcm/connect/nl/koopwoning/content"
_REFUND = "https://www.belastingdienst.nl/wps/wcm/connect/nl/voorlopige-aanslag/content"
REFUND_CHANGE_URL = f"{_REFUND}/hoe-kan-ik-mijn-voorlopige-aanslag-wijzigen"
_INCOME_TAX = (
    "https://www.belastingdienst.nl/wps/wcm/connect/bldcontentnl/belastingdienst/prive/"
    "inkomstenbelasting/heffingskortingen_boxen_tarieven"
)
_EXPATS = (
    "https://www.rijksoverheid.nl/themas/werk/inkomstenbelasting/"
    "belastingvoordeel-buitenlandse-werknemers"
)
_LOW_BRACKETS = ((12_500, 0.0), (25_000, 0.001), (50_000, 0.002), (75_000, 0.0025))


def _home_sources(year: int, adjustment: str, brackets: str, limit: str) -> tuple[Source, ...]:
    """`adjustment`: the order that sets the amounts of the year. `brackets`: the page of the rates
    of box 1. `limit`: the one of the limit of the expat scheme."""
    return (
        Source(
            N_("Logement : montant forfaitaire et petite dette"),
            "Eigenwoningforfait",
            f"{_HOME}/hoe-werkt-eigenwoningforfait",
        ),
        Source(
            N_("Logement : montants de l'année"),
            f"Bijstellingsregeling directe belastingen {year}",
            f"https://zoek.officielebekendmakingen.nl/{adjustment}",
        ),
        Source(
            N_("Logement : date d'évaluation, prêts et intérêts"),
            f"Eigen woning {year}",
            f"https://www.belastingdienst.nl/wps/wcm/connect/fisin/fisin{year}/"
            "eigen_woning_en_restschuld_vroegere",
        ),
        Source(
            N_("Logement : année d'achat"),
            "Deel van het jaar eigen woning",
            "https://www.belastingdienst.nl/wps/wcm/connect/bldcontentnl/belastingdienst/prive/"
            "woning/eigenwoningforfait/deel_van_het_jaar_eigen_woning/"
            "deel_van_het_jaar_eigen_woning",
        ),
        Source(
            N_("Logement : frais déductibles"),
            "Eigen woning - welke kosten mag ik aftrekken?",
            f"{_HOME}/eigen-woning-aftrekbare-kosten",
        ),
        Source(
            N_("Logement : répartition entre partenaires"),
            f"Fiscaal partnerschap {year}",
            f"https://www.belastingdienst.nl/wps/wcm/connect/fisin/fisin{year}/"
            "fiscaal_partnerschap",
        ),
        Source(
            N_("Avance d'impôt : renouvellement chaque année"),
            "Voorlopige aanslag aanvragen",
            f"{_REFUND}/moet-ik-ieder-jaar-opnieuw-een-maandelijkse-voorlopige-aanslag-aanvragen",
        ),
        Source(
            N_("Avance d'impôt : changement après le 15 octobre"),
            "Nieuwe voorlopige aanslag wijzigen",
            f"{_REFUND}/wijzig-nieuwe-voorlopige-aanslag-als-wijziging-oude-voorlopige-aanslag-"
            "niet-is-verwerkt",
        ),
        Source(N_("Économie d'impôt : tranches et taux"), f"Tarieven box 1 {year}", brackets),
        Source(
            N_("Économie d'impôt : limite du taux de la déduction"),
            "Tariefsaanpassing eigen woning",
            f"{_HOME}/tariefsaanpassing-eigen-woning",
        ),
        Source(
            N_("Économie d'impôt : crédits d'impôt et calcul de la limite"),
            "Wet inkomstenbelasting 2001",
            "https://wetten.overheid.nl/BWBR0011353/",
        ),
        Source(
            N_("Économie d'impôt : crédit d'impôt général"),
            f"Tabel algemene heffingskorting {year}",
            f"{_INCOME_TAX}/heffingskortingen/algemene_heffingskorting/"
            f"tabel-algemene-heffingskorting-{year}",
        ),
        Source(
            N_("Économie d'impôt : régime des expatriés"),
            "Expatregeling",
            _EXPATS,
        ),
        Source(
            N_("Économie d'impôt : plafond du régime des expatriés"),
            f"Bezoldigingsmaximum WNT {year}",
            limit,
        ),
    )


HOME_RULES: dict[int, HomeRules] = {
    2026: HomeRules(
        brackets=(*_LOW_BRACKETS, (1_350_000, 0.0035)),
        threshold_amount_eur=4_725,
        rate_above=0.0235,
        small_debt_rate=0.71867,
        income_tax=IncomeTaxRules(
            brackets=((38_883, 0.3575), (78_426, 0.3756)),
            top_rate=0.495,
            deduction_cut=0.1194,
            general_credit_eur=3_115,
            general_credit_fall=(0.06398, 29_736),
            labour_credit=((0.08324, 0, 996), (0.31009, 11_965, 5_300), (0.0195, 25_845, 5_685)),
            labour_credit_fall=(0.0651, 45_592),
            expat_limit_eur=262_000,
        ),
        sources=_home_sources(
            2026,
            "stcrt-2025-40487.html",
            brackets=f"{_INCOME_TAX}/boxen_en_tarieven/box_1/box_1",
            limit="https://zoek.officielebekendmakingen.nl/stcrt-2025-27439.html",
        ),
    ),
    2027: HomeRules(
        brackets=(*_LOW_BRACKETS, (1_370_000, 0.0035)),
        # The order says 4,795; the page "fisin2027" says 4,950, which 0.35 % does not give.
        threshold_amount_eur=4_795,
        rate_above=0.0235,
        small_debt_rate=0.67067,
        income_tax=IncomeTaxRules(
            brackets=((39_337, 0.3584), (80_819, 0.3802)),
            top_rate=0.495,
            deduction_cut=0.1148,
            general_credit_eur=3_164,
            general_credit_fall=(0.0634, 30_910),
            labour_credit=((0.08273, 0, 1_029), (0.30297, 12_438, 5_400), (0.01869, 26_865, 5_791)),
            labour_credit_fall=(0.0651, 47_784),
            expat_limit_eur=273_000,
        ),
        sources=_home_sources(
            2027,
            "stcrt-2026-43889.html",
            brackets=f"{_REFUND}/voorlopige-aanslag-tarieven-en-heffingskortingen",
            limit="https://zoek.officielebekendmakingen.nl/stcrt-2026-29611.html",
        ),
    ),
}
