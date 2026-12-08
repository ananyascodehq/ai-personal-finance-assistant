"""Review data produced by receipt extraction."""

from datetime import date as Date
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field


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
