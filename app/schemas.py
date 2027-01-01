"""Pydantic schemas: validation of what the user types in the forms.

The form posts plain strings. `LotForm` turns them into typed, checked
values, and reports problems as messages, in the Interface language, that the template shows
next to the offending field.
"""

import math
import re
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    Field,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)

from app.calc import EUR
from app.countries import COUNTRIES, OTHER
from app.i18n import is_english, t
from app.isin import is_valid_isin, normalize_isin
from app.loans import EFFECTS, LOWER_INSTALMENT, MAX_MONTHS, REPAYMENT_TYPES
from app.models import (
    COST_CATEGORIES,
    EARLY_REPAYMENT,
    ENVELOPE_TYPES,
    LOAN_CHANGE_KINDS,
    ORIGINS,
    PROPERTY_USES,
    RATE_CHANGE,
)
from app.providers.base import is_iso_currency, parse_currency_input

# fx_source values that mean "the rate came from a provider and was not edited".
PROVIDER_FX_SOURCES = ("ecb", "yahoo", "mock", "demo")


# English: a comma only between thousands, "1,234.56".
_GROUPED = re.compile(r"[+-]?[1-9]\d{0,2}(,\d{3})+(\.\d*)?")


class CommaRefused(ValueError):
    """In English, a comma that could be meant as a decimal separator: guessing would save
    ten or a thousand times what was meant."""


def parse_decimal(value: Any) -> Any:
    """A typed number, as the Interface language writes it: "1 234,56" or "1,234.56". French
    also takes "1234.56". Empty means None."""
    if not isinstance(value, str):
        return value
    cleaned = "".join(value.split())  # also the no-break spaces between thousands
    if not is_english():
        cleaned = cleaned.replace(",", ".")
    elif "," in cleaned:
        if not _GROUPED.fullmatch(cleaned):
            raise CommaRefused(t("Nombre invalide : le séparateur décimal est le point (ex. 1.5)"))
        cleaned = cleaned.replace(",", "")
    if cleaned == "":
        return None
    try:
        number = float(cleaned)
    except ValueError:
        raise ValueError(t("Nombre invalide")) from None
    if not math.isfinite(number):  # "inf", "nan", "1e400"
        raise ValueError(t("Nombre invalide"))
    return number


def parse_date(value: Any) -> Any:
    """Accept dd/mm/yyyy (what the form shows) and the ISO format yyyy-mm-dd."""
    if not isinstance(value, str):
        return value
    text = value.strip()
    for pattern in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    raise ValueError(t("Date invalide (jj/mm/aaaa)"))


def parse_decimal_or_zero(value: Any) -> Any:
    parsed = parse_decimal(value)
    return 0.0 if parsed is None else parsed


RequiredDecimal = Annotated[float, BeforeValidator(parse_decimal)]
OptionalDecimal = Annotated[float | None, BeforeValidator(parse_decimal)]
DecimalOrZero = Annotated[float, BeforeValidator(parse_decimal_or_zero)]
DateInput = Annotated[date, BeforeValidator(parse_date)]
OptionalDate = Annotated[date | None, BeforeValidator(lambda v: parse_date(v) if v else None)]


def check_percentage(value: float | None) -> float | None:
    """A rate typed as a percentage (0,5 = 0.5 %): between 0 and 100."""
    if value is not None and not 0 <= value <= 100:
        raise ValueError(t("Entre 0 et 100 %"))
    return value


def check_positive(value: float) -> float:
    if value <= 0:
        raise ValueError(t("Doit être supérieur à 0"))
    return value


def check_not_negative(value: float) -> float:
    if value < 0:
        raise ValueError(t("Ne peut pas être négatif"))
    return value


def check_yes_or_no(value: float | None) -> float | None:
    """An answer kept as a number: 1 or 0, or None when the question was left open."""
    if value not in (None, 0, 1):
        raise ValueError(t("Valeur invalide ou manquante"))
    return value


