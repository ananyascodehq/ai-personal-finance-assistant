import csv
import os
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from threading import Barrier, Event
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.analysis.metrics import spend_by_category, total_spend
from backend.analysis.processor import check_columns, clean_amount, clean_category, load_csv
from backend.main import app
from backend.receipts import router as receipt_router
from backend.receipts import storage as storage_module
from backend.receipts.currency import SUPPORTED_CURRENCIES, ReceiptCurrencyConverter
from backend.receipts.image_processor import DEFAULT_MAX_FILE_BYTES
from backend.receipts.ocr_engine import OCRLine, OCRResult, ReceiptOCRError
from backend.receipts.router import _review_token, get_currency_converter, get_expense_storage, get_receipt_service
from backend.receipts.service import ReceiptProcessingService
from backend.receipts.storage import ReceiptExpenseStorage
from tests.receipt_financial_fixtures import FINANCIAL_RECEIPTS

FIXTURES = Path(__file__).resolve().parents[1] / "data" / "test_receipts"
HEADER = ["Date", "Category", "Amount", "Description"]
REVIEWED = {
    "merchant": "Alder Kite Market",
    "date": "2026-12-05",
    "amount": "950.00",
    "category": "Food",
    "currency": "INR",
    "inr_confirmed": True,
    "amount_source": "manual",
    "review_token": _review_token("INR", Decimal("950.00")),
}


@pytest.fixture
def client(tmp_path, monkeypatch):
    expense_path = tmp_path / "runtime" / "expenses.csv"
    monkeypatch.setenv("EXPENSE_CSV_PATH", str(expense_path))
    monkeypatch.delenv("RECEIPT_ENABLE_LIVE_RATES", raising=False)
    with TestClient(app) as http:
        yield http, expense_path


@pytest.fixture
def recognizer(monkeypatch):
    ocr = Mock()
    ocr.recognize.return_value = OCRResult(
        tuple(OCRLine(line) for line in ("Alder Kite Market", "Date: 2026-12-05", "Rice", "Total INR 950.00"))
    )
    service = ReceiptProcessingService(ocr)
    monkeypatch.setitem(app.dependency_overrides, get_receipt_service, lambda: service)
    return ocr


def upload(http, data, filename="receipt.png", mime="image/png"):
    return http.post("/api/receipts/process", files={"image": (filename, data, mime)})


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.reader(stream))


@pytest.fixture
def reference_provider(monkeypatch):
    opener = Mock(side_effect=lambda request, timeout: BytesIO(
        b'{"base":"CHF","quote":"INR","date":"2007-07-30","rate":33.456}'
    ))
    converter = ReceiptCurrencyConverter(enabled=True, open_url=opener)
    monkeypatch.setitem(app.dependency_overrides, get_currency_converter, lambda: converter)
    return opener


def conversion_request(token, **changes):
    return {
        "original_currency": "CHF", "original_amount": "54.50",
        "transaction_date": "2007-07-30", "review_token": token, **changes,
    }


def converted_review(token, result):
    return {
        **REVIEWED,
        "merchant": "Alpine House",
        "date": result["transaction_date"],
        "amount": result["converted_amount"],
        "amount_source": "conversion",
        "review_token": token,
        "conversion": {key: result[key] for key in ("original_currency", "original_amount", "conversion_token")},
    }


@pytest.mark.parametrize(("total", "currency"), [("Total CHF 54.50", "CHF"), ("Total 54.50", None)])
def test_swiss_conversion_preserves_existing_rows_and_integrates_with_readers(client, recognizer, reference_provider, monkeypatch, total, currency):
    from backend.chatbot import tools as chatbot_tools

    http, path = client
    recognizer.recognize.return_value = OCRResult(tuple(OCRLine(line) for line in (
        "Alpine House", "Silver Ridge", "30.07.2007", total, "Equivalent EUR 36.33",
    )))
    processed = upload(http, (FIXTURES / "grocery.png").read_bytes()).json()
    assert processed["conversion_enabled"] is True
    assert processed["date_needs_review"] is False
    assert (processed["currency"], processed["amount"]) == (currency, "54.50")
    assert not path.exists()

    path.parent.mkdir()
    prior = b"Date,Category,Amount,Description\n2007-07-29,Travel,10.00,Wren Station\n"
    path.write_bytes(prior)
    token = processed["review_token"]
    result = http.post("/api/receipts/convert", json=conversion_request(token, original_amount=processed["amount"]))
    assert result.status_code == 200
    body = result.json()
    assert body["conversion_token"]
    assert {key: value for key, value in body.items() if key != "conversion_token"} == {
        "original_currency": "CHF", "original_amount": "54.50", "target_currency": "INR",
        "exchange_rate": "33.456", "transaction_date": "2007-07-30", "effective_date": "2007-07-30",
        "converted_amount": "1823.35", "provider": "Frankfurter v2", "rate_source": "reference",
        "warnings": ["Reference rates may differ from your bank or card settlement rate."],
    }
    assert path.read_bytes() == prior
    outbound = reference_provider.call_args.args[0]
    assert outbound.full_url == "https://api.frankfurter.dev/v2/rate/CHF/INR?date=2007-07-30"
    assert outbound.data is None

    confirmed = http.post("/api/receipts/confirm", json=converted_review(token, body))
    assert confirmed.status_code == 201
    assert confirmed.json()["amount"] == "1823.35"
    assert path.read_bytes().startswith(prior)
    assert rows(path) == [
        HEADER, ["2007-07-29", "Travel", "10.00", "Wren Station"],
        ["2007-07-30", "Food", "1823.35", "Alpine House"],
    ]
    data, warnings = clean_amount(check_columns(load_csv(path)))
    assert warnings == []
    assert total_spend(data) == pytest.approx(1833.35)
    assert spend_by_category(data) == {"Food": 1823.35, "Travel": 10.0}
    for attribute in ("_expenses", "_warnings", "_path"):
        monkeypatch.setattr(chatbot_tools, attribute, getattr(chatbot_tools, attribute))
    assert chatbot_tools.set_expense_file(path) == []
    assert chatbot_tools.get_expenses().equals(data)


