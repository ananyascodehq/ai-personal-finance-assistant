from pathlib import Path

from backend.analysis.metrics import (
    highest_category,
    spend_by_category,
    top_categories,
    total_spend,
    unusual_expenses,
)
from backend.analysis.processor import check_columns, clean_amount, load_csv

DATA = Path(__file__).resolve().parent.parent / "data" / "test_data"


def load(name):
    df, _ = clean_amount(check_columns(load_csv(DATA / name)))
    return df


def test_total_spend_doc_example():
    assert total_spend(load("03_doc_example.csv")) == 3250.0


def test_spend_by_category_is_sorted_highest_first():
    result = spend_by_category(load("03_doc_example.csv"))
    assert list(result) == ["Shopping", "Travel", "Food"]
    assert result["Shopping"] == 2200.0


def test_top_categories_returns_three_with_percent():
    top = top_categories(load("01_nov_clean.csv"))
    assert len(top) == 3
    assert top[0]["category"] == "Shopping"
    assert top[0]["percent"] == 38.5


def test_highest_category_single_winner():
    result = highest_category(load("03_doc_example.csv"))
    assert result == {"categories": ["Shopping"], "amount": 2200.0}


def test_highest_category_tie_returns_both():
    result = highest_category(load("07_tie_highest_category.csv"))
    assert set(result["categories"]) == {"Food", "Travel"}
    assert result["amount"] == 1000.0


def test_empty_file_does_not_crash():
    df = load("08_empty_only_header.csv")
    assert total_spend(df) == 0.0
    assert spend_by_category(df) == {}
    assert highest_category(df)["categories"] == []
    assert unusual_expenses(df) == []


def test_unusual_expenses_finds_the_planted_outliers():
    result = unusual_expenses(load("01_nov_clean.csv"))
    assert [item["amount"] for item in result] == [14000.0, 9500.0, 3800.0]
    assert "reason" in result[0]


def test_unusual_expenses_none_when_all_amounts_equal():
    assert unusual_expenses(load("09_all_same_amount.csv")) == []