def one_line(value: Any, limit: int) -> str:
    """A text as an input keeps it, without line breaks, and as a CSV file gives it back,
    without a space at the end once cut."""
    return " ".join(str(value or "").split())[:limit].rstrip()


def property_name(value: Any) -> str:
    """The name of a Property, in its form and in the rows of its costs in a CSV file."""
    return one_line(value, 100)


def loan_name(value: Any) -> str:
    """The name of a Loan, in its form and in the rows of a CSV file."""
    return one_line(value, 100)


def check_cents(value: float) -> float:
    """An amount of a Loan, above zero once rounded: its schedule counts in cents."""
    return check_positive(round(value, 2))


def parse_months(value: Any) -> Any:
    """The term of a Loan."""
    months = parse_decimal(value)
    if months is None:
        return None
    if months != int(months) or not 1 <= months <= MAX_MONTHS:
        raise ValueError(t("Un nombre entier de mois, de 1 à {max}", max=MAX_MONTHS))
    return int(months)


FIRST_YEAR = 1990  # no WOZ value and no Loan of the app is older


def parse_year(value: Any) -> Any:
    """A calendar year."""
    year = parse_decimal(value)
    if year is None or isinstance(year, date):
        return None
    if year != int(year) or not FIRST_YEAR <= year <= 9999:
        raise ValueError(t("Année invalide"))
    return int(year)


def check_past_year(year: int, info: ValidationInfo) -> int:
    """This year at the latest."""
    if is_in_future(date(year, 1, 1), info):
        raise ValueError(t("L'année ne peut pas être dans le futur"))
    return year


def yes_or_no(value: bool | None) -> str:
    """As `parse_yes_or_no` reads it back."""
    return {None: "", True: "yes", False: "no"}[value]


def parse_yes_or_no(value: Any) -> Any:
    """Empty: not specified."""
    if not isinstance(value, str):
        return value
    text = value.strip().lower()
    if text not in ("", "yes", "no"):
        raise ValueError(t("Valeur invalide ou manquante"))
    return None if text == "" else text == "yes"


def check_country(value: Any) -> str | None:
    """An ISO code of app/countries.py; None when it was left empty."""
    code = str(value or "").strip().upper()
    if code and code != OTHER and code not in COUNTRIES:
        raise ValueError(t("Pays inconnu : « {code} »", code=code[:20]))
    return code or None


def is_in_future(value: date, info: ValidationInfo) -> bool:
    """The caller may pass "today" in the display time zone through the validation
    context; the server's own date is the fallback."""
    return value > ((info.context or {}).get("today") or date.today())


def check_isin(value: Any) -> str:
    isin = normalize_isin(str(value or ""))
    if len(isin) != 12:
        raise ValueError(t("Un ISIN compte 12 caractères"))
    if not is_valid_isin(isin):
        raise ValueError(t("ISIN invalide (clé de contrôle incorrecte)"))
    return isin


def clean_code(value: Any) -> str:
    """A ticker or an exchange."""
    return str(value or "").strip().upper()[:30]