def test_requires_fresh_matching_conversion_and_explicit_inr_confirmation(client, reference_provider, monkeypatch):
    http, path = client
    token = _review_token("CHF", Decimal("54.50"))
    other_receipt = _review_token("CHF", Decimal("54.50"))
    assert token != other_receipt
    monkeypatch.setattr(receipt_router, "time", lambda: 1000)
    result = http.post("/api/receipts/convert", json=conversion_request(token)).json()
    reviewed = converted_review(token, result)
    evidence = reviewed["conversion"]
    proof = evidence["conversion_token"]
    tampered = ("1" if proof[0] == "0" else "0") + proof[1:]
    for update in (
        {"conversion": None},
        {"conversion": {**evidence, "conversion_token": "malformed"}},
        {"conversion": {**evidence, "conversion_token": tampered}},
        {"conversion": {**evidence, "original_currency": "EUR"}},
        {"conversion": {**evidence, "original_amount": "55.00"}},
        {"date": "2007-07-31"},
        {"amount": "1823.34"},
        {"review_token": other_receipt},
        {"amount_source": "manual"},
        {"amount_source": "manual_rate"},
        {"inr_confirmed": False},
    ):
        response = http.post("/api/receipts/confirm", json={**reviewed, **update})
        assert response.status_code == 422
        assert not path.exists()
    monkeypatch.setattr(receipt_router, "time", lambda: 1000 + receipt_router._CONVERSION_TOKEN_TTL)
    expired = http.post("/api/receipts/confirm", json=reviewed)
    assert expired.status_code == 422
    assert expired.json()["detail"]["code"] == "conversion_expired"
    assert not path.exists()
    manual = {**reviewed, "amount_source": "manual", "amount": "1823.34", "conversion": None}
    assert http.post("/api/receipts/confirm", json=manual).status_code == 201
    assert rows(path)[1][2] == "1823.34"


def test_provider_conversion_can_round_to_same_numeric_amount(client, reference_provider, monkeypatch):
    reference_provider.side_effect = lambda request, timeout: BytesIO(
        b'{"base":"CHF","quote":"INR","date":"2007-07-30","rate":1.0001}'
    )
    http, path = client
    monkeypatch.setattr(receipt_router, "time", lambda: 1000)
    token = _review_token("CHF", Decimal("10.00"))
    result = http.post("/api/receipts/convert", json=conversion_request(token, original_amount="10.00"))
    assert result.json()["converted_amount"] == "10.00"
    reviewed = converted_review(token, result.json())
    saved = http.post("/api/receipts/confirm", json=reviewed)
    assert saved.status_code == 201
    monkeypatch.setattr(receipt_router, "time", lambda: 1000 + receipt_router._CONVERSION_TOKEN_TTL)
    repeat = http.post("/api/receipts/confirm", json={
        **reviewed, "amount": "010.0", "conversion": {**reviewed["conversion"], "original_amount": "10.000"},
    })
    assert repeat.status_code == 201
    assert repeat.json() == saved.json()
    assert rows(path) == [HEADER, ["2007-07-30", "Food", "10.00", "Alpine House"]]


def test_manual_rate_and_direct_inr_work_with_provider_disabled(client):
    http, path = client
    token = _review_token("CHF", Decimal("54.50"))
    details = conversion_request(token)
    disabled = http.post("/api/receipts/convert", json=details)
    assert disabled.status_code == 503
    assert disabled.json()["detail"]["code"] == "rate_provider_disabled"
    identity = http.post("/api/receipts/convert", json={**details, "original_currency": "INR"})
    assert identity.status_code == 200
    assert identity.json()["exchange_rate"] == "1"
    assert identity.json()["converted_amount"] == "54.50"
    assert identity.json()["conversion_token"] is None
    unconverted = {**REVIEWED, "review_token": token, "amount": "54.50"}
    assert http.post("/api/receipts/confirm", json=unconverted).status_code == 422
    manual = http.post("/api/receipts/convert", json={**details, "manual_rate": "1.00001"})
    assert manual.status_code == 200
    assert manual.json()["effective_date"] is None
    assert manual.json()["provider"] == "Manual entry"
    assert manual.json()["rate_source"] == "manual"
    assert manual.json()["converted_amount"] == "54.50"
    assert not path.exists()
    reviewed = converted_review(token, manual.json())
    mislabeled = http.post("/api/receipts/confirm", json=reviewed)
    assert mislabeled.status_code == 422
    assert mislabeled.json()["detail"]["code"] == "invalid_conversion_evidence"
    reviewed["amount_source"] = "manual_rate"
    assert http.post("/api/receipts/confirm", json=reviewed).status_code == 201
    assert rows(path)[1][2] == "54.50"


@pytest.mark.parametrize("update", [
    {"original_currency": "$"}, {"original_currency": "ZZZ"},
    {"transaction_date": "2007-02-29"}, {"transaction_date": "9999-01-01"},
    {"original_amount": "1e2"}, {"original_amount": "0"}, {"original_amount": -1},
    {"original_amount": "NaN"}, {"original_amount": "1" * 65}, {"manual_rate": "Infinity"},
    {"manual_rate": "0"}, {"manual_rate": "-1"}, {"provider_url": "https://example.test"},
    {"review_token": "invalid"},
])
def test_invalid_conversion_fields_do_not_request_rates_or_access_storage(client, reference_provider, update):
    http, path = client
    token = _review_token("CHF", Decimal("54.50"))
    result = http.post("/api/receipts/convert", json=conversion_request(token, **update))
    assert result.status_code == 422
    assert "example.test" not in result.text
    assert not path.parent.exists()
    reference_provider.assert_not_called()


