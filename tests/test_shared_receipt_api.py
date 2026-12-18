"""Receipt route composition in the shared application, using isolated storage."""

import csv
from pathlib import Path
from unittest.mock import Mock

from fastapi.testclient import TestClient

from backend import api
from backend.analysis.api import app as analysis_app
from backend.receipts.currency import ReceiptCurrencyConverter
from backend.receipts.ocr_engine import OCRLine, OCRResult
from backend.receipts.router import get_currency_converter, get_receipt_service
from backend.receipts.service import ReceiptProcessingService


def test_shared_application_exposes_all_routes():
    assert api.app is analysis_app
    with TestClient(api.app) as client:
        assert client.get("/health").json() == {"status": "ok"}
        paths = client.get("/openapi.json").json()["paths"]
    assert "get" in paths["/health"]
    assert "get" in paths["/api/expenses/analysis"]
    for path in ("/analyze", "/api/chat", "/api/upload", "/api/receipts/process",
                 "/api/receipts/convert", "/api/receipts/confirm"):
        assert "post" in paths[path]


def test_shared_receipt_routes_save_reviewed_inr_once(tmp_path, monkeypatch):
    path = tmp_path / "expenses.csv"
    prior = b"Date,Category,Amount,Description\n2007-07-29,Travel,10.00,Wren Station\n"
    path.write_bytes(prior)
    monkeypatch.setenv("EXPENSE_CSV_PATH", str(path))
    ocr = Mock()
    ocr.recognize.return_value = OCRResult(tuple(OCRLine(line) for line in (
        "Alpine House", "30.07.2007", "Total CHF 12.50",
    )))
    service = ReceiptProcessingService(ocr)
    converter = ReceiptCurrencyConverter(enabled=False)
    monkeypatch.setitem(api.app.dependency_overrides, get_receipt_service, lambda: service)
    monkeypatch.setitem(api.app.dependency_overrides, get_currency_converter, lambda: converter)
    image = (Path(__file__).resolve().parents[1] / "data/test_receipts/grocery.png").read_bytes()

    with TestClient(api.app) as client:
        reviewed = client.post("/api/receipts/process", files={"image": ("grocery.png", image, "image/png")})
        assert reviewed.status_code == 200
        draft = reviewed.json()
        assert draft["amount"] == "12.50"
        assert draft["currency"] == "CHF"
        assert path.read_bytes() == prior

        conversion = client.post("/api/receipts/convert", json={
            "original_currency": "CHF", "original_amount": "12.50",
            "transaction_date": "2007-07-30", "manual_rate": "90",
            "review_token": draft["review_token"],
        })
        assert conversion.status_code == 200
        converted = conversion.json()
        assert converted["converted_amount"] == "1125.00"
        assert path.read_bytes() == prior

        confirmation = {
            "merchant": "Alpine House", "date": "2007-07-30", "amount": "1125.00",
            "category": "Travel", "currency": "INR", "inr_confirmed": True,
            "amount_source": "manual_rate", "review_token": draft["review_token"],
            "conversion": {key: converted[key] for key in (
                "original_currency", "original_amount", "conversion_token",
            )},
        }
        saved = client.post("/api/receipts/confirm", json=confirmation)
        assert saved.status_code == 201
        repeated = client.post("/api/receipts/confirm", json=confirmation)
        assert repeated.status_code == 201
        assert repeated.json() == saved.json()
        conflict = client.post("/api/receipts/confirm", json={**confirmation, "merchant": "Another shop"})
        assert conflict.status_code == 409
        assert conflict.json()["detail"]["code"] == "confirmation_conflict"
        with path.open(encoding="utf-8", newline="") as stream:
            assert list(csv.reader(stream)) == [
                ["Date", "Category", "Amount", "Description"],
                ["2007-07-29", "Travel", "10.00", "Wren Station"],
                ["2007-07-30", "Travel", "1125.00", "Alpine House"],
            ]

        response = client.post("/analyze", files={"file": ("expenses.csv", path.read_bytes(), "text/csv")})
        assert response.status_code == 200
        assert response.json()["transactions"] == 2
        assert response.json()["total"] == 1135.0
        assert client.get("/api/expenses/analysis").json() == response.json()