class LotForm(BaseModel):
    """A purchase as submitted by the form, after validation.

    Field order matters: a validator can only look at the fields declared
    before its own (through `info.data`), e.g. `ticker` needs `manual_price`.
    """

    isin: str
    name: str
    asset_type: Literal["etf", "stock", "fund"]
    manual_price: bool = False
    ongoing_charges_pct: OptionalDecimal = None  # the Asset's own Ongoing charges
    ticker: str = ""
    exchange: str = ""
    currency: str  # typed "EUR", "usd", "GBX"...; ends up as the ISO major unit
    price_scale: float = 1.0  # derived from `currency` (0.01 when typed in pence)
    trade_date: DateInput
    quantity: RequiredDecimal
    unit_price: RequiredDecimal
    origin: Literal[ORIGINS] = "standard"
    # Validated even when absent: an ESPP lot requires it, an RSU lot derives it.
    market_price: OptionalDecimal = Field(default=None, validate_default=True)
    espp_discount_pct: OptionalDecimal = None  # belongs to the Asset, ESPP only
    fees: DecimalOrZero = 0.0
    fx_rate: OptionalDecimal = None
    fx_source: str | None = None
    envelope_id: int

    @field_validator("isin", mode="before")
    @classmethod
    def _check_isin(cls, value: Any) -> str:
        return check_isin(value)

    @field_validator("name", mode="before")
    @classmethod
    def _check_name(cls, value: Any) -> str:
        name = str(value or "").strip()
        if not name:
            raise ValueError(t("Nom requis"))
        return name[:200]

    @field_validator("manual_price", mode="before")
    @classmethod
    def _checkbox(cls, value: Any) -> bool:
        # An unchecked HTML checkbox is simply absent from the posted form.
        return value in (True, "on", "true", "1")

    @field_validator("ongoing_charges_pct")
    @classmethod
    def _ongoing_charges(cls, value: float | None) -> float | None:
        return check_percentage(value)

    @field_validator("ticker", "exchange", mode="before")
    @classmethod
    def _upper(cls, value: Any) -> str:
        return clean_code(value)

    @field_validator("ticker")
    @classmethod
    def _ticker_unless_manual(cls, value: str, info: ValidationInfo) -> str:
        if not value and not info.data.get("manual_price"):
            raise ValueError(t("Ticker requis (ou cochez « Pas de cours via API »)"))
        return value

    @field_validator("currency")
    @classmethod
    def _check_currency(cls, value: str) -> str:
        iso_code, _scale = parse_currency_input(value)
        if not is_iso_currency(iso_code):
            raise ValueError(t("Devise invalide (code ISO à 3 lettres, ex. EUR)"))
        return value.strip()  # still as typed; normalized once everything is valid

    @field_validator("trade_date")
    @classmethod
    def _not_in_future(cls, value: date, info: ValidationInfo) -> date:
        if is_in_future(value, info):
            raise ValueError(t("La date d'achat ne peut pas être dans le futur"))
        return value

    @field_validator("quantity", "unit_price")
    @classmethod
    def _strictly_positive(cls, value: float) -> float:
        return check_positive(value)

    @field_validator("market_price", mode="before")
    @classmethod
    def _one_price_for_an_rsu(cls, value: Any, info: ValidationInfo) -> Any:
        """The form asks an RSU for a single price, the one of its vesting date."""
        return info.data.get("unit_price") if info.data.get("origin") == "rsu" else value

    @field_validator("market_price")
    @classmethod
    def _check_market_price(cls, value: float | None, info: ValidationInfo) -> float | None:
        if value is None and info.data.get("origin") == "espp":
            raise ValueError(t("Cours requis pour un achat ESPP"))
        if value is not None and value <= 0:
            raise ValueError(t("Doit être supérieur à 0"))
        return value

    @field_validator("espp_discount_pct", mode="before")
    @classmethod
    def _only_for_an_espp(cls, value: Any, info: ValidationInfo) -> Any:
        # The field is hidden for the other origins: ignore what it may still hold.
        return value if info.data.get("origin") == "espp" else None

    @field_validator("espp_discount_pct")
    @classmethod
    def _discount_below_100(cls, value: float | None) -> float | None:
        if value is not None and not 0 <= value < 100:
            raise ValueError(t("Entre 0 et 100 % (exclu)"))
        return value

    @field_validator("fees")
    @classmethod
    def _not_negative(cls, value: float) -> float:
        return check_not_negative(value)

    @field_validator("fx_rate")
    @classmethod
    def _rate_for_foreign_currency(cls, value: float | None, info: ValidationInfo) -> float | None:
        typed_currency = info.data.get("currency")
        if typed_currency is None:
            return value  # the currency itself is invalid: already reported
        iso_code, _scale = parse_currency_input(typed_currency)
        if iso_code != EUR and (value is None or value <= 0):
            raise ValueError(t("Taux de change EUR/{currency} requis", currency=iso_code))
        return value

    @field_validator("envelope_id", mode="before")
    @classmethod
    def _envelope_chosen(cls, value: Any) -> int:
        text = str(value or "").strip()
        if not text.isdigit():
            raise ValueError(t("Compte requis"))
        return int(text)

    @model_validator(mode="after")
    def _normalize(self) -> "LotForm":
        """Runs once every field is valid: derive the stored values."""
        self.currency, self.price_scale = parse_currency_input(self.currency)
        if self.manual_price:
            # The owner types manual prices in the major unit: no pence scaling.
            self.price_scale = 1.0

        if self.currency == EUR:
            self.fx_rate = None
            self.fx_source = None
        elif self.fx_source not in PROVIDER_FX_SOURCES:
            self.fx_source = "manual"
        return self