def test_earlier_rate_returns_effective_date_and_review_warning(client, reference_provider):
    reference_provider.side_effect = lambda request, timeout: BytesIO(
        b'{"base":"CHF","quote":"INR","date":"2007-07-27","rate":33.456}'
    )
    http, path = client
    token = _review_token("CHF", Decimal("54.50"))
    result = http.post("/api/receipts/convert", json=conversion_request(token, transaction_date="2007-07-29"))
    assert result.status_code == 200
    assert result.json()["effective_date"] == "2007-07-27"
    assert result.json()["transaction_date"] == "2007-07-29"
    assert any("Review the effective date" in warning for warning in result.json()["warnings"])
    assert not path.exists()


@pytest.mark.parametrize(("notation", "currency"), [("$", "$"), ("¥", "¥"), ("Rs. ", "RS")])
def test_ambiguous_notation_can_be_corrected_after_review(client, recognizer, notation, currency):
    http, path = client
    recognizer.recognize.return_value = OCRResult(tuple(OCRLine(line) for line in (
        "Market House", "Date: 05/07/2007", f"Total {notation}54.50",
    )))
    processed = upload(http, (FIXTURES / "grocery.png").read_bytes())
    assert processed.status_code == 200
    body = processed.json()
    assert body["currency"] == currency
    assert body["date_needs_review"] is True
    details = conversion_request(body["review_token"], manual_rate="33.456")
    assert http.post("/api/receipts/convert", json={**details, "original_currency": currency}).status_code == 422
    result = http.post("/api/receipts/convert", json=details)
    assert result.status_code == 200
    assert result.json()["converted_amount"] == "1823.35"
    assert not path.exists()


@pytest.mark.parametrize("fixture_name", ["grocery.png", "fuel.jpg"])
def test_process_validates_actual_format_and_does_not_save(client, recognizer, monkeypatch, fixture_name):
    http, expense_path = client
    storage_dependency = Mock(side_effect=AssertionError("Processing must not access storage."))
    monkeypatch.setitem(app.dependency_overrides, get_expense_storage, storage_dependency)
    result = upload(http, (FIXTURES / fixture_name).read_bytes(), "mislabeled.gif", "text/plain")

    assert result.status_code == 200
    receipt = result.json()
    assert receipt.pop("review_token")
    verification = receipt.pop("financial_verification")
    assert verification["status"] == "inconclusive"
    assert verification["payable_amount"] == "950.00"
    assert receipt == {
        "merchant": "Alder Kite Market",
        "date": "2026-12-05",
        "amount": "950.00",
        "currency": "INR",
        "foreign_only": False,
        "suggested_category": "Food",
        "warnings": [],
        "conversion_enabled": False,
        "supported_currencies": list(SUPPORTED_CURRENCIES),
        "date_needs_review": False,
    }
    recognizer.recognize.assert_called_once()
    storage_dependency.assert_not_called()
    assert not expense_path.parent.exists()


@pytest.mark.parametrize("status", FINANCIAL_RECEIPTS)
def test_process_returns_financial_verification_without_rates_or_storage(client, recognizer, reference_provider, status):
    http, path = client
    recognizer.recognize.return_value = OCRResult(tuple(OCRLine(line) for line in FINANCIAL_RECEIPTS[status]))
    response = upload(http, (FIXTURES / "grocery.png").read_bytes())
    assert response.status_code == 200
    receipt = response.json()
    result = receipt["financial_verification"]
    assert result["status"] == status
    assert result["currency"] == "INR"
    assert result["payable_amount"] == receipt["amount"] == ("110.00" if status == "mismatch" else "113.00")
    assert result["expected_amount"] == (None if status == "inconclusive" else "113.00")
    assert result["difference"] == {"consistent": "0.00", "mismatch": "-3.00", "inconclusive": None}[status]
    assert result["components"][0] == {"kind": "subtotal", "label": "Subtotal", "amount": "100.00", "currency": "INR"}
    assert "raw_text" not in receipt
    recognizer.recognize.assert_called_once()
    reference_provider.assert_not_called()
    assert not path.exists()

    if status == "mismatch":
        reviewed = {**REVIEWED, "review_token": receipt["review_token"], "amount": receipt["amount"], "amount_source": "ocr"}
        denied = http.post("/api/receipts/confirm", json={**reviewed, "inr_confirmed": False})
        assert denied.status_code == 422
        assert not path.exists()
        confirmed = http.post("/api/receipts/confirm", json=reviewed)
        assert confirmed.status_code == 201
        assert rows(path) == [HEADER, ["2026-12-05", "Food", "110.00", REVIEWED["merchant"]]]


def test_unexpected_financial_verification_failure_is_logged_without_breaking_processing(
    client, recognizer, monkeypatch, caplog,
):
    from backend.receipts import service

    http, path = client
    sensitive = ("SYNTHETIC RAW OCR CUSTOMER", "private.person@example.test", "INR 4271.83")

    def raise_verifier_error(*args):
        try:
            raise ValueError(sensitive[0])
        except ValueError as cause:
            raise RuntimeError(" ".join(sensitive[1:])) from cause

    fail = Mock(side_effect=raise_verifier_error)
    monkeypatch.setattr(service, "verify_financial_consistency", fail)
    response = upload(http, (FIXTURES / "grocery.png").read_bytes())
    assert response.status_code == 200
    receipt = response.json()
    assert receipt["amount"] == "950.00"
    assert receipt["financial_verification"]["status"] == "inconclusive"
    assert all(value not in response.text and value not in caplog.text for value in sensitive)
    records = [record for record in caplog.records if record.name == service.__name__]
    assert [record.getMessage() for record in records] == ["Receipt financial verification failed."]
    assert records[0].exc_info is None
    assert records[0].stack_info is None
    fail.assert_called_once()
    recognizer.recognize.assert_called_once()
    assert not path.exists()


