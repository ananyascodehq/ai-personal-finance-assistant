import json
from pathlib import Path

import pytest

from backend.analysis.analyze import analyze_expenses, analyze_file
from backend.analysis.metrics import (
    category_details,
    filter_expenses,
    summary_stats,
    top_expenses,
    total_spend,
    weekday_spending,
)
from backend.analysis.processor import InvalidExpenseFile, load_and_clean

DATA = Path(__file__).resolve().parent.parent / "data" / "test_data"


def load(name):
    df, _ = load_and_clean(DATA / name)
    return df


def test_weekday_spending_has_seven_days_starting_monday():
    days = weekday_spending(load("03_doc_example.csv"))  # 1 Nov 2026 is a Sunday
    assert [d["day"] for d in days] == ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    totals = {d["day"]: d["total"] for d in days}
    assert totals["Mon"] == 2200.0
    assert totals["Tue"] == 600.0
    assert totals["Sun"] == 450.0
    assert totals["Wed"] == 0.0


def test_top_expenses_are_the_biggest_first():
    top = top_expenses(load("01_nov_clean.csv"))
    assert len(top) == 5
    assert [t["amount"] for t in top[:3]] == [14000.0, 9500.0, 3800.0]
    assert [t["amount"] for t in top] == sorted((t["amount"] for t in top), reverse=True)


def test_category_details():
    details = category_details(load("03_doc_example.csv"))
    assert details[0] == {
        "category": "Shopping", "total": 2200.0, "count": 1, "average": 2200.0, "percent": 67.7,
    }
    assert sum(d["percent"] for d in details) == pytest.approx(100, abs=0.2)


def test_summary_stats():
    stats = summary_stats(load("03_doc_example.csv"))
    assert stats["average_per_transaction"] == 1083.33
    assert stats["average_per_day"] == 1083.33
    assert stats["days_with_spending"] == 3
    assert stats["busiest_day"] == {"date": "2026-11-02", "total": 2200.0}
    assert stats["largest_expense"]["amount"] == 2200.0


def test_new_fields_cope_with_empty_data():
    df = load("08_empty_only_header.csv")
    assert [d["total"] for d in weekday_spending(df)] == [0.0] * 7
    assert top_expenses(df) == []
    assert category_details(df) == []
    assert summary_stats(df)["busiest_day"] is None


def test_filter_by_dates_includes_the_end_day():
    df = load("03_doc_example.csv")
    assert len(filter_expenses(df, end="2026-11-02")) == 2
    assert len(filter_expenses(df, start="2026-11-02")) == 2
    assert len(filter_expenses(df, start="2026-11-02", end="2026-11-02")) == 1


def test_filter_by_category_ignores_capitals():
    df = load("01_nov_clean.csv")
    food = filter_expenses(df, categories=["food"])
    assert len(food) > 0 and set(food["Category"]) == {"Food"}


def test_no_filters_changes_nothing():
    df = load("01_nov_clean.csv")
    assert len(filter_expenses(df)) == len(df)


def test_bad_filters_give_clear_errors():
    df = load("03_doc_example.csv")
    with pytest.raises(InvalidExpenseFile, match="Start date"):
        filter_expenses(df, start="not-a-date")
    with pytest.raises(InvalidExpenseFile, match="End date"):
        filter_expenses(df, end="2026-13-45")
    with pytest.raises(InvalidExpenseFile, match="after"):
        filter_expenses(df, start="2026-11-05", end="2026-11-01")


def test_filtered_analysis_only_covers_the_selection():
    full = analyze_file(DATA / "01_nov_clean.csv")
    food = analyze_file(DATA / "01_nov_clean.csv", categories=["food"])
    assert food["transactions"] < full["transactions"]
    assert set(food["by_category"]) == {"Food"}
    assert food["total"] == food["by_category"]["Food"]
    assert food["filters"]["applied"]["categories"] == ["food"]
    # the filter options still list everything, so the page can show all choices
    assert food["filters"]["available_categories"] == full["filters"]["available_categories"]
    json.dumps(food, allow_nan=False)


def test_filter_with_no_matches_says_so():
    result = analyze_file(DATA / "01_nov_clean.csv", start="2030-01-01")
    assert result["transactions"] == 0
    assert result["total"] == 0
    assert result["insights"] == ["No expenses match the selected filters."]
    json.dumps(result, allow_nan=False)


def test_default_call_is_unchanged_apart_from_the_new_keys():
    df = load("01_nov_clean.csv")
    result = analyze_expenses(df)
    assert result["total"] == total_spend(df)
    assert result["filters"]["applied"] == {"start": None, "end": None, "categories": []}
    assert result["filters"]["date_bounds"] == result["date_range"]