class SaleForm(BaseModel):
    """What can be typed about a Sale. Its Asset and Envelope are those of the Position it
    is sold from; the service requires an FX rate when that Asset is foreign."""

    trade_date: DateInput
    quantity: RequiredDecimal
    unit_price: RequiredDecimal
    fees: DecimalOrZero = 0.0
    fx_rate: OptionalDecimal = None
    fx_source: str | None = None

    @field_validator("trade_date")
    @classmethod
    def _not_in_future(cls, value: date, info: ValidationInfo) -> date:
        if is_in_future(value, info):
            raise ValueError(t("La date de vente ne peut pas être dans le futur"))
        return value

    @field_validator("quantity", "unit_price")
    @classmethod
    def _strictly_positive(cls, value: float) -> float:
        return check_positive(value)

    @field_validator("fees")
    @classmethod
    def _not_negative(cls, value: float) -> float:
        return check_not_negative(value)


class SplitForm(BaseModel):
    """A Share split, as a row of a file gives it: of a listing, whatever the Envelopes."""

    isin: Annotated[str, BeforeValidator(check_isin)]
    exchange: Annotated[str, BeforeValidator(clean_code)] = ""
    trade_date: DateInput
    ratio: RequiredDecimal  # shares after for one before

    @field_validator("trade_date")
    @classmethod
    def _not_in_future(cls, value: date, info: ValidationInfo) -> date:
        if is_in_future(value, info):
            raise ValueError(t("La date d'une division ne peut pas être dans le futur"))
        return value

    @field_validator("ratio")
    @classmethod
    def _changes_something(cls, value: float) -> float:
        if value == 1:
            raise ValueError(t("Doit être différent de 1"))
        return check_positive(value)


class UnitFeeForm(BaseModel):
    """A Fee in units, as a row of a file gives it. Its price is optional, and so is its currency
    without one: nothing else is in that currency."""

    isin: Annotated[str, BeforeValidator(check_isin)]
    exchange: Annotated[str, BeforeValidator(clean_code)] = ""
    trade_date: DateInput
    quantity: RequiredDecimal  # the shares taken
    unit_price: OptionalDecimal = None
    currency: str = ""
    fx_rate: OptionalDecimal = None
    fx_source: str | None = None

    @field_validator("trade_date")
    @classmethod
    def _not_in_future(cls, value: date, info: ValidationInfo) -> date:
        if is_in_future(value, info):
            raise ValueError(t("La date de frais ne peut pas être dans le futur"))
        return value

    @field_validator("quantity")
    @classmethod
    def _strictly_positive(cls, value: float) -> float:
        return check_positive(value)

    @field_validator("unit_price")
    @classmethod
    def _positive_if_given(cls, value: float | None) -> float | None:
        return None if value is None else check_positive(value)

    @model_validator(mode="after")
    def _only_what_the_price_needs(self) -> "UnitFeeForm":
        if self.unit_price is None:
            self.currency, self.fx_rate, self.fx_source = "", None, None
            return self
        self.currency, _scale = parse_currency_input(self.currency)
        if not is_iso_currency(self.currency):
            raise ValueError(t("Devise invalide (code ISO à 3 lettres, ex. EUR)"))
        if self.currency == EUR:
            self.fx_rate = self.fx_source = None
        elif self.fx_rate is not None:
            check_positive(self.fx_rate)
            if self.fx_source not in PROVIDER_FX_SOURCES:
                self.fx_source = "manual"
        return self


