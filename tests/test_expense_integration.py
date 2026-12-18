import csv
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from backend import api, expense_storage
from backend.analysis.metrics import total_spend
from backend.analysis.processor import InvalidExpenseFile, load_and_clean
from backend.chatbot import tools
from backend.receipts.router import _review_token, get_expense_storage, get_receipt_service
from backend.receipts.storage import ReceiptExpenseStorage

HEADER = "Date,Category,Amount,Description\r\n"
SEED = HEADER + "2026-12-01,Travel,100.00,Synthetic seed\r\n"
REPLACEMENT = HEADER + "2026-12-02,Food,50.00,Synthetic replacement\r\n"


@pytest.fixture
def client():
    with TestClient(api.app) as client:
        yield client


def upload(client, content):
    return client.post("/api/upload", files={"file": ("expenses.csv", content, "text/csv")})


def reviewed(amount="950.00"):
    return {
        "merchant": "Synthetic receipt", "date": "2026-12-05", "amount": amount,
        "category": "Food", "currency": "INR", "inr_confirmed": True,
        "amount_source": "manual", "review_token": _review_token("INR", Decimal(amount)),
    }


def confirm(client, review):
    return client.post("/api/receipts/confirm", json=review)


def analysis(client):
    response = client.get("/api/expenses/analysis")
    assert response.status_code == 200
    return response.json()


def test_empty_active_dataset(client):
    result = analysis(client)
    assert result["transactions"] == result["total"] == 0
    assert result["date_range"] == {"start": None, "end": None}
    assert tools.get_expenses().empty
    assert not expense_storage.active_path().exists()
    assert upload(client, HEADER).status_code == 400


def test_normalized_upload_and_confirmation_share_cleaning(client):
    incoming = (
        " description , amount , date , category ,Note\n"
        "NA,1.23456789e6,2026-12-01,None,extra\n"
        ",.50,2026-12-02,,extra\n"
        "Invalid date,12.00,not a date,Food,extra\n"
        "Invalid amount,NaN,2026-12-02,Food,extra\n"
        "Invalid amount,Infinity,2026-12-02,Food,extra\n"
        "Overflow,1e309,2026-12-02,Food,extra\n"
        "Invalid amount,abc100,2026-12-02,Food,extra\n"
        "Currency,Rs 400,2026-12-03,Food,extra\n"
    )
    response = upload(client, incoming)
    assert response.status_code == 200
    assert any("Extra CSV columns" in warning for warning in response.json()["warnings"])
    path = expense_storage.active_path()
    original = path.read_bytes()
    frame = tools.get_expenses()
    assert list(frame["Description"]) == ["NA", "", "Currency"]
    assert list(frame["Category"]) == ["None", "Uncategorized", "Food"]
    assert list(frame["Amount"]) == [1234567.89, 0.50, 400.0]
    assert analysis(client)["total"] == total_spend(frame)

    exact = "1234567.89123456789"
    review = {**reviewed(exact), "merchant": "NA", "category": "None"}
    assert confirm(client, review).status_code == 201
    assert path.read_bytes().startswith(original)
    with path.open(encoding="utf-8", newline="") as stream:
        assert list(csv.reader(stream))[-1] == ["2026-12-05", "None", exact, "NA"]
    assert analysis(client)["transactions"] == 4
    assert analysis(client)["total"] == total_spend(tools.get_expenses())
    assert tools.get_expenses().equals(load_and_clean(path)[0])