def test_incomplete_processing_returns_editable_missing_values(client, recognizer):
    http, expense_path = client
    recognizer.recognize.return_value = OCRResult()
    result = upload(http, (FIXTURES / "grocery.png").read_bytes())

    assert result.status_code == 200
    receipt = result.json()
    assert receipt["merchant"] is receipt["date"] is receipt["amount"] is receipt["currency"] is None
    assert receipt["suggested_category"] == "Uncategorized"
    assert len(receipt["warnings"]) == 3
    assert "raw_text" not in receipt
    assert not expense_path.exists()


def test_foreign_currency_remains_identified_for_review(client, recognizer):
    http, expense_path = client
    recognizer.recognize.return_value = OCRResult((OCRLine("Alder Kite Market"), OCRLine("Total USD 9.50")))
    result = upload(http, (FIXTURES / "grocery.png").read_bytes())

    assert result.status_code == 200
    assert result.json()["currency"] == "USD"
    assert result.json()["amount"] == "9.50"
    assert any("USD" in warning for warning in result.json()["warnings"])
    assert not expense_path.exists()


@pytest.mark.parametrize("currency", ["INR", "CHF"])
def test_conflicting_payables_require_manually_reviewed_amount(client, recognizer, currency):
    http, path = client
    recognizer.recognize.return_value = OCRResult(tuple(OCRLine(line) for line in (
        "Alder Kite Market", "Date: 2026-12-05", f"Total {currency} 500.00", f"Total {currency} 550.00",
    )))
    response = upload(http, (FIXTURES / "grocery.png").read_bytes())
    assert response.status_code == 200
    receipt = response.json()
    assert (receipt["amount"], receipt["currency"], receipt["foreign_only"]) == (None, currency, currency != "INR")
    assert any("amount is ambiguous" in warning for warning in receipt["warnings"])
    verification = receipt["financial_verification"]
    assert (verification["status"], verification["currency"], verification["payable_amount"]) == (
        "inconclusive", currency, None,
    )

    reviewed = {**REVIEWED, "review_token": receipt["review_token"]}
    for changes, code in (
        ({"amount_source": "ocr"}, "manual_inr_required"),
        ({"amount": None}, "invalid_confirmation"),
        ({"amount": "0.00"}, "invalid_confirmation"),
        ({"inr_confirmed": False}, "invalid_confirmation"),
    ):
        response = http.post("/api/receipts/confirm", json={**reviewed, **changes})
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == code
        assert not path.exists()

    assert http.post("/api/receipts/confirm", json=reviewed).status_code == 201
    assert rows(path) == [HEADER, ["2026-12-05", "Food", "950.00", "Alder Kite Market"]]


def test_swiss_receipt_requires_a_separate_confirmed_manual_inr_amount(client, recognizer):
    http, expense_path = client
    recognizer.recognize.return_value = OCRResult(tuple(OCRLine(line) for line in (
        "Alpine House", "Silver Ridge", "30.07.2007", "Total CHF 54.50", "Equivalent EUR 36.33",
    )))
    processed = upload(http, (FIXTURES / "grocery.png").read_bytes())
    assert processed.status_code == 200
    extracted = processed.json()
    assert (extracted["currency"], extracted["amount"]) == ("CHF", "54.50")
    assert not expense_path.exists()
    reviewed = {
        **REVIEWED, "merchant": "Alpine House", "date": "2007-07-30",
        "amount": "54.50", "review_token": extracted["review_token"],
    }
    token = reviewed["review_token"]
    tampered = ("0" if token[0] != "0" else "1") + token[1:]
    for changes, code in (
        ({"currency": "CHF"}, "invalid_confirmation"),
        ({"amount_source": "ocr"}, "manual_inr_required"),
        ({"amount_source": "ocr", "amount": "4500.00"}, "manual_inr_required"),
        ({"amount": "054.5000"}, "manual_inr_required"),
        ({"amount": "4500.00", "inr_confirmed": False}, "invalid_confirmation"),
        ({"amount": "4500.00", "review_token": tampered}, "invalid_review"),
    ):
        result = http.post("/api/receipts/confirm", json={**reviewed, **changes})
        assert result.status_code == 422
        assert result.json()["detail"]["code"] == code
        assert not expense_path.exists()

    result = http.post("/api/receipts/confirm", json={**reviewed, "amount": "4500.00"})
    assert result.status_code == 201
    assert rows(expense_path) == [HEADER, ["2007-07-30", "Food", "4500.00", "Alpine House"]]


@pytest.mark.parametrize(("total", "value", "ocr_status"), [
    ("Total INR 54.50", "54.50", 201),
    ("Total 54.50", "54.50", 422),
    ("Total 54.50", "54.51", 422),
    ("Total $54.50", "54.50", 422),
    ("Total CHF 54.50 / EUR 36.33", "54.50", 422),
    ("Total", "54.50", 422),
])
def test_unverified_currency_and_missing_amount_confirmation(client, recognizer, total, value, ocr_status):
    http, expense_path = client
    recognizer.recognize.return_value = OCRResult((OCRLine("Alder Kite Market"), OCRLine(total)))
    response = upload(http, (FIXTURES / "grocery.png").read_bytes())
    assert response.status_code == 200
    request = {**REVIEWED, "amount": value, "amount_source": "ocr", "review_token": response.json()["review_token"]}
    result = http.post("/api/receipts/confirm", json={**request, "inr_confirmed": False})
    assert result.status_code == 422
    assert not expense_path.exists()
    result = http.post("/api/receipts/confirm", json=request)
    assert result.status_code == ocr_status
    assert expense_path.exists() == (ocr_status == 201)


