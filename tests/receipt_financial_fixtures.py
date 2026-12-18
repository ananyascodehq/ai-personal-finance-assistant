"""Synthetic OCR lines and an optional image generator for manual review."""

from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageDraw, ImageFont

FINANCIAL_RECEIPTS = {
    "consistent": (
        "CEDAR MARKET", "Date: 2026-12-05", "Subtotal before tax INR 100.00",
        "GST INR 18.00", "Discount INR 5.00", "Total INR 113.00",
    ),
    "mismatch": (
        "CEDAR MARKET", "Date: 2026-12-05", "Subtotal before tax INR 100.00",
        "GST INR 18.00", "Discount INR 5.00", "Total INR 110.00",
    ),
    "inconclusive": (
        "CEDAR MARKET", "Date: 2026-12-05", "Subtotal INR 100.00",
        "GST INR 18.00", "Discount INR 5.00", "Total INR 113.00",
    ),
}
FOREIGN_RECEIPT = (
    "ALPINE HOUSE", "Date: 2007-07-30", "Subtotal before tax CHF 50.00",
    "VAT CHF 4.50", "Total CHF 54.50", "Equivalent EUR 36.33",
)


def generate_receipts() -> Path:
    directory = Path(".pytest_cache") / f"batch5-financial-demo-{uuid4().hex}"
    directory.mkdir(parents=True)
    font = ImageFont.load_default(size=30)
    for status, lines in {**FINANCIAL_RECEIPTS, "foreign": FOREIGN_RECEIPT}.items():
        with Image.new("RGB", (660, 380), "white") as image:
            draw = ImageDraw.Draw(image)
            for index, line in enumerate(lines):
                draw.text((28, 25 + 52 * index), line, fill="black", font=font)
            image.save(directory / f"{status}.png")
    return directory


if __name__ == "__main__":
    print(generate_receipts())
