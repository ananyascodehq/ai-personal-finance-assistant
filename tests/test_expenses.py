import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from backend.analysis.analyze import analyze_expenses
from backend.analysis.expenses import add_expenses, receipt_to_row
from backend.analysis.metrics import spending_on, total_spend
from backend.analysis.processor import load_and_clean

DATA = Path(__file__).resolve().parent.parent / "data" / "test_data"


def load(name):
    df, _ = load_and_clean(DATA / name)
    return df


def receipt(**changes):
    values = {
        "merchant": "Big Bazaar",
        "date": date(2026, 11, 5),
        "amount": Decimal("1250.50"),
        "category": "groceries",
    }
    values.update(changes)
    return SimpleNamespace(**values)


def test_receipt_becomes_a_row():
    assert receipt_to_row(receipt()) == {
        "Date": "2026-11-05",
        "Category": "groceries",
        "Amount": 1250.5,
        "Description": "Big Bazaar",
    }


def test_missing_category_defaults_to_uncategorized():
    assert receipt_to_row(receipt(category=None))["Category"] == "Uncategorized"


def test_added_receipt_changes_the_totals():
    df = load("03_doc_example.csv")
    new_df, warnings = add_expenses(df, [receipt_to_row(receipt())])
    assert warnings == []
    assert len(new_df) == len(df) + 1
    assert total_spend(new_df) == 3250.0 + 1250.5
    assert spending_on(new_df, "Groceries") == 1250.5


def test_result_stays_sorted_by_date():
    df = load("03_doc_example.csv")
    new_df, _ = add_expenses(df, [receipt_to_row(receipt(date=date(2026, 11, 2)))])
    assert new_df["Date"].is_monotonic_increasing


def test_receipt_without_date_or_amount_is_skipped_with_warning():
    df = load("03_doc_example.csv")
    rows = [receipt_to_row(receipt(date=None)), receipt_to_row(receipt(amount=None))]
    new_df, warnings = add_expenses(df, rows)
    assert len(new_df) == len(df)
    assert len(warnings) == 2


def test_works_when_there_is_no_data_yet():
    df = load("08_empty_only_header.csv")
    new_df, _ = add_expenses(df, [receipt_to_row(receipt())])
    assert len(new_df) == 1


def test_original_data_is_not_changed():
    df = load("03_doc_example.csv")
    add_expenses(df, [receipt_to_row(receipt())])
    assert len(df) == 3


def test_full_analysis_works_after_adding_a_receipt():
    df = load("01_nov_clean.csv")
    new_df, _ = add_expenses(df, [receipt_to_row(receipt())])
    result = analyze_expenses(new_df)
    assert result["transactions"] == 46
    json.dumps(result, allow_nan=False)