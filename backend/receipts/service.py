"""Run the receipt image, OCR, extraction, and category workflow in memory."""

from os import PathLike
from typing import Protocol

from PIL import Image

from .categorizer import suggest_category
from .extractor import extract_receipt
from .image_processor import load_receipt_image, preprocess_receipt_image
from .ocr_engine import OCRResult, ReceiptOCREngine
from .schemas import ExtractedReceipt


class _Recognizer(Protocol):
    def recognize(self, image: Image.Image) -> OCRResult: ...


class ReceiptProcessingService:
    """Reuse one local OCR engine across receipt review requests."""

    def __init__(self, ocr_engine: _Recognizer | None = None, *, day_first: bool = True) -> None:
        self._ocr = ReceiptOCREngine() if ocr_engine is None else ocr_engine
        self._day_first = day_first

    def process(self, source: bytes | str | PathLike[str]) -> ExtractedReceipt:
        """Prepare an image, run OCR once, and return editable receipt details.

        Image validation and OCR exceptions propagate to the caller. Successful
        OCR may return incomplete details with field-specific warnings.
        """
        with load_receipt_image(source) as image:
            prepared = preprocess_receipt_image(image)
        with prepared:
            ocr = self._ocr.recognize(prepared)
        receipt = extract_receipt(ocr, day_first=self._day_first)
        receipt.category = suggest_category(receipt.merchant, receipt.raw_text)
        return receipt
