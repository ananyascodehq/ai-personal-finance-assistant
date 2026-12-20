import shutil
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.analysis.analyze import analyze_file
from backend.analysis.metrics import total_spend
from backend.analysis.processor import InvalidExpenseFile
from backend.chatbot.tools import add_receipt, get_expenses, set_expense_file

DATA = Path(__file__).resolve().parent.parent / "data" / "test_data"


@pytest.fixture
def working_copy(tmp_path):
    """A throwaway copy, so the real test file is never changed."""
    copy = tmp_path / "expenses.csv"
    shutil.copy(DATA / "01_nov_clean.csv", copy)
    set_expense_file(copy)
    yield copy
    set_expense_file()  # put the chatbot back on its default file


def receipt(**changes):
    values = {
        "merchant": "Big Bazaar",
        "date": date(2026, 11, 5),
        "amount": Decimal("1250.50"),
        "category": "groceries",
    }
    values.update(changes)
    return SimpleNamespace(**values)


def test_chatbot_and_dashboard_agree_after_a_receipt(working_copy):
    before = analyze_file(working_copy)["total"]
    add_receipt(receipt())
    chatbot_total = total_spend(get_expenses())
    dashboard = analyze_file(working_copy)
    assert dashboard["transactions"] == 46
    assert dashboard["total"] == pytest.approx(chatbot_total)
    assert dashboard["total"] == pytest.approx(before + 1250.5)
    assert dashboard["by_category"]["Groceries"] == pytest.approx(1250.5)


def test_receipt_without_a_date_is_rejected_and_nothing_is_saved(working_copy):
    before = working_copy.read_bytes()
    with pytest.raises(InvalidExpenseFile):
        add_receipt(receipt(date=None))
    assert working_copy.read_bytes() == before
    assert analyze_file(working_copy)["transactions"] == 45


def test_receipt_without_an_amount_is_rejected(working_copy):
    with pytest.raises(InvalidExpenseFile):
        add_receipt(receipt(amount=None))
    assert analyze_file(working_copy)["transactions"] == 45