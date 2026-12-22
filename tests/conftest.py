import pytest

from backend import api, expense_storage
from backend.receipts import storage as receipt_storage


@pytest.fixture(autouse=True)
def fresh_rate_limits():
    api._hits.clear()


@pytest.fixture(autouse=True)
def isolated_expense_dataset(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPENSE_CSV_PATH", str(tmp_path / "active" / "expenses.csv"))
    monkeypatch.setattr(expense_storage, "_selected_path", None)
    monkeypatch.setattr(expense_storage, "_current_path", None)
    monkeypatch.setattr(expense_storage, "_generation", 0)
    monkeypatch.setattr(receipt_storage, "_CONFIRMATIONS", {})
