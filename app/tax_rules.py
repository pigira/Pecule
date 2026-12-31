"""The tax rules, per Tax country and per year, each with its sources (docs/adr/0003).

A year without rules has no Tax report: those of another year are never applied to it. To add
one, read its sources again, write them down in DECISIONS.md, then add it to `RULES`.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date

from app.i18n import N_

FRANCE = "fr"
NETHERLANDS = "nl"
TAX_COUNTRIES = {FRANCE: N_("France"), NETHERLANDS: N_("Pays-Bas")}


@dataclass(frozen=True)
class Source:
    subject: str  # what it was used for
    name: str
    url: str


@dataclass(frozen=True)
class Box:
    """Where an amount goes in the return."""

    code: str
    form: str
    label: str
    # False: its number could not be read in an official document. The report says so.
    is_confirmed: bool = True


@dataclass(frozen=True)
class TreatyRate:
    """The most a country may withhold, as a part of the gross amount. None: its treaty has a
    rule of its own, which is not applied here."""

    dividends: float | None
    interest: float | None


@dataclass(frozen=True)
class TreatyEnd:
    """A treaty that stopped within the year, or whose rates were suspended."""

    day: date  # the first one without it
    rate: TreatyRate | None  # from that day on, as in `FrenchRules.treaty_rates`


@dataclass(frozen=True)
class ProgressiveScale:
    """The Progressive scale of one year, for income taxed at brackets instead of the flat rate."""

    # (income per part from which it applies, rate), the lowest first.
    brackets: tuple[tuple[float, float], ...]
    half_part_cap_eur: float  # the most that each half part beyond those of the adults saves
    # The relief of small taxes: one of these amounts, minus a part of the tax.
    single_relief_eur: float
    couple_relief_eur: float
    sources: tuple[Source, ...]
    relief_rate: float
    dividend_allowance: float  # on what goes in 2DC
    # The part of the social charges taken off the taxable income, in points. The increase of
    # 2025 did not change it.
    deductible_social_rate: float
    holding_allowance_before: date  # the purchases before that day only
    # (full years of holding, part of the gain left untaxed), the longest first.
    holding_allowances: tuple[tuple[int, float], ...]


@dataclass(frozen=True)
class FrenchRules:
    """The flat tax ("PFU") of one year, and the Progressive scale that may replace it."""

    income_tax_rate: float
    social_rate_on_income: float  # dividends and interest
    social_rate_on_gains: float
    # By the country that starts the ISIN. A country that is not there has no treaty in force.
    treaty_rates: Mapping[str, TreatyRate]
    # By the names below. A box that the return of that year does not have is not there.
    boxes: Mapping[str, Box]
    sources: tuple[Source, ...]
    # Why the two social rates differ, when they do. Knows {gains} and {income}.
    social_rates_note: str | None = None
    # The treaties of `treaty_rates` that did not last the whole year.
    treaty_ends: Mapping[str, TreatyEnd] = field(default_factory=dict)
    # None: its amounts are not all known, and the option is not offered.
    scale: ProgressiveScale | None = None

    @property
    def rate_on_income(self) -> float:
        return self.income_tax_rate + self.social_rate_on_income

    def treaty_rate(self, country: str, day: date) -> TreatyRate | None:
        return (
            self.treaty_ends[country].rate
            if self.has_treaty_ended(country, day)
            else self.treaty_rates.get(country)
        )

    def is_share_box_open_to(self, country: str, day: date) -> bool:
        """Whether the dividends of its shares go with those of French ones."""
        return country in EUROPEAN_UNION or self.treaty_rate(country, day) is not None

    @property
    def has_two_social_rates(self) -> bool:
        return self.social_rate_on_gains != self.social_rate_on_income

    def has_treaty_ended(self, country: str, day: date) -> bool:
        """Within the year of these rules: not for a treaty that was already over before it."""
        end = self.treaty_ends.get(country)
        return end is not None and day >= end.day


# The shares of its companies go in 2DC, with or without a treaty. The same from 2020 to 2025.
_EUROPEAN_UNION = "AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK"
EUROPEAN_UNION = frozenset(_EUROPEAN_UNION.split())

# The boxes, by the name the report gives them.
SHARE_DIVIDENDS = "share_dividends"
OTHER_DISTRIBUTIONS = "other_distributions"
INTEREST = "interest"
CREDIT_ABROAD = "credit_abroad"
CREDIT_BASE_ABROAD = "credit_base_abroad"
CREDIT_IN_FRANCE = "credit_in_france"
GAIN = "gain"
LOSS = "loss"
FOREIGN_ENVELOPES = "foreign_envelopes"
FOREIGN_INSURANCE = "foreign_insurance"

BOXES_2025 = {
    SHARE_DIVIDENDS: Box("2DC", "2042", N_("Dividendes d'actions")),
    OTHER_DISTRIBUTIONS: Box("2TS", "2042", N_("Autres revenus distribués (ETF, fonds…)")),
    INTEREST: Box("2TR", "2042", N_("Intérêts")),
    CREDIT_IN_FRANCE: Box(
        "2AB", "2042", N_("Crédit d'impôt étranger, comptes en France"), is_confirmed=False
    ),
    CREDIT_ABROAD: Box("8VL", "2042 C", N_("Crédit d'impôt étranger, comptes hors de France")),
    CREDIT_BASE_ABROAD: Box(
        "8PL", "2042 C", N_("Revenus nets ouvrant droit à ce crédit"), is_confirmed=False
    ),
    GAIN: Box("3VG", "2042 C", N_("Plus-value imposable")),
    LOSS: Box("3VH", "2042 C", N_("Moins-value de l'année, à reporter"), is_confirmed=False),
    FOREIGN_ENVELOPES: Box("8UU", "2042", N_("Comptes hors de France")),
    FOREIGN_INSURANCE: Box(
        "8TT", "2042", N_("Contrats d'assurance-vie hors de France"), is_confirmed=False
    ),
}


def _rates(table: str) -> dict[str, TreatyRate]:
    """One country per word: "US:15/15" is 15 % on dividends, 15 % on interest; "-" is a rule of
    its own."""
    rates = {}
    for word in table.split():
        code, _, pair = word.partition(":")
        dividends, interest = (None if r == "-" else float(r) / 100 for r in pair.split("/"))
        rates[code] = TreatyRate(dividends, interest)
    return rates


# Notice 2047-NOT (income of 2025), pages 5 and 6. It gives the rates on the net amount (17.6 %);
# these are the ones of the treaties, on the gross amount (15 %). "0": taxed in France only.
TREATY_RATES_2025 = _rates(
    """
    AD:15/5 AE:0/0 AL:15/10 AM:15/10 AR:15/20 AT:15/0 AU:15/10 AZ:10/10 BA:15/0 BD:-/- BE:15/15
    BG:15/0 BH:0/0 BJ:-/- BO:15/15 BR:-/- BW:12/10 BY:-/- CA:15/10 CF:25/12 CG:20/0 CH:15/0
    CI:-/15 CL:-/10 CM:15/15 CN:10/10 CO:15/10 CY:15/10 CZ:10/0 DE:15/0 DK:15/0 DZ:15/12 EC:15/-
    EE:15/10 EG:0/15 ES:15/10 ET:5/5 FI:0/10 GA:15/10 GB:15/0 GE:10/0 GH:15/12.5 GN:15/10 GR:15/5
    HK:10/10 HR:15/0 HU:15/0 ID:-/- IE:0/0 IL:15/10 IN:10/- IR:20/15 IS:15/0 IT:15/10 JM:15/10
    JO:15/15 JP:10/10 KE:10/12 KG:15/10 KR:15/10 KW:0/0 KZ:10/10 LB:0/0 LT:15/10 LU:15/0 LV:15/10
    LY:10/0 MA:-/- MD:10/5 ME:15/0 MG:25/15 MK:15/0 MN:-/- MR:-/- MT:15/5 MU:-/- MX:15/- MY:0/15
    NA:15/10 NG:-/- NL:15/10 NO:15/0 NZ:15/10 OM:0/0 PA:15/5 PH:15/15 PK:15/10 PL:15/0 PT:15/-
    QA:0/0 RO:10/10 RS:15/0 RU:-/- SA:0/0 SE:15/0 SG:15/10 SI:15/5 SK:10/0 SN:15/15 SY:15/10
    TG:25/12 TH:-/0 TM:15/10 TN:-/12 TR:-/- TT:-/- TW:10/10 UA:15/10 US:15/15 UZ:8/5 VE:5/5
    VN:10/0 ZA:15/0 ZW:20/10
    """
)

_BOFIP = "https://bofip.impots.gouv.fr/bofip"
_NOTICES = "https://static.impots.gouv.fr/tdir/static/2026-03-30T16:36:08Z/aide/notices"

# How a gain is worked out: the same rules from 2020 to 2025, read in the versions in force.
_GAIN_SOURCES = (
    Source(
        N_("Prix moyen pondéré d'acquisition"),
        "BOI-RPPM-PVBMI-20-10-20-40",
        "https://bofip.impots.gouv.fr/doctrine/BOI-RPPM-PVBMI-20-10-20-40",
    ),
    Source(
        N_("Frais d'achat"),
        "BOI-RPPM-PVBMI-20-10-20-10",
        f"{_BOFIP}/3648-PGP.html/identifiant=BOI-RPPM-PVBMI-20-10-20-10-20230525",
    ),
    Source(
        N_("Actions gratuites, options, titres étrangers"),
        "BOI-RPPM-PVBMI-20-10-20-20",
        f"{_BOFIP}/3646-PGP.html/identifiant=BOI-RPPM-PVBMI-20-10-20-20-20261026",
    ),
    Source(
        N_("Prix de vente, frais de vente et taux de change"),
        "BOI-RPPM-PVBMI-20-10-10-10",
        f"{_BOFIP}/7088-PGP.html/identifiant=BOI-RPPM-PVBMI-20-10-10-10-20191220",
    ),
    Source(
        N_("Moins-values"),
        "BOI-RPPM-PVBMI-20-10-40",
        f"{_BOFIP}/2841-PGP.html/identifiant=BOI-RPPM-PVBMI-20-10-40-20250410",
    ),
)
_FOREIGN_ENVELOPES_SOURCE = Source(
    N_("Comptes hors de France"),
    "BOI-CF-CPF-30-20",
    f"{_BOFIP}/580-PGP.html/identifiant=BOI-CF-CPF-30-20-20210526",
)

_BROCHURES = "https://www.impots.gouv.fr/www2/fichiers/documentation/brochure"

# ---- France, Progressive scale -----------------------------------------------------------

_CALCULATOR = "https://gitlab.adullact.net/dgfip/ir-calcul/-/tree/master"
_BROCHURE_2024 = f"{_BROCHURES}/ir_2024/pdf_integral/Brochure-IR-2024.pdf"


def _scale(
    thresholds: tuple[float, float, float, float],
    half_part_cap_eur: float,
    single_relief_eur: float,
    couple_relief_eur: float,
    calculator: str,
    *more_sources: Source,
) -> ProgressiveScale:
    """The rates and allowances written here are the same from 2020 to 2025. `calculator`:
    the folder of that year in the code of the tax authority."""
    return ProgressiveScale(
        brackets=tuple(zip(thresholds, (0.11, 0.30, 0.41, 0.45), strict=True)),
        half_part_cap_eur=half_part_cap_eur,
        single_relief_eur=single_relief_eur,
        couple_relief_eur=couple_relief_eur,
        relief_rate=0.4525,
        dividend_allowance=0.40,
        deductible_social_rate=0.068,
        holding_allowance_before=date(2018, 1, 1),
        holding_allowances=((8, 0.65), (2, 0.50)),
        sources=(
            Source(
                N_("Barème, parts, décote et CSG déductible"),
                "Calculateur de la DGFiP",
                f"{_CALCULATOR}/{calculator}",
            ),
            *more_sources,
            Source(
                N_(
                    "Option pour le barème, abattements sur les dividendes et la durée de détention"
                ),
                "Brochure IR 2024",
                _BROCHURE_2024,
            ),
            Source(
                N_("Durée de détention : premier entré, premier sorti"),
                "CGI, art. 150-0 D",
                "https://www.legifrance.gouv.fr/codes/article_lc/LEGIARTI000051218045",
            ),
            Source(
                N_("Moins-values retirées avant l'abattement, au choix"),
                "CE, 12 nov. 2015, n° 390265",
                "https://www.legifrance.gouv.fr/ceta/id/CETATEXT000031471212/",
            ),
        ),
    )


SCALE_2020 = _scale((10_084, 25_710, 73_516, 158_122), 1_570, 779, 1_289, "sources2020m_6_5")
SCALE_2021 = _scale((10_225, 26_070, 74_545, 160_336), 1_592, 790, 1_307, "sources2021m_5_7")
SCALE_2022 = _scale((10_777, 27_478, 78_570, 168_994), 1_678, 833, 1_378, "sources2022m_6_1")
SCALE_2023 = _scale((11_294, 28_797, 82_341, 177_106), 1_759, 873, 1_444, "sources2023m_8_0")
SCALE_2024 = _scale((11_497, 29_315, 83_823, 180_294), 1_791, 889, 1_470, "sources2024m_3_13")
SCALE_2025 = _scale(
    (11_600, 29_579, 84_577, 181_917),
    1_807,
    897,
    1_483,
    "sources2025m_3_11",
    Source(
        N_("Barème et exemples"),
        "Service-Public F1419",
        "https://www.service-public.gouv.fr/particuliers/vosdroits/F1419",
    ),
    Source(
        N_("Décote"),
        "Service-Public F34328",
        "https://www.service-public.gouv.fr/particuliers/vosdroits/F34328",
    ),
)

FRANCE_2025 = FrenchRules(
    scale=SCALE_2025,
    income_tax_rate=0.128,
    social_rate_on_income=0.172,
    # Raised by the law of 30 December 2025: for the gains of 2025 already, but only from
    # 1 January 2026 for dividends and interest.
    social_rate_on_gains=0.186,
    treaty_rates=TREATY_RATES_2025,
    boxes=BOXES_2025,
    social_rates_note=N_(
        "Les prélèvements sociaux de 2025 sont comptés à {gains} sur les plus-values et à {income} "
        "sur les dividendes et intérêts : la hausse ne touche ces derniers qu'à partir de 2026."
    ),
    sources=(
        Source(
            N_("Taux des prélèvements sociaux"),
            "Service-Public F2329",
            "https://www.service-public.gouv.fr/particuliers/vosdroits/F2329",
        ),
        Source(
            N_("Hausse de la CSG, article 12"),
            "Loi n° 2025-1403",
            "https://www.legifrance.gouv.fr/jorf/id/JORFTEXT000053226384",
        ),
        Source(
            N_("Impôt sur les plus-values"),
            "Service-Public F21618",
            "https://www.service-public.gouv.fr/particuliers/vosdroits/F21618",
        ),
        Source(
            N_("Impôt sur les dividendes et les intérêts"),
            "Service-Public F2613",
            "https://www.service-public.gouv.fr/particuliers/vosdroits/F2613",
        ),
        *_GAIN_SOURCES,
        Source(
            N_("Revenus étrangers, crédit d'impôt et cases"),
            "Notice 2047-NOT",
            f"{_NOTICES}/notices2025/2047/notice2047.pdf",
        ),
        _FOREIGN_ENVELOPES_SOURCE,
        Source(
            N_("Case des comptes hors de France"),
            "Service-Public A18891",
            "https://www.service-public.gouv.fr/particuliers/actualites/A18891",
        ),
    ),
)


# ---- France, 2020 to 2024 ----------------------------------------------------------------


def _amended(
    rates: Mapping[str, TreatyRate], changes: str = "", without: str = ""
) -> dict[str, TreatyRate]:
    """The rates of a notice that was read in full, written as what differs from the next one."""
    kept = {code: rate for code, rate in rates.items() if code not in without.split()}
    return kept | _rates(changes)


# Notices 2047-NOT of each year. BY, ML, NE, BF and RU are the rates before their treaty stopped.
TREATY_RATES_2024 = _amended(
    TREATY_RATES_2025, "BY:15/10 LK:-/- ML:25/- NE:-/- XK:15/0", without="MD"
)
# Denmark had no treaty until 2023, but the doctrine gave its whole tax back, up to the French one.
TREATY_RATES_2023 = _amended(TREATY_RATES_2024, "BF:-/- DK:100/100 GR:12.8/10 RU:15/0")
TREATY_RATES_2022 = _amended(
    TREATY_RATES_2023, "CL:-/- KG:10/10 MW:0/0 NL:15/- PH:10/15 TH:-/- ZM:0/0", without="CO"
)
# Those of 2021 and 2020 give the same rates as the one of 2022.
TREATY_RATES_2021 = TREATY_RATES_2022
TREATY_RATES_2020 = TREATY_RATES_2022

# Belarus and Russia suspended a part of their treaty, and France did the same: no rate is left, but
# they still count as countries with a treaty, as in 2025. The three others stopped altogether.
TREATY_ENDS_2023 = {
    "RU": TreatyEnd(date(2023, 8, 8), TreatyRate(None, None)),
    "BF": TreatyEnd(date(2023, 11, 8), None),
}
TREATY_ENDS_2024 = {
    "ML": TreatyEnd(date(2024, 3, 5), None),
    "BY": TreatyEnd(date(2024, 6, 1), TreatyRate(None, None)),
    "NE": TreatyEnd(date(2024, 6, 5), None),
}

# Read for these years: the same as in 2025, without 8PL, which appears in that one.
BOXES_2022_TO_2024 = {
    name: replace(box, is_confirmed=True)
    for name, box in BOXES_2025.items()
    if name != CREDIT_BASE_ABROAD
}
# The return of these two years could not be read for the boxes of the Envelopes abroad.
BOXES_2020_AND_2021 = BOXES_2022_TO_2024 | {
    name: replace(BOXES_2022_TO_2024[name], is_confirmed=False)
    for name in (FOREIGN_ENVELOPES, FOREIGN_INSURANCE)
}


def _french_rules_before_2025(
    year: int,
    treaty_rates: Mapping[str, TreatyRate],
    boxes: Mapping[str, Box],
    *more_sources: Source,
    scale: ProgressiveScale,
    treaty_ends: Mapping[str, TreatyEnd] | None = None,
) -> FrenchRules:
    """12.8 % and 17.2 %, on income and on gains alike: read for each of these years."""
    simulator = f"https://simulateur-ir-ifi.impots.gouv.fr/calcul_impot/{year + 1}"
    name = f"impots.gouv.fr {year + 1}"
    return FrenchRules(
        income_tax_rate=0.128,
        social_rate_on_income=0.172,
        social_rate_on_gains=0.172,
        treaty_rates=treaty_rates,
        boxes=boxes,
        treaty_ends=treaty_ends or {},
        scale=scale,
        sources=(
            Source(N_("Taux sur les plus-values"), name, f"{simulator}/aides/gains.htm"),
            Source(
                N_("Taux sur les dividendes et les intérêts"),
                name,
                f"{simulator}/aides/capitaux_mobiliers.htm",
            ),
            Source(N_("Cases de la déclaration"), name, f"{simulator}/complet/index.htm"),
            *_GAIN_SOURCES,
            Source(
                N_("Revenus étrangers, crédit d'impôt et cases"),
                "Notice 2047-NOT",
                f"{_NOTICES}/notices{year}/2047/notice2047.pdf",
            ),
            _FOREIGN_ENVELOPES_SOURCE,
            *more_sources,
        ),
    )


def _treaty_end_source(document: str) -> Source:
    url = f"https://bofip.impots.gouv.fr/doctrine/{document}"
    return Source(N_("Convention arrêtée en cours d'année"), document, url)


_DANISH_CREDIT_SOURCE = Source(
    N_("Crédit d'impôt pour le Danemark, sans convention"),
    "BOI-INT-CVB-DNK",
    f"{_BOFIP}/987-PGP.html/identifiant=BOI-INT-CVB-DNK-20160728",
)


def _envelopes_box_source(year: int, url: str) -> Source:
    return Source(N_("Case des comptes hors de France"), f"Brochure IR {year + 1}", url)


FRANCE_2020 = _french_rules_before_2025(
    2020,
    TREATY_RATES_2020,
    BOXES_2020_AND_2021,
    _DANISH_CREDIT_SOURCE,
    scale=SCALE_2020,
)
FRANCE_2021 = _french_rules_before_2025(
    2021,
    TREATY_RATES_2021,
    BOXES_2020_AND_2021,
    _DANISH_CREDIT_SOURCE,
    scale=SCALE_2021,
)
FRANCE_2022 = _french_rules_before_2025(
    2022,
    TREATY_RATES_2022,
    BOXES_2022_TO_2024,
    # No longer on the site of the tax authority: the copy of 12 May 2023.
    _envelopes_box_source(
        2022,
        "https://web.archive.org/web/20230512013733/"
        f"{_BROCHURES}/ir_2023/pdf_integral/Brochure-IR-2023.pdf",
    ),
    _DANISH_CREDIT_SOURCE,
    scale=SCALE_2022,
)
FRANCE_2023 = _french_rules_before_2025(
    2023,
    TREATY_RATES_2023,
    BOXES_2022_TO_2024,
    _envelopes_box_source(2023, f"{_BROCHURES}/ir_2024/pdf_integral/Brochure-IR-2024.pdf"),
    _DANISH_CREDIT_SOURCE,
    _treaty_end_source("BOI-INT-CVB-RUS"),
    _treaty_end_source("BOI-INT-CVB-BFA"),
    treaty_ends=TREATY_ENDS_2023,
    scale=SCALE_2023,
)
FRANCE_2024 = _french_rules_before_2025(
    2024,
    TREATY_RATES_2024,
    BOXES_2022_TO_2024,
    _envelopes_box_source(2024, f"{_BROCHURES}/ir_2025/pdf_integral/Brochure-IR-2025.pdf"),
    _treaty_end_source("BOI-INT-CVB-MLI"),
    _treaty_end_source("BOI-INT-CVB-BLR"),
    _treaty_end_source("BOI-INT-CVB-NER"),
    treaty_ends=TREATY_ENDS_2024,
    scale=SCALE_2024,
)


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