@pytest.mark.parametrize(("total", "currency", "can_verify_inr"), [
    ("Total 54.50", None, True),
    ("Total Rs. 54.50", "RS", True),
    ("Total $54.50", "$", False),
    ("Total ¥54.50", "¥", False),
    ("Total INR 54.50 EUR", None, True),
    ("Total CHF 54.50 EUR", None, False),
    ("Total SEK 54.50", "SEK", False),
    ("Total CHF 54.50", "CHF", False),
])
def test_copying_an_extracted_amount_to_inr_requires_original_currency_review(client, recognizer, total, currency, can_verify_inr):
    http, path = client
    recognizer.recognize.return_value = OCRResult((OCRLine("Alder Kite Market"), OCRLine(total)))
    processed = upload(http, (FIXTURES / "grocery.png").read_bytes()).json()
    assert (processed["amount"], processed["currency"]) == ("54.50", currency)
    assert processed["foreign_only"] is not can_verify_inr
    reviewed = {**REVIEWED, "amount": "054.500", "review_token": processed["review_token"]}
    rejected = http.post("/api/receipts/confirm", json=reviewed)
    assert rejected.status_code == 422
    expected_error = "original_currency_required" if can_verify_inr else "manual_inr_required"
    assert rejected.json()["detail"]["code"] == expected_error
    assert not path.exists()
    verified = http.post("/api/receipts/confirm", json={**reviewed, "verified_original_currency": "INR"})
    assert verified.status_code == (201 if can_verify_inr else 422)
    assert path.exists() == can_verify_inr


@pytest.mark.parametrize("data", [b"", b"not an image"])
def test_empty_or_invalid_images_are_rejected(client, recognizer, data):
    http, _ = client
    result = upload(http, data)

    assert result.status_code == 400
    assert result.json()["detail"]["code"] == "invalid_image"
    recognizer.recognize.assert_not_called()


@pytest.mark.parametrize(("format_name", "size", "status", "code"), [
    ("GIF", (20, 20), 400, "invalid_image"),
    ("PNG", (5000, 4001), 413, "image_too_large"),
])
def test_unsupported_or_oversize_decoded_images(client, recognizer, format_name, size, status, code):
    http, _ = client
    with BytesIO() as stream, Image.new("1", size) as image:
        image.save(stream, format=format_name)
        result = upload(http, stream.getvalue())

    assert result.status_code == status
    assert result.json()["detail"]["code"] == code
    recognizer.recognize.assert_not_called()


@pytest.mark.parametrize("extra_bytes", [1, 128 * 1024])
def test_rejects_oversized_uploads(client, recognizer, extra_bytes):
    http, expense_path = client
    result = upload(http, b"x" * (DEFAULT_MAX_FILE_BYTES + extra_bytes))

    assert result.status_code == 413
    assert result.json()["detail"]["code"] == "upload_too_large"
    recognizer.recognize.assert_not_called()
    assert not expense_path.exists()


def test_processing_requires_exactly_one_image_field(client, recognizer):
    http, _ = client
    file = ("synthetic.png", b"unused", "image/png")
    results = (
        http.post("/api/receipts/process", json={"image": "synthetic"}),
        http.post("/api/receipts/process", files={"other": file}),
        http.post("/api/receipts/process", files=[("image", file), ("image", file)]),
        http.post("/api/receipts/process", files={"image": file}, data={"note": "unused"}),
        http.post("/api/receipts/process", headers={"Content-Type": "multipart/form-data"}),
    )
    assert all(result.status_code == 400 for result in results)
    assert all(result.json()["detail"]["code"] == "invalid_upload" for result in results)
    recognizer.recognize.assert_not_called()


def test_processing_rejects_excess_uploads_before_decoding_and_releases_capacity(client, recognizer):
    http, path = client
    image = (FIXTURES / "grocery.png").read_bytes()
    started = Barrier(3)
    release = Event()

    def pause_ocr(_image):
        started.wait(timeout=10)
        assert release.wait(timeout=10)
        return recognizer.recognize.return_value

    recognizer.recognize.side_effect = pause_ocr
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [pool.submit(upload, http, image) for _ in range(2)]
        try:
            started.wait(timeout=10)
            rejected = upload(http, b"not an image")
            assert rejected.status_code == 503
            assert rejected.json()["detail"]["code"] == "receipt_processing_busy"
            assert recognizer.recognize.call_count == 2
        finally:
            release.set()
        assert all(request.result().status_code == 200 for request in pending)

    recognizer.recognize.side_effect = None
    assert upload(http, b"not an image").status_code == 400
    assert upload(http, image).status_code == 200
    assert not path.exists()


@pytest.mark.parametrize(("route", "limit"), [
    ("convert", "_MAX_CONVERSION_BYTES"), ("confirm", "_MAX_CONFIRMATION_BYTES"),
])
@pytest.mark.parametrize("chunked", [False, True])
def test_receipt_json_limits_reject_before_conversion_or_storage(client, reference_provider, monkeypatch, route, limit, chunked):
    http, path = client
    monkeypatch.setattr(receipt_router, limit, 1024)
    chunks = [b'{"private":"', b"x" * 1024, b'"}']
    response = http.post(
        f"/api/receipts/{route}", headers={"Content-Type": "application/json"},
        content=iter(chunks) if chunked else b"".join(chunks),
    )
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "receipt_request_too_large"
    assert "private" not in response.text
    assert not path.parent.exists()
    reference_provider.assert_not_called()


def test_ocr_failure_is_sanitized(client, recognizer, caplog):
    http, expense_path = client
    recognizer.recognize.side_effect = ReceiptOCRError(r"Private receipt text at C:\mock\private.png")
    result = upload(http, (FIXTURES / "grocery.png").read_bytes())

    assert result.status_code == 503
    assert result.json()["detail"]["code"] == "ocr_failed"
    assert "private" not in (result.text + caplog.text).lower()
    assert not expense_path.exists()


def test_valid_confirmation_normalizes_and_saves_exact_amount(client):
    http, path = client
    request = {
        **REVIEWED,
        "merchant": '  Café   "Alder", 東京  ',
        "category": "  house   supplies ",
        "amount": "950.00000000000000000001",
    }
    result = http.post("/api/receipts/confirm", json=request)
    expected = {
        "merchant": 'Café "Alder", 東京', "category": "House Supplies",
        "date": request["date"], "amount": request["amount"], "currency": "INR",
    }

    assert result.status_code == 201
    assert result.json() == expected
    assert rows(path) == [HEADER, ["2026-12-05", "House Supplies", request["amount"], expected["merchant"]]]
    assert '"Café ""Alder"", 東京"' in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("amount", ["0.0001", "9999999999999998.00"])
