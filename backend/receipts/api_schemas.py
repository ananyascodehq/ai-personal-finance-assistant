"""Public receipt review and confirmation contracts."""

import re
import unicodedata
from csv import field_size_limit
from datetime import date as Date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_serializer, field_validator

_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_PLAIN_AMOUNT = re.compile(r"[0-9]+(?:\.[0-9]+)?")
_PositiveAmount = Annotated[Decimal, Field(gt=0, allow_inf_nan=False)]
_ReviewToken = Annotated[str, StringConstraints(max_length=256, pattern=r"^[0-9a-f]+\.[0-9a-f]{64}$")]


class ReceiptProcessingResponse(BaseModel):
    merchant: str | None
    date: Date | None
    amount: _PositiveAmount | None
    currency: str | None
    suggested_category: str | None
    warnings: list[str]
    review_token: _ReviewToken

    @field_serializer("amount", when_used="json")
    def serialize_amount(self, amount: Decimal | None) -> str | None:
        return format(amount, "f") if amount is not None else None


class ConfirmedReceiptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    merchant: str
    date: Date
    amount: _PositiveAmount
    category: str
    currency: Literal["INR"]
    inr_confirmed: Literal[True]
    amount_source: Literal["ocr", "manual"]
    review_token: _ReviewToken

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
        if not isinstance(value, str) or not _ISO_DATE.fullmatch(value):
            raise ValueError("Enter a date in YYYY-MM-DD format.")
        return value

    @field_validator("amount", mode="before", json_schema_input_type=str)
    @classmethod
    def require_decimal_string(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("Enter a plain decimal string in INR.")
        value = value.strip()
        if len(value) > field_size_limit() or not _PLAIN_AMOUNT.fullmatch(value):
            raise ValueError("Enter a plain decimal string in INR.")
        return value

    @field_validator("amount")
    @classmethod
    def check_reader_range(cls, value: Decimal) -> Decimal:
        # The shared reader strips the exponent from Pandas numeric values.
        # Reject amounts that would be misread while storing accepted values exactly.
        if "e" in str(float(value)) or not Decimal("0.0001") <= value < Decimal("1e16"):
            raise ValueError("Amount is outside the range supported by the shared CSV readers.")
        return value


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
