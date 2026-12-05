import os
from datetime import date
from decimal import Decimal
from pathlib import Path
from time import perf_counter
from unittest.mock import Mock

import pytest

from backend.receipts.image_processor import ReceiptImageError, ReceiptImageLimitError
from backend.receipts.ocr_engine import OCRLine, OCRResult, ReceiptOCREngine, ReceiptOCRError
from backend.receipts.service import ReceiptProcessingService

FIXTURES = Path(__file__).resolve().parents[1] / "data" / "test_receipts"

# Set from the synthetic generator and established expense categories before OCR.
# Groceries, restaurant, deli, and bakery are Food. Petrol and vehicle supplies
# on the fuel receipt are Travel, consistent with fuel in the sample expenses.
_EVALUATION = (
    ("grocery.png", "Alder Kite Market", date(2026, 12, 5), Decimal("950.00"), "Food"),
    ("restaurant.png", "Copper Finch Cafe", date(2026, 12, 4), Decimal("570.50"), "Food"),
    ("fuel.jpg", "Juniper Arc Fuel", date(2026, 12, 3), Decimal("1615.75"), "Travel"),
    ("rotated.png", "Paper Lantern Deli", date(2026, 12, 2), Decimal("247.75"), "Food"),
    ("low_contrast.png", "Willow Comet Bakery", date(2026, 12, 1), Decimal("205.50"), "Food"),
)


def ocr_result(*texts):
    return OCRResult(tuple(OCRLine(text) for text in texts))


@pytest.mark.parametrize("use_bytes", [False, True])
def test_service_processes_path_or_bytes_with_one_ocr_call(use_bytes):
    path = FIXTURES / "grocery.png"
    ocr = Mock(spec=ReceiptOCREngine)

    def recognize(image):
        assert image.mode == "L"
        assert image.size == (660, 466)
        return ocr_result("Briar Grocery", "Date: 2026-12-05", "Total", "450.00")

    ocr.recognize.side_effect = recognize
    result = ReceiptProcessingService(ocr).process(path.read_bytes() if use_bytes else path)

    ocr.recognize.assert_called_once()
    assert result.merchant == "Briar Grocery"
    assert result.date == date(2026, 12, 5)
    assert result.amount == Decimal("450.00")
    assert result.category == "Food"
    assert result.warnings == []


def test_service_propagates_date_convention_and_returns_partial_fields():
    ocr = Mock(spec=ReceiptOCREngine)
    ocr.recognize.return_value = ocr_result("Receipt", "Date: 05/12/2026", "Petrol", "TOTAL 40.25")
    result = ReceiptProcessingService(ocr, day_first=False).process(str(FIXTURES / "fuel.jpg"))

    assert (result.merchant, result.date, result.amount) == (None, date(2026, 5, 12), Decimal("40.25"))
    assert result.category == "Travel"
    assert any("Merchant name is missing" in warning for warning in result.warnings)
    assert any("month-first" in warning for warning in result.warnings)


def test_service_returns_structured_empty_result():
    ocr = Mock(spec=ReceiptOCREngine)
    ocr.recognize.return_value = OCRResult()
    result = ReceiptProcessingService(ocr).process(FIXTURES / "fuel.jpg")

    assert (result.merchant, result.date, result.amount) == (None, None, None)
    assert result.category == "Uncategorized"
    assert result.raw_text == ""
    assert len(result.warnings) == 3


def test_service_reuses_lazy_ocr_between_receipts():
    raw = ocr_result("Beech Cafe", "TOTAL 10.00")
    infer = Mock(return_value=Mock(txts=tuple(line.text for line in raw.lines), boxes=None, scores=None))
    factory = Mock(return_value=infer)
    service = ReceiptProcessingService(ReceiptOCREngine(engine_factory=factory))
    factory.assert_not_called()

    for name in ("rotated.png", "low_contrast.png"):
        assert service.process(FIXTURES / name).amount == Decimal("10.00")

    factory.assert_called_once_with()
    assert infer.call_count == 2


def test_invalid_image_stops_before_ocr():
    ocr = Mock(spec=ReceiptOCREngine)
    service = ReceiptProcessingService(ocr)
    with pytest.raises(ReceiptImageError, match="empty"):
        service.process(b"")
    with pytest.raises(ReceiptImageLimitError, match="bytes"):
        service.process(b"x" * (10 * 1024 * 1024 + 1))
    ocr.recognize.assert_not_called()


def test_unreadable_local_path_is_not_exposed():
    ocr = Mock(spec=ReceiptOCREngine)
    with pytest.raises(ReceiptImageError) as error:
        ReceiptProcessingService(ocr).process(FIXTURES / "missing.png")
    assert str(error.value) == "Could not read the receipt image file."
    ocr.recognize.assert_not_called()


def test_ocr_failure_is_distinct_from_missing_information():
    ocr = Mock(spec=ReceiptOCREngine)
    ocr.recognize.side_effect = ReceiptOCRError("Could not recognize text in the receipt image.")
    with pytest.raises(ReceiptOCRError, match="Could not recognize text"):
        ReceiptProcessingService(ocr).process(FIXTURES / "grocery.png")


@pytest.mark.skipif(
    os.environ.get("RUN_RECEIPT_OCR_SMOKE") != "1",
    reason="Set RUN_RECEIPT_OCR_SMOKE=1 to evaluate the five local synthetic receipts.",
)
def test_real_ocr_receipt_service_evaluation(monkeypatch):
    from rapidocr.utils.download_file import DownloadFile

    def unexpected_download(*args, **kwargs):
        pytest.fail("Receipt OCR must use local models and resources.")

    monkeypatch.setattr(DownloadFile, "run", unexpected_download)
    service = ReceiptProcessingService()
    mismatches = []
    for filename, merchant, transaction_date, amount, category in _EVALUATION:
        start = perf_counter()
        try:
            result = service.process(FIXTURES / filename)
        except (ReceiptImageError, ReceiptOCRError) as error:
            mismatches.append(f"{filename}: {type(error).__name__}: {error}")
            print(f"{filename}: failed in {perf_counter() - start:.3f}s ({type(error).__name__})")
            continue

        duration = perf_counter() - start
        print(f"{filename}: {duration:.3f}s | {result.model_dump_json(exclude={'raw_text'})}")
        fields = {
            "merchant": (" ".join((result.merchant or "").casefold().split()), merchant.casefold()),
            "date": (result.date, transaction_date),
            "amount": (result.amount, amount),
            "category": (result.category, category),
        }
        for field, (actual, expected) in fields.items():
            if actual != expected:
                mismatches.append(f"{filename} {field}: expected {expected!r}, got {actual!r}")
    assert not mismatches, "\n".join(mismatches)