def test_plain_decimal_at_reader_boundaries_is_saved_and_read(client, amount):
    http, path = client
    result = http.post("/api/receipts/confirm", json={**REVIEWED, "amount": amount})
    assert result.status_code == 201
    assert rows(path)[1][2] == amount
    data, warnings = clean_amount(check_columns(load_csv(path)))
    assert warnings == []
    assert total_spend(data) == float(amount)


@pytest.mark.parametrize("field", list(REVIEWED))
def test_confirmation_requires_every_field(client, field):
    http, path = client
    result = http.post("/api/receipts/confirm", json={k: v for k, v in REVIEWED.items() if k != field})

    assert result.status_code == 422
    assert result.json()["detail"]["code"] == "invalid_confirmation"
    assert not path.parent.exists()


@pytest.mark.parametrize(("field", "value"), [
    ("date", "2026-02-29"),
    ("date", "2026-12-05T00:00:00"),
    ("date", 1796428800),
    ("date", "2026-1-5"),
    ("amount", "NaN"),
    ("amount", "Infinity"),
    ("amount", "-1.00"),
    ("amount", "0.00"),
    ("amount", "1,000.00"),
    ("amount", "₹100"),
    ("amount", "1e2"),
    ("amount", "0.00001"),
    ("amount", "9999999999999999"),
    ("amount", "10000000000000000"),
    ("amount", 1.2),
    ("amount", True),
    pytest.param("amount", "1." + "0" * csv.field_size_limit(), id="oversized-csv-amount"),
    ("currency", "USD"),
    ("currency", "EUR"),
    ("currency", None),
    ("inr_confirmed", False),
    ("inr_confirmed", 1),
    ("inr_confirmed", "true"),
    ("amount_source", "imported"),
    ("merchant", "  "),
    ("merchant", "  =2+2  "),
    ("merchant", "\u200d =2+2"),
    ("merchant", "Alder\r\nKite"),
    ("merchant", "\tAlder"),
    pytest.param("merchant", "A" * (csv.field_size_limit() + 1), id="oversized-csv-merchant"),
    ("category", "＠Briar"),
    ("category", "+Food"),
    ("category", "-Food"),
    ("category", "Food\x00"),
    ("category", "Food\u202e"),
])
def test_invalid_confirmations_leave_existing_storage_untouched(client, field, value):
    http, path = client
    path.parent.mkdir()
    original = b"Date,Category,Amount,Description\n2026-12-04,Travel,10.00,Wren Station\n"
    path.write_bytes(original)
    result = http.post("/api/receipts/confirm", json={**REVIEWED, field: value})

    assert result.status_code == 422
    assert result.json()["detail"]["code"] == "invalid_confirmation"
    assert path.read_bytes() == original


def test_malformed_json_and_unrecognized_fields_are_sanitized(client, caplog):
    http, path = client
    for result in (
        http.post("/api/receipts/confirm", json={**REVIEWED, "path": "synthetic-private-value"}),
        http.post("/api/receipts/confirm", headers={"Content-Type": "application/json"}, content='{"synthetic-private-value"'),
    ):
        assert result.status_code == 422
        assert "synthetic-private-value" not in result.text
    assert "synthetic-private-value" not in caplog.text
    assert not path.exists()


def test_multiple_confirmations_preserve_existing_rows_and_file_encoding(client):
    http, path = client
    path.parent.mkdir()
    original = '\ufeffDate,Category,Amount,Description\n2026-12-04,Travel,10.00,"Café, Wren"'.encode()
    path.write_bytes(original)
    for merchant in ("Alder Kite Market", "Copper Finch Cafe"):
        reviewed = {**REVIEWED, "merchant": merchant, "review_token": _review_token("INR", Decimal("950.00"))}
        assert http.post("/api/receipts/confirm", json=reviewed).status_code == 201

    assert path.read_bytes().startswith(original)
    assert rows(path) == [
        HEADER,
        ["2026-12-04", "Travel", "10.00", "Café, Wren"],
        ["2026-12-05", "Food", "950.00", "Alder Kite Market"],
        ["2026-12-05", "Food", "950.00", "Copper Finch Cafe"],
    ]


@pytest.mark.parametrize("content", [
    b"",
    b"Category,Date,Amount,Description\n",
    b"Date,Category,Amount,Description,Unexpected\n",
    b"Date,Category,Amount,Description\n2026-12-04,Travel,10.00\n",
    b'Date,Category,Amount,Description\n2026-12-04,Travel,10.00,"unfinished',
    b"Date,Category,Amount,Description\n\xff",
])
def test_incompatible_csv_is_preserved(client, content):
    http, path = client
    path.parent.mkdir()
    path.write_bytes(content)
    result = http.post("/api/receipts/confirm", json=REVIEWED)

    assert result.status_code == 409
    assert result.json()["detail"]["code"] == "invalid_expense_csv"
    assert path.read_bytes() == content
    assert list(path.parent.iterdir()) == [path]


def test_storage_failure_does_not_report_success_or_leave_partial_data(client, monkeypatch, caplog):
    http, path = client
    path.parent.mkdir()
    original = b"Date,Category,Amount,Description\n"
    path.write_bytes(original)

    def fail_replace(*args):
        raise PermissionError(r"C:\mock\private.csv is locked")

    with monkeypatch.context() as failure:
        failure.setattr(storage_module.os, "replace", fail_replace)
        result = http.post("/api/receipts/confirm", json=REVIEWED)

    assert result.status_code == 503
    assert result.json()["detail"]["code"] == "storage_failed"
    assert "private" not in (result.text + caplog.text).lower()
    assert path.read_bytes() == original
    assert list(path.parent.iterdir()) == [path]
    assert http.post("/api/receipts/confirm", json=REVIEWED).status_code == 201
    assert rows(path) == [HEADER, ["2026-12-05", "Food", "950.00", "Alder Kite Market"]]