def check_text(value: Any, longest: int) -> str | None:
    """A free text, which may have several lines. Refused rather than cut when it is too long."""
    # A browser sends the line breaks of a text area as CRLF.
    text = str(value or "").replace("\r\n", "\n").strip()
    if len(text) > longest:
        raise ValueError(t("{count} caractères au maximum", count=longest))
    return text or None


class EnvelopeForm(BaseModel):
    """An envelope ("compte") as submitted from Paramètres > Comptes."""

    name: str
    envelope_type: Literal[ENVELOPE_TYPES]
    broker: str | None = None
    opening_date: OptionalDate = None
    country: str | None = None  # an ISO code
    site: str | None = None
    how_to_get_statements: str | None = None
    # Cost properties: percentages as typed (0,5 = 0.5 %), amounts in EUR, empty = None.
    management_fee_pct: OptionalDecimal = None
    custody_fee_pct: OptionalDecimal = None
    custody_fee_per_position_eur: OptionalDecimal = None
    account_fee_eur: OptionalDecimal = None
    order_fee_pct: OptionalDecimal = None
    order_fee_min_eur: OptionalDecimal = None
    entry_fee_pct: OptionalDecimal = None
    exit_tax_rate_before_pct: OptionalDecimal = None
    exit_tax_threshold_years: OptionalDecimal = None
    exit_tax_rate_after_pct: OptionalDecimal = None

    @field_validator("name", mode="before")
    @classmethod
    def _check_name(cls, value: Any) -> str:
        name = str(value or "").strip()
        if not name:
            raise ValueError(t("Nom requis"))
        return name[:100]

    @field_validator("broker", mode="before")
    @classmethod
    def _broker(cls, value: Any) -> str | None:
        return str(value or "").strip()[:100] or None

    @field_validator("country", mode="before")
    @classmethod
    def _country(cls, value: Any) -> str | None:
        return check_country(value)

    @field_validator("site", mode="before")
    @classmethod
    def _site(cls, value: Any) -> str | None:
        return check_text(" ".join(str(value or "").split()), 200)  # one line

    @field_validator("how_to_get_statements", mode="before")
    @classmethod
    def _how_to_get_statements(cls, value: Any) -> str | None:
        return check_text(value, 2000)

    @field_validator("opening_date")
    @classmethod
    def _not_in_future(cls, value: date | None, info: ValidationInfo) -> date | None:
        if value is not None and is_in_future(value, info):
            raise ValueError(t("La date d'ouverture ne peut pas être dans le futur"))
        return value

    @field_validator(
        "management_fee_pct",
        "custody_fee_pct",
        "order_fee_pct",
        "entry_fee_pct",
        "exit_tax_rate_before_pct",
        "exit_tax_rate_after_pct",
    )
    @classmethod
    def _percentage(cls, value: float | None) -> float | None:
        return check_percentage(value)

    @field_validator("custody_fee_per_position_eur", "account_fee_eur", "order_fee_min_eur")
    @classmethod
    def _amount(cls, value: float | None) -> float | None:
        if value is not None and value < 0:
            raise ValueError(t("Ne peut pas être négatif"))
        return value

    @field_validator("exit_tax_threshold_years")
    @classmethod
    def _whole_years(cls, value: float | None) -> int | None:
        if value is None:
            return None
        if value != int(value) or not 1 <= value <= 30:
            raise ValueError(t("Nombre entier d'années, de 1 à 30"))
        return int(value)

    @model_validator(mode="after")
    def _exit_tax_shape(self) -> "EnvelopeForm":
        """No exit tax, a single rate, or a rate before and after a threshold."""
        filled = (
            self.exit_tax_rate_before_pct is not None,
            self.exit_tax_threshold_years is not None,
            self.exit_tax_rate_after_pct is not None,
        )
        if filled not in ((False, False, False), (True, False, False), (True, True, True)):
            raise ValueError(
                t(
                    "Fiscalité incomplète : un seul taux, ou un taux, un seuil et un taux après "
                    "le seuil."
                )
            )
        return self