def test_failed_upload_and_failed_replacement_preserve_review_and_data(client, monkeypatch):
    assert upload(client, SEED).status_code == 200
    path = expense_storage.active_path()
    before = path.read_bytes()
    review = reviewed()
    for invalid in ("wrong,columns\n1,2\n", HEADER + "2026-12-01,Food,NaN,bad\n",
                    HEADER + '2026-12-01,Food,10,"unterminated', HEADER + "2026-12-01,Food,10\n"):
        assert upload(client, invalid).status_code == 400
        assert path.read_bytes() == before
        assert total_spend(tools.get_expenses()) == 100

    with monkeypatch.context() as failure:
        failure.setattr(expense_storage, "_replace_file", Mock(side_effect=OSError("synthetic failure")))
        assert upload(client, REPLACEMENT).status_code == 503
        assert path.read_bytes() == before
        assert analysis(client)["total"] == 100
    assert confirm(client, review).status_code == 201
    assert analysis(client)["total"] == 1050
    assert list(path.parent.iterdir()) == [path]


def test_replacement_invalidates_old_review_and_saved_retry(client):
    assert upload(client, SEED).status_code == 200
    saved, waiting = reviewed(), reviewed()
    assert confirm(client, saved).status_code == 201
    assert upload(client, REPLACEMENT).status_code == 200
    path = expense_storage.active_path()
    before = path.read_bytes()
    for old_review in (waiting, saved):
        response = confirm(client, old_review)
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "dataset_changed"
    conversion = client.post("/api/receipts/convert", json={
        "original_currency": "CHF", "original_amount": "10", "manual_rate": "80",
        "transaction_date": "2026-12-05", "review_token": waiting["review_token"],
    })
    assert conversion.status_code == 409
    assert path.read_bytes() == before
    assert confirm(client, reviewed()).status_code == 201
    assert analysis(client)["total"] == 1000


def test_upload_during_ocr_binds_review_to_original_dataset(client, monkeypatch):
    assert upload(client, SEED).status_code == 200
    entered, release = Event(), Event()

    def paused_ocr(data):
        from backend.receipts.schemas import ExtractedReceipt
        entered.set()
        assert release.wait(10)
        return ExtractedReceipt(merchant="Synthetic receipt", amount=Decimal("950.00"), currency="INR")

    monkeypatch.setitem(api.app.dependency_overrides, get_receipt_service, lambda: Mock(process=paused_ocr))
    image = (Path(__file__).resolve().parents[1] / "data/test_receipts/grocery.png").read_bytes()
    with ThreadPoolExecutor(max_workers=2) as pool:
        process = pool.submit(client.post, "/api/receipts/process", files={"image": ("grocery.png", image, "image/png")})
        try:
            assert entered.wait(10)
            assert upload(client, REPLACEMENT).status_code == 200
        finally:
            release.set()
        response = process.result(timeout=10)
    assert response.status_code == 200
    old = {**reviewed(), "review_token": response.json()["review_token"]}
    assert confirm(client, old).json()["detail"]["code"] == "dataset_changed"
    assert analysis(client)["total"] == 50


@pytest.mark.parametrize("upload_first", [True, False])
def test_upload_and_confirmation_serialized(client, monkeypatch, upload_first):
    assert upload(client, SEED).status_code == 200
    review = reviewed()
    entered, release, second_started = Event(), Event(), Event()
    replace = expense_storage._replace_file

    def paused_replace(staged, path):
        if not entered.is_set():
            entered.set()
            assert release.wait(10)
        replace(staged, path)

    monkeypatch.setattr(expense_storage, "_replace_file", paused_replace)
    first_action = (lambda: upload(client, REPLACEMENT)) if upload_first else (lambda: confirm(client, review))
    second_action = (lambda: confirm(client, review)) if upload_first else (lambda: upload(client, REPLACEMENT))

    if upload_first:
        def storage_dependency():
            second_started.set()
            return ReceiptExpenseStorage.from_config()
        monkeypatch.setitem(api.app.dependency_overrides, get_expense_storage, storage_dependency)
    else:
        replace_expenses = api.replace_expenses

        def upload_dependency(content):
            second_started.set()
            return replace_expenses(content)
        monkeypatch.setattr(api, "replace_expenses", upload_dependency)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(first_action)
        try:
            assert entered.wait(10)
            second_future = pool.submit(second_action)
            assert second_started.wait(10)
        finally:
            release.set()
        assert first.result(timeout=10).status_code == (200 if upload_first else 201)
        assert second_future.result(timeout=10).status_code == (409 if upload_first else 200)
    assert expense_storage.active_path().read_text(encoding="utf-8") == REPLACEMENT.replace("\r\n", "\n")
    assert analysis(client)["total"] == 50


