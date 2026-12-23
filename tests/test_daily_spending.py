import json
from pathlib import Path

import pandas as pd
import pytest

from backend.analysis.analyze import analyze_file
from backend.analysis.metrics import daily_spending, total_spend
from backend.analysis.processor import load_and_clean

DATA = Path(__file__).resolve().parent.parent / "data" / "test_data"


def load(name):
    df, _ = load_and_clean(DATA / name)
    return df


def test_one_entry_per_day_in_date_order():
    assert daily_spending(load("03_doc_example.csv")) == [
        {"date": "2026-11-01", "total": 450.0},
        {"date": "2026-11-02", "total": 2200.0},
        {"date": "2026-11-03", "total": 600.0},
    ]


def test_expenses_on_the_same_day_are_added_together():
    df = pd.DataFrame({
        "Date": pd.to_datetime(["2026-11-01", "2026-11-01", "2026-11-02"]),
        "Category": ["Food", "Travel", "Food"],
        "Amount": [100.0, 50.0, 70.0],
        "Description": ["a", "b", "c"],
    })
    assert daily_spending(df) == [
        {"date": "2026-11-01", "total": 150.0},
        {"date": "2026-11-02", "total": 70.0},
    ]


def test_daily_totals_add_up_to_the_overall_total():
    df = load("01_nov_clean.csv")
    days = daily_spending(df)
    assert sum(day["total"] for day in days) == pytest.approx(total_spend(df))
    assert [day["date"] for day in days] == sorted(day["date"] for day in days)


def test_empty_data_gives_an_empty_list():
    assert daily_spending(load("08_empty_only_header.csv")) == []


def test_analysis_result_includes_daily_spending_as_valid_json():
    result = analyze_file(DATA / "03_doc_example.csv")
    assert len(result["daily_spending"]) == 3
    json.dumps(result, allow_nan=False)