"""Public receipt review and confirmation contracts."""

import re
import unicodedata
from csv import field_size_limit
from datetime import date as Date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_serializer, field_validator

from .currency import validate_expense_amount
from .schemas import FinancialVerification

_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_PLAIN_AMOUNT = re.compile(r"[0-9]+(?:\.[0-9]+)?")
_PositiveAmount = Annotated[Decimal, Field(gt=0, allow_inf_nan=False)]
_ReviewToken = Annotated[str, StringConstraints(max_length=320, pattern=r"^[0-9a-f]+\.[0-9a-f]{64}$")]
_ConversionToken = Annotated[str, StringConstraints(max_length=1024, pattern=r"^[0-9a-f]+\.[0-9a-f]{64}$")]
_CurrencyCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]


def _iso_date(value: object) -> str:
    if not isinstance(value, str) or not _ISO_DATE.fullmatch(value):
        raise ValueError("Enter a date in YYYY-MM-DD format.")
    return value


def _plain_decimal(value: object, max_length: int) -> str:
    if isinstance(value, str):
        value = value.strip()
        if len(value) <= max_length and _PLAIN_AMOUNT.fullmatch(value):
            return value
    raise ValueError("Enter a plain decimal string.")


class ReceiptProcessingResponse(BaseModel):
    merchant: str | None
    date: Date | None
    amount: _PositiveAmount | None
    currency: str | None
    foreign_only: bool
    suggested_category: str | None
    warnings: list[str]
    review_token: _ReviewToken
    conversion_enabled: bool
    supported_currencies: list[str]
    date_needs_review: bool
    financial_verification: FinancialVerification | None = None

    @field_serializer("amount", when_used="json")
    def serialize_amount(self, amount: Decimal | None) -> str | None:
        return format(amount, "f") if amount is not None else None


class _OriginalAmount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    original_currency: _CurrencyCode
    original_amount: _PositiveAmount

    @field_validator("original_amount", mode="before", json_schema_input_type=str)
    @classmethod
    def require_original_amount(cls, value: object) -> str:
        return _plain_decimal(value, 64)


class ReceiptConversionRequest(_OriginalAmount):
    transaction_date: Date
    review_token: _ReviewToken
    manual_rate: _PositiveAmount | None = None

    @field_validator("transaction_date", mode="before")
    @classmethod
    def require_iso_date(cls, value: object) -> str:
        return _iso_date(value)

    @field_validator("manual_rate", mode="before", json_schema_input_type=str | None)
    @classmethod
    def require_manual_rate(cls, value: object) -> str | None:
        return _plain_decimal(value, 64) if value is not None else None


class ReceiptConversionResponse(BaseModel):
    original_currency: _CurrencyCode
    original_amount: _PositiveAmount
    target_currency: Literal["INR"] = "INR"
    exchange_rate: _PositiveAmount
    transaction_date: Date
    effective_date: Date | None
    converted_amount: _PositiveAmount
    provider: str
    rate_source: Literal["reference", "manual", "identity"]
    warnings: list[str]
    conversion_token: _ConversionToken | None = None

    @field_serializer("original_amount", "exchange_rate", "converted_amount", when_used="json")
    def serialize_decimal(self, value: Decimal) -> str:
        return format(value, "f")


class ConfirmedConversion(_OriginalAmount):
    conversion_token: _ConversionToken


class ConfirmedReceiptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    merchant: str
    date: Date
    amount: _PositiveAmount
    category: str
    currency: Literal["INR"]
    inr_confirmed: Literal[True]
    amount_source: Literal["ocr", "manual", "manual_rate", "conversion"]
    review_token: _ReviewToken
    conversion: ConfirmedConversion | None = None
    verified_original_currency: Literal["INR"] | None = None

    @field_validator("inr_confirmed", mode="before")
    @classmethod
    def require_explicit_confirmation(cls, value: object) -> object:
        if value is not True:
            raise ValueError("Confirm the reviewed INR amount.")
        return value

    @field_validator("merchant", "category")
    @classmethod
    def normalize_csv_text(cls, value: str) -> str:
        for char in value:
            if char not in "\u200c\u200d" and unicodedata.category(char) in {"Cc", "Cf", "Cs", "Zl", "Zp"}:
                raise ValueError("Control characters are unsupported.")
        value = " ".join(value.split())
        prefix = unicodedata.normalize("NFKC", value).replace("\u200c", "").replace("\u200d", "").lstrip()
        if not prefix or prefix.startswith(("=", "+", "-", "@")):
            raise ValueError("Enter plain text without a spreadsheet formula prefix.")
        return value

    @field_validator("category")
    @classmethod
    def normalize_category(cls, value: str) -> str:
        return value.title()

    @field_validator("merchant", "category")
    @classmethod
    def check_csv_field_size(cls, value: str) -> str:
        if len(value) > field_size_limit():
            raise ValueError("The value exceeds the supported CSV field size.")
        return value

    @field_validator("date", mode="before")
    @classmethod
    def require_iso_date(cls, value: object) -> object:
        return _iso_date(value)

    @field_validator("amount", mode="before", json_schema_input_type=str)
    @classmethod
    def require_decimal_string(cls, value: object) -> str:
        return _plain_decimal(value, field_size_limit())

    @field_validator("amount")
    @classmethod
    def check_reader_range(cls, value: Decimal) -> Decimal:
        return validate_expense_amount(value)


class ConfirmedExpenseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    merchant: str
    date: Date
    amount: _PositiveAmount
    category: str
    currency: Literal["INR"]

    @field_serializer("amount", when_used="json")
    def serialize_amount(self, amount: Decimal) -> str:
        return format(amount, "f")


class ReceiptError(BaseModel):
    code: str
    message: str


class ReceiptErrorResponse(BaseModel):
    detail: ReceiptError