class PropertyForm(BaseModel):
    """A Property. Its price is for the whole of it, whatever the Ownership share."""

    name: str
    country: str
    use: Literal[PROPERTY_USES]
    purchase_date: DateInput
    price_eur: RequiredDecimal
    share_pct: OptionalDecimal = Field(default=None, validate_default=True)
    address: str | None = None
    main_home_since: OptionalDate = None

    @field_validator("name", mode="before")
    @classmethod
    def _check_name(cls, value: Any) -> str:
        name = property_name(value)
        if not name:
            raise ValueError(t("Nom requis"))
        return name

    @field_validator("country", mode="before")
    @classmethod
    def _country(cls, value: Any) -> str:
        code = check_country(value)
        if code is None:
            raise ValueError(t("Pays requis"))
        return code

    @field_validator("purchase_date")
    @classmethod
    def _not_in_future(cls, value: date, info: ValidationInfo) -> date:
        if is_in_future(value, info):
            raise ValueError(t("La date d'achat ne peut pas être dans le futur"))
        return value

    @field_validator("main_home_since")
    @classmethod
    def _registration(cls, value: date | None, info: ValidationInfo) -> date | None:
        """It may come before the purchase, for a former tenant."""
        if value is not None and is_in_future(value, info):
            raise ValueError(t("La date ne peut pas être dans le futur"))
        return value

    @field_validator("price_eur")
    @classmethod
    def _price(cls, value: float) -> float:
        return check_positive(value)

    @field_validator("share_pct")
    @classmethod
    def _share(cls, value: float | None) -> float:
        """Empty: owned in full."""
        return 100.0 if value is None else check_positive(check_percentage(value))

    @field_validator("address", mode="before")
    @classmethod
    def _address(cls, value: Any) -> str | None:
        return one_line(value, 200) or None


class PropertyCostForm(BaseModel):
    """One of the Acquisition costs of a Property, or one row of its Works (`kind`)."""

    kind: Literal[tuple(COST_CATEGORIES)]
    category: str
    cost_date: DateInput
    amount_eur: RequiredDecimal
    note: str | None = None

    @field_validator("category")
    @classmethod
    def _of_its_kind(cls, value: str, info: ValidationInfo) -> str:
        if value not in COST_CATEGORIES.get(info.data.get("kind"), ()):
            raise ValueError(t("Catégorie inconnue : « {category} »", category=value[:40]))
        return value

    @field_validator("cost_date")
    @classmethod
    def _not_in_future(cls, value: date, info: ValidationInfo) -> date:
        if is_in_future(value, info):
            raise ValueError(t("La date ne peut pas être dans le futur"))
        return value

    @field_validator("amount_eur")
    @classmethod
    def _amount(cls, value: float) -> float:
        return check_positive(value)

    @field_validator("note", mode="before")
    @classmethod
    def _note(cls, value: Any) -> str | None:
        return one_line(value, 200) or None


class WozValueForm(BaseModel):
    """The WOZ value of a Property on 1 January of a year, for the whole of it."""

    year: Annotated[int, BeforeValidator(parse_year)]
    amount_eur: RequiredDecimal

    @field_validator("year")
    @classmethod
    def _past(cls, value: int, info: ValidationInfo) -> int:
        return check_past_year(value, info)

    @field_validator("amount_eur")
    @classmethod
    def _amount(cls, value: float) -> float:
        return check_positive(value)


class LoanInterestForm(BaseModel):
    """The interest paid on a Loan in one year, for the whole of it. Zero is an amount."""

    year: Annotated[int, BeforeValidator(parse_year)]
    amount_eur: RequiredDecimal

    @field_validator("year")
    @classmethod
    def _past(cls, value: int, info: ValidationInfo) -> int:
        return check_past_year(value, info)

    @field_validator("amount_eur")
    @classmethod
    def _amount(cls, value: float) -> float:
        return check_not_negative(value)


class LoanForm(BaseModel):
    """A Loan. Its amount is for the whole Property, whatever the Ownership share."""

    name: str
    amount_eur: RequiredDecimal
    start_date: DateInput
    months: Annotated[int, BeforeValidator(parse_months)]
    rate_pct: RequiredDecimal
    repayment_type: Literal[REPAYMENT_TYPES]
    interest_deductible: Annotated[bool | None, BeforeValidator(parse_yes_or_no)] = None

    @field_validator("name", mode="before")
    @classmethod
    def _check_name(cls, value: Any) -> str:
        name = loan_name(value)
        if not name:
            raise ValueError(t("Nom requis"))
        return name

    @field_validator("amount_eur")
    @classmethod
    def _amount(cls, value: float) -> float:
        return check_cents(value)

    @field_validator("start_date")
    @classmethod
    def _not_in_future(cls, value: date, info: ValidationInfo) -> date:
        if is_in_future(value, info):
            raise ValueError(t("La date ne peut pas être dans le futur"))
        return value

    @field_validator("rate_pct")
    @classmethod
    def _rate(cls, value: float) -> float:
        return check_percentage(value)


class LoanChangeForm(BaseModel):
    """A new rate of a Loan, or an early repayment (`kind`). It may be planned: its date may be in
    the future, within the term of the Loan (services/loans.py)."""

    kind: Literal[LOAN_CHANGE_KINDS]
    change_date: DateInput
    rate_pct: OptionalDecimal = Field(default=None, validate_default=True)
    amount_eur: OptionalDecimal = Field(default=None, validate_default=True)
    effect: str | None = Field(default=None, validate_default=True)

    @field_validator("rate_pct")
    @classmethod
    def _rate(cls, value: float | None, info: ValidationInfo) -> float | None:
        if info.data.get("kind") != RATE_CHANGE:
            return None
        if value is None:
            raise ValueError(t("Valeur invalide ou manquante"))
        return check_percentage(value)

    @field_validator("amount_eur")
    @classmethod
    def _amount(cls, value: float | None, info: ValidationInfo) -> float | None:
        if info.data.get("kind") != EARLY_REPAYMENT:
            return None
        if value is None:
            raise ValueError(t("Valeur invalide ou manquante"))
        return check_cents(value)

    @field_validator("effect")
    @classmethod
    def _effect(cls, value: str | None, info: ValidationInfo) -> str | None:
        """Empty: a lower instalment, the only effect on an interest-only Loan."""
        if info.data.get("kind") != EARLY_REPAYMENT:
            return None
        if value and value not in EFFECTS:
            raise ValueError(t("Valeur invalide ou manquante"))
        return value or LOWER_INSTALMENT


MAX_PARTS = 20  # beyond, a typing error


class TaxDetailsForm(BaseModel):
    """What the owner may add to a French Tax report. Empty: not filled in, which is not zero."""

    prior_losses: OptionalDecimal = None
    already_paid: OptionalDecimal = None
    # The household, for the Progressive scale only: without the three, it is not compared.
    household_income: OptionalDecimal = None  # without the investments held in Pécule
    household_couple: OptionalDecimal = None  # 1: married or in a PACS; 0: alone
    household_parts: OptionalDecimal = None

    @field_validator("prior_losses", "already_paid", "household_income")
    @classmethod
    def _amount(cls, value: float | None) -> float | None:
        return None if value is None else check_not_negative(value)

    @field_validator("household_couple")
    @classmethod
    def _yes_or_no(cls, value: float | None) -> float | None:
        return check_yes_or_no(value)

    @field_validator("household_parts")
    @classmethod
    def _parts(cls, value: float | None, info: ValidationInfo) -> float | None:
        if value is None:
            return None
        if info.data.get("household_couple") and value < 2:
            raise ValueError(t("Au moins deux parts pour un couple"))
        if value < 1:
            raise ValueError(t("Au moins une part"))
        if value > MAX_PARTS:
            raise ValueError(t("Au plus {count} parts", count=MAX_PARTS))
        if value * 4 % 1:
            raise ValueError(t("Les parts se comptent par quarts : 1,25, 1,5, 2…"))
        return value


