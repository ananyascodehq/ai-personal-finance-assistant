import csv
import os
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.analysis.metrics import spend_by_category, total_spend
from backend.analysis.processor import check_columns, clean_amount, clean_category, load_csv
from backend.main import app
from backend.receipts import storage as storage_module
from backend.receipts.image_processor import DEFAULT_MAX_FILE_BYTES
from backend.receipts.ocr_engine import OCRLine, OCRResult, ReceiptOCRError
from backend.receipts.router import _review_token, get_expense_storage, get_receipt_service
from backend.receipts.service import ReceiptProcessingService
from backend.receipts.storage import ReceiptExpenseStorage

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


@pytest.mark.parametrize("fixture_name", ["grocery.png", "fuel.jpg"])
def test_process_validates_actual_format_and_does_not_save(client, recognizer, monkeypatch, fixture_name):
    http, expense_path = client
    storage_dependency = Mock(side_effect=AssertionError("Processing must not access storage."))
    monkeypatch.setitem(app.dependency_overrides, get_expense_storage, storage_dependency)
    result = upload(http, (FIXTURES / fixture_name).read_bytes(), "mislabeled.gif", "text/plain")

    assert result.status_code == 200
    receipt = result.json()
    assert receipt.pop("review_token")
    assert receipt == {
        "merchant": "Alder Kite Market",
        "date": "2026-12-05",
        "amount": "950.00",
        "currency": "INR",
        "suggested_category": "Food",
        "warnings": [],
    }
    recognizer.recognize.assert_called_once()
    storage_dependency.assert_not_called()
    assert not expense_path.parent.exists()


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
    ("Total 54.50", "54.50", 201),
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
        assert http.post("/api/receipts/confirm", json={**REVIEWED, "merchant": merchant}).status_code == 201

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

    monkeypatch.setattr(storage_module.os, "replace", fail_replace)
    result = http.post("/api/receipts/confirm", json=REVIEWED)

    assert result.status_code == 503
    assert result.json()["detail"]["code"] == "storage_failed"
    assert "private" not in (result.text + caplog.text).lower()
    assert path.read_bytes() == original
    assert list(path.parent.iterdir()) == [path]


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
        return http.post("/api/receipts/confirm", json={**REVIEWED, "merchant": merchant})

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
        "amount_source": "ocr",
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