def test_transient_windows_replace_denial_retries_the_same_expense(client, monkeypatch):
    http, path = client
    replace = storage_module.os.replace
    calls = []

    def temporarily_denied(source, destination):
        calls.append((source, destination))
        if len(calls) < 3:
            error = PermissionError("Synthetic Windows sharing delay.")
            error.winerror = 5
            raise error
        replace(source, destination)

    monkeypatch.setattr(storage_module.os, "replace", temporarily_denied)
    result = http.post("/api/receipts/confirm", json=REVIEWED)

    assert result.status_code == 201
    assert len(calls) == 3
    assert calls[0] == calls[1] == calls[2]
    assert rows(path) == [HEADER, ["2026-12-05", "Food", "950.00", "Alder Kite Market"]]


def test_concurrent_confirmations_share_a_single_header_and_keep_every_row(client):
    http, path = client
    merchants = [f"Synthetic Merchant {number}" for number in range(20)]

    def confirm(merchant):
        return http.post("/api/receipts/confirm", json={
            **REVIEWED, "merchant": merchant, "review_token": _review_token("INR", Decimal("950.00")),
        })

    with ThreadPoolExecutor(max_workers=8) as pool:
        failures = [(response.status_code, response.json()) for response in pool.map(confirm, merchants)
                    if response.status_code != 201]
    assert failures == []

    header, *data = rows(path)
    assert header == HEADER
    assert sorted(row[3] for row in data) == sorted(merchants)
    assert all(row[:3] == ["2026-12-05", "Food", "950.00"] for row in data)
    assert list(path.parent.iterdir()) == [path]


def test_csv_is_consumable_by_existing_analysis_and_chatbot(client, monkeypatch):
    from backend.chatbot import tools as chatbot_tools

    http, path = client
    assert http.post("/api/receipts/confirm", json=REVIEWED).status_code == 201
    assert http.post("/api/receipts/confirm", json={
        **REVIEWED, "amount": "12.50", "category": "Travel", "merchant": "Wren Station",
        "review_token": _review_token("INR", Decimal("12.50")),
    }).status_code == 201
    data, amount_warnings = clean_amount(check_columns(load_csv(path)))
    data, category_warnings = clean_category(data)

    assert amount_warnings == category_warnings == []
    assert total_spend(data) == 962.5
    assert spend_by_category(data) == {"Food": 950.0, "Travel": 12.5}

    for attribute, empty in (("_expenses", None), ("_warnings", []), ("_path", None)):
        monkeypatch.setattr(chatbot_tools, attribute, empty)
    assert chatbot_tools.set_expense_file(path) == []
    assert chatbot_tools.get_expenses().equals(data)


def test_storage_publishes_complete_staged_csv(client, monkeypatch):
    http, path = client
    path.parent.mkdir()
    original = b"Date,Category,Amount,Description\n2025-02-11,Travel,12.50,Wren Station"
    path.write_bytes(original)
    replace = storage_module.os.replace
    observed = []

    def observe_replace(source, destination):
        assert source.parent == destination.parent
        assert destination.read_bytes() == original
        observed.extend(rows(source))
        replace(source, destination)

    monkeypatch.setattr(storage_module.os, "replace", observe_replace)
    assert http.post("/api/receipts/confirm", json=REVIEWED).status_code == 201
    assert rows(path) == observed == [
        HEADER,
        ["2025-02-11", "Travel", "12.50", "Wren Station"],
        ["2026-12-05", "Food", "950.00", "Alder Kite Market"],
    ]
    assert list(path.parent.iterdir()) == [path]


def test_repeated_confirmation_returns_original_result_and_chatbot_requires_reload(client, monkeypatch):
    from backend.chatbot import tools as chatbot_tools

    http, path = client
    for attribute, empty in (("_expenses", None), ("_warnings", []), ("_path", None)):
        monkeypatch.setattr(chatbot_tools, attribute, empty)

    saved = http.post("/api/receipts/confirm", json=REVIEWED)
    assert saved.status_code == 201
    assert chatbot_tools.set_expense_file(path) == []
    assert total_spend(chatbot_tools.get_expenses()) == 950

    assert http.post("/api/receipts/confirm", json=REVIEWED).json() == saved.json()
    normalized_retry = {**REVIEWED, "amount": "0950.000", "merchant": " Alder   Kite Market ", "category": " food "}
    repeat = http.post("/api/receipts/confirm", json=normalized_retry)
    assert repeat.status_code == 201
    assert repeat.json() == saved.json()
    assert rows(path) == [HEADER, ["2026-12-05", "Food", "950.00", "Alder Kite Market"]]

    new_review = {**REVIEWED, "review_token": _review_token("INR", Decimal("950.00"))}
    assert http.post("/api/receipts/confirm", json=new_review).status_code == 201
    assert total_spend(load_csv(path)) == 1900
    assert total_spend(chatbot_tools.get_expenses()) == 950
    assert chatbot_tools.set_expense_file(path) == []
    assert total_spend(chatbot_tools.get_expenses()) == 1900


def test_concurrent_identical_confirmations_append_one_row(client):
    http, path = client
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: http.post("/api/receipts/confirm", json=REVIEWED), range(8)))
    assert all(response.status_code == 201 and response.json() == results[0].json() for response in results)
    assert rows(path) == [HEADER, ["2026-12-05", "Food", "950.00", "Alder Kite Market"]]