def test_confirmation_retry_survives_reader_failure(client, monkeypatch):
    assert upload(client, SEED).status_code == 200
    review = reviewed()
    active = expense_storage.active_path()
    load = expense_storage.load_and_clean

    def fail_active_read(path):
        if path == active:
            raise InvalidExpenseFile("Synthetic reader failure.")
        return load(path)

    with monkeypatch.context() as failure:
        failure.setattr(expense_storage, "load_and_clean", fail_active_read)
        saved = confirm(client, review)
        assert saved.status_code == 201
        assert client.get("/api/expenses/analysis").status_code == 400
        assert confirm(client, review).json() == saved.json()
    assert analysis(client)["transactions"] == 2
    assert total_spend(tools.get_expenses()) == 1050


def test_unrepresentable_analytics_amounts_are_rejected_before_write(client):
    assert upload(client, SEED).status_code == 200
    path = expense_storage.active_path()
    before = path.read_bytes()
    overflow = HEADER + "2026-12-01,Food,1e308,A\r\n2026-12-02,Food,1e308,B\r\n"
    assert upload(client, overflow).status_code == 400
    assert path.read_bytes() == before

    tiny = HEADER + "2026-12-01,Food,1e-308,Synthetic tiny amount\r\n"
    assert upload(client, tiny).status_code == 200
    before = path.read_bytes()
    result = confirm(client, reviewed())
    assert result.status_code == 409
    assert path.read_bytes() == before


def test_chatbot_writer_reuses_mapping_and_preserves_decimal_amount():
    from datetime import date
    from backend.receipts.schemas import ExtractedReceipt

    receipt = ExtractedReceipt(merchant="NA", date=date(2026, 12, 5),
                               amount=Decimal("1234567.89123456789"), category="None")
    assert tools.add_receipt(receipt) == []
    assert tools.add_expense("2026-12-06", "Food", Decimal("1.23456789E+6")) == []
    with expense_storage.active_path().open(encoding="utf-8", newline="") as stream:
        assert list(csv.reader(stream)) == [
            ["Date", "Category", "Amount", "Description"],
            ["2026-12-05", "None", "1234567.89123456789", "NA"],
            ["2026-12-06", "Food", "1234567.89", ""],
        ]


def test_legacy_runtime_path_selection_and_ambiguity(tmp_path, monkeypatch):
    old = tmp_path / "runtime.csv"
    new = tmp_path / "uploads.csv"
    old.write_bytes(SEED.encode("utf-8"))
    monkeypatch.delenv("EXPENSE_CSV_PATH")
    monkeypatch.setattr(expense_storage, "LEGACY_EXPENSE_FILE", old)
    monkeypatch.setattr(expense_storage, "DEFAULT_EXPENSE_FILE", new)
    assert expense_storage.active_path() == old
    new.write_bytes(REPLACEMENT.encode("utf-8"))
    with pytest.raises(InvalidExpenseFile, match="Multiple runtime"):
        expense_storage.active_path()
    monkeypatch.setenv("EXPENSE_CSV_PATH", str(new))
    assert expense_storage.active_path() == new
    assert total_spend(tools.get_expenses()) == 50
    assert old.read_text(encoding="utf-8") == SEED.replace("\r\n", "\n")


def test_explicit_sample_selection_is_read_only():
    sample = expense_storage.PROJECT_ROOT / "data/test_data/01_nov_clean.csv"
    before = sample.read_bytes()
    tools.set_expense_file(sample)
    with pytest.raises(InvalidExpenseFile, match="read-only"):
        tools.add_expense("2026-12-05", "Food", "100.00", "Synthetic receipt")
    assert sample.read_bytes() == before
