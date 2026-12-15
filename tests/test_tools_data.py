"""Tests for the data layer the chatbot tools read from.

The expected numbers were calculated by hand from the CSV, not taken
from the functions being tested.
"""

import pytest

from backend.analysis.metrics import spend_by_category, total_spend
from backend.analysis.processor import InvalidExpenseFile
from backend.chatbot.tools import add_expense, get_expenses, set_expense_file

CLEAN_FILE = "data/test_data/01_nov_clean.csv"
EMPTY_FILE = "data/test_data/08_empty_only_header.csv"
WRONG_NAMES_FILE = "data/test_data/11_wrong_column_names.csv"
MISSING_COLUMN_FILE = "data/test_data/12_missing_column.csv"


def test_clean_file_loads_every_row():
    set_expense_file(CLEAN_FILE)
    assert len(get_expenses()) == 45


def test_total_matches_hand_calculation():
    set_expense_file(CLEAN_FILE)
    assert total_spend(get_expenses()) == 55610


def test_food_total_matches_hand_calculation():
    set_expense_file(CLEAN_FILE)
    assert spend_by_category(get_expenses())["Food"] == 9390


def test_missing_column_is_rejected():
    with pytest.raises(InvalidExpenseFile, match="Missing columns: Description"):
        set_expense_file(MISSING_COLUMN_FILE)


def test_wrong_column_names_are_rejected():
    with pytest.raises(InvalidExpenseFile, match="Missing columns: Category, Amount, Description"):
        set_expense_file(WRONG_NAMES_FILE)


def test_header_only_file_is_rejected():
    with pytest.raises(InvalidExpenseFile, match="No expenses found"):
        set_expense_file(EMPTY_FILE)


def test_bad_file_keeps_previous_data():
    set_expense_file(CLEAN_FILE)
    with pytest.raises(InvalidExpenseFile):
        set_expense_file(EMPTY_FILE)
    assert len(get_expenses()) == 45


def test_added_expense_appears_in_totals(tmp_path):
    copy = tmp_path / "expenses.csv"
    copy.write_bytes(open("data/test_data/01_nov_clean.csv", "rb").read())
    set_expense_file(copy)
    before = total_spend(get_expenses())
    add_expense("20-Nov", "Food", 250, "Receipt: Cafe")
    assert total_spend(get_expenses()) == before + 250
    assert spend_by_category(get_expenses())["Food"] >= 250


def test_add_expense_rejects_bad_amount(tmp_path):
    copy = tmp_path / "expenses.csv"
    copy.write_bytes(open("data/test_data/01_nov_clean.csv", "rb").read())
    set_expense_file(copy)
    with pytest.raises(InvalidExpenseFile):
        add_expense("20-Nov", "Food", "abc")
