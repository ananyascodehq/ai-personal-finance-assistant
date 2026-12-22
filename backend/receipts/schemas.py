"""Review data produced by receipt extraction."""

from datetime import date as Date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field, PlainSerializer

_Money = Annotated[Decimal, PlainSerializer(lambda value: format(value, "f"), return_type=str, when_used="json")]


class FinancialComponent(BaseModel):
    kind: Literal["subtotal", "tax", "discount", "charge", "rounding"]
    label: str
    amount: _Money
    currency: str | None = None


class FinancialVerification(BaseModel):
    status: Literal["consistent", "mismatch", "inconclusive"] = "inconclusive"
    currency: str | None = None
    components: list[FinancialComponent] = Field(default_factory=list)
    method: Literal["tax_exclusive", "tax_inclusive", "no_tax"] | None = None
    expected_amount: _Money | None = None
    payable_amount: _Money | None = None
    difference: _Money | None = None
    tolerance: _Money | None = None
    explanation: str
    warnings: list[str] = Field(default_factory=list)


class ExtractedReceipt(BaseModel):
    """Partial receipt details. JSON mode uses ISO dates and decimal strings."""

    merchant: str | None = None
    date: Date | None = None
    amount: Annotated[Decimal, Field(gt=0, allow_inf_nan=False)] | None = None
    currency: str | None = None  # Recognized code or unresolved notation attached to the amount.
    foreign_only: bool = False  # Currency evidence for the payable amount excludes INR.
    category: str | None = None
    warnings: list[str] = Field(default_factory=list)
    raw_text: str = ""
    financial_verification: FinancialVerification | None = None