# The part of the gross amount that the Dutch expat scheme ("ruling") leaves untaxed, in percent.
EXPAT_SCHEMES = (27, 30)


class DutchTaxDetailsForm(BaseModel):
    """What the owner may add to a Dutch Tax report: what Pécule does not hold, on 1 January, and
    what it earned or cost over the year. Empty: not filled in, which is not zero."""

    savings: OptionalDecimal = None
    savings_interest: OptionalDecimal = None  # with the FX result: may be a loss
    other_assets: OptionalDecimal = None
    other_return: OptionalDecimal = None  # may be a loss
    debts: OptionalDecimal = None
    debt_interest: OptionalDecimal = None
    partner: OptionalDecimal = None  # 1: a tax partner all year; 0: none
    # For 2020 only. 1: the assessment was contested in time, or not final on 24 December 2021.
    contested: OptionalDecimal = None
    # The Provisional refund of each, from its letter, and the Home balance it is based on.
    refund_owner: OptionalDecimal = None
    refund_owner_balance: OptionalDecimal = None  # usually negative
    refund_partner: OptionalDecimal = None
    refund_partner_balance: OptionalDecimal = None
    # The Work income of each: the gross amount, the percentage of the expat scheme, and the
    # taxable amount of the employer's annual statement, which replaces both.
    work_owner: OptionalDecimal = None
    work_owner_scheme: OptionalDecimal = None  # empty: none
    work_owner_statement: OptionalDecimal = None
    work_partner: OptionalDecimal = None
    work_partner_scheme: OptionalDecimal = None
    work_partner_statement: OptionalDecimal = None

    @field_validator("work_owner_scheme", "work_partner_scheme")
    @classmethod
    def _scheme(cls, value: float | None) -> float | None:
        if value is not None and value not in EXPAT_SCHEMES:
            raise ValueError(t("Valeur invalide ou manquante"))
        return value

    @field_validator("refund_owner", "refund_partner")
    @classmethod
    def _refund(cls, value: float | None) -> float | None:
        return None if value is None else check_positive(value)

    @field_validator("refund_owner_balance", "refund_partner_balance")
    @classmethod
    def _balance_of_a_refund(cls, value: float | None, info: ValidationInfo) -> float | None:
        # An invalid refund is absent from `data`, and has its own message.
        refund = info.data.get(str(info.field_name).removesuffix("_balance"), 0.0)
        if value is not None and refund is None:
            raise ValueError(t("Indiquez aussi le montant de l'avance"))
        return value

    @field_validator(
        "savings",
        "other_assets",
        "debts",
        "debt_interest",
        "work_owner",
        "work_owner_statement",
        "work_partner",
        "work_partner_statement",
    )
    @classmethod
    def _amount(cls, value: float | None) -> float | None:
        return None if value is None else check_not_negative(value)

    @field_validator("partner", "contested")
    @classmethod
    def _yes_or_no(cls, value: float | None) -> float | None:
        return check_yes_or_no(value)


def form_errors(error: ValidationError) -> dict[str, str]:
    """Flatten a pydantic ValidationError into {field name: message}."""
    messages: dict[str, str] = {}
    for item in error.errors():
        field = str(item["loc"][0]) if item["loc"] else "form"
        if item["type"] == "value_error":
            # Raised by one of the validators above: already a sentence.
            message = str(item["msg"]).removeprefix("Value error, ")
        else:
            message = t("Valeur invalide ou manquante")
        messages.setdefault(field, message)
    return messages