@pytest.mark.parametrize("changes", [
    {"amount": "12.50"}, {"merchant": "Wren Station"}, {"category": "Travel"}, {"date": "2026-12-06"},
])
def test_consumed_confirmation_rejects_changed_details(client, changes):
    http, path = client
    assert http.post("/api/receipts/confirm", json=REVIEWED).status_code == 201
    response = http.post("/api/receipts/confirm", json={**REVIEWED, **changes})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "confirmation_conflict"
    assert len(rows(path)) == 2


def test_tampered_review_cannot_replay_a_saved_confirmation(client):
    http, path = client
    assert http.post("/api/receipts/confirm", json=REVIEWED).status_code == 201
    token = REVIEWED["review_token"]
    tampered = token[:-1] + ("0" if token[-1] != "0" else "1")
    response = http.post("/api/receipts/confirm", json={**REVIEWED, "review_token": tampered})
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "invalid_review"
    assert len(rows(path)) == 2


def test_identical_uploads_receive_separate_saveable_review_identities(client, recognizer):
    http, path = client
    image = (FIXTURES / "grocery.png").read_bytes()
    processed = [upload(http, image) for _ in range(2)]
    assert all(response.status_code == 200 for response in processed)
    first, second = (response.json() for response in processed)
    tokens = [first.pop("review_token"), second.pop("review_token")]
    assert first == second
    assert tokens[0] != tokens[1]
    for token in tokens:
        assert http.post("/api/receipts/confirm", json={**REVIEWED, "review_token": token}).status_code == 201
    header, first_row, second_row = rows(path)
    assert header == HEADER
    assert first_row == second_row


def test_confirmation_capacity_keeps_valid_retries_and_expired_reviews_stay_unusable(client, monkeypatch):
    http, path = client
    now = 1000
    monkeypatch.setattr(receipt_router, "monotonic", lambda: now)
    monkeypatch.setattr(storage_module, "monotonic", lambda: now)
    monkeypatch.setattr(storage_module, "_MAX_CONFIRMATIONS", 1)
    monkeypatch.setattr(storage_module, "_CONFIRMATIONS", {})
    first = {**REVIEWED, "review_token": _review_token("INR", Decimal("950.00"))}
    saved = http.post("/api/receipts/confirm", json=first)
    assert saved.status_code == 201
    now += 1
    waiting = {**REVIEWED, "review_token": _review_token("INR", Decimal("950.00"))}
    full = http.post("/api/receipts/confirm", json=waiting)
    assert full.status_code == 503
    assert full.json()["detail"]["code"] == "confirmation_busy"
    assert http.post("/api/receipts/confirm", json=first).json() == saved.json()
    assert len(rows(path)) == 2

    now += receipt_router._REVIEW_TTL - 1
    assert http.post("/api/receipts/confirm", json=waiting).status_code == 201
    expired = http.post("/api/receipts/confirm", json=first)
    assert expired.status_code == 422
    assert expired.json()["detail"]["code"] == "review_expired"
    with monkeypatch.context() as before_lock:
        before_lock.setattr(receipt_router, "monotonic", lambda: now - 1)
        assert http.post("/api/receipts/confirm", json=first).json()["detail"]["code"] == "review_expired"
    assert len(rows(path)) == 3


def test_confirmation_retry_is_scoped_to_the_resolved_csv_path(client, monkeypatch):
    http, path = client
    first = http.post("/api/receipts/confirm", json=REVIEWED)
    assert first.status_code == 201
    monkeypatch.setenv("EXPENSE_CSV_PATH", str(path.parent / "unused" / ".." / path.name))
    same = http.post("/api/receipts/confirm", json=REVIEWED)
    assert same.status_code == 201
    assert same.json() == first.json()
    assert len(rows(path)) == 2

    other_path = path.with_name("other.csv")
    monkeypatch.setenv("EXPENSE_CSV_PATH", str(other_path))
    other = http.post("/api/receipts/confirm", json={**REVIEWED, "category": "Travel"})
    assert other.status_code == 201
    assert rows(other_path) == [HEADER, ["2026-12-05", "Travel", "950.00", "Alder Kite Market"]]
    assert len(rows(path)) == 2


def test_storage_defaults_to_provisional_runtime_path(monkeypatch):
    monkeypatch.delenv("EXPENSE_CSV_PATH", raising=False)
    assert ReceiptExpenseStorage.from_config().path == FIXTURES.parent / "runtime" / "expenses.csv"


@pytest.mark.skipif(os.getenv("RUN_RECEIPT_OCR_SMOKE") != "1", reason="Enable local synthetic receipt OCR.")
def test_real_ocr_review_and_confirmation(client, monkeypatch):
    from backend.chatbot import tools as chatbot_tools

    http, path = client
    processed = upload(http, (FIXTURES / "grocery.png").read_bytes())
    assert processed.status_code == 200
    extracted = processed.json()
    assert extracted["merchant"].casefold() == "alder kite market"
    assert extracted["date"] == "2026-12-05"
    assert extracted["amount"] == "950.00"
    assert extracted["suggested_category"] == "Food"
    assert not path.exists()

    confirmed = http.post("/api/receipts/confirm", json={
        "merchant": "Alder Kite Market Reviewed",
        "date": extracted["date"],
        "amount": extracted["amount"],
        "category": "House Supplies",
        "currency": "INR",
        "inr_confirmed": True,
        "amount_source": "manual",
        "verified_original_currency": "INR",
        "review_token": extracted["review_token"],
    })
    assert confirmed.status_code == 201
    assert rows(path) == [HEADER, ["2026-12-05", "House Supplies", "950.00", "Alder Kite Market Reviewed"]]
    data, warnings = clean_amount(check_columns(load_csv(path)))
    assert warnings == []
    assert total_spend(data) == 950.0
    assert spend_by_category(data) == {"House Supplies": 950.0}
    for attribute in ("_expenses", "_warnings", "_path"):
        monkeypatch.setattr(chatbot_tools, attribute, getattr(chatbot_tools, attribute))
    assert chatbot_tools.set_expense_file(path) == []
    assert chatbot_tools.get_expenses().equals(data)
