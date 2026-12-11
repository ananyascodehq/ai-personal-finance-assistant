from pathlib import Path

import pytest

from backend.analysis.metrics import monthly_summary, spending_on, total_spend
from backend.analysis.processor import load_and_clean

DATA = Path(__file__).resolve().parent.parent / "data" / "test_data"


def load(name):
    df, _ = load_and_clean(DATA / name)
    return df


def test_spending_on_is_case_insensitive():
    df = load("03_doc_example.csv")
    assert spending_on(df, "Food") == 450.0
    assert spending_on(df, "food") == 450.0
    assert spending_on(df, " SHOPPING ") == 2200.0


def test_spending_on_unknown_category_is_zero():
    assert spending_on(load("03_doc_example.csv"), "Rent") == 0.0


def test_monthly_summary_multi_month():
    df = load("02_multi_month_with_year.csv")
    summary = monthly_summary(df)
    assert [m["month"] for m in summary] == ["2026-09", "2026-10", "2026-11"]
    assert sum(m["total"] for m in summary) == pytest.approx(total_spend(df))
    assert summary[0]["change_percent"] is None


def test_monthly_change_percent_is_correct():
    summary = monthly_summary(load("02_multi_month_with_year.csv"))
    expected = round((summary[1]["total"] - summary[0]["total"]) / summary[0]["total"] * 100, 1)
    assert summary[1]["change_percent"] == expected


def test_monthly_summary_single_month():
    summary = monthly_summary(load("01_nov_clean.csv"))
    assert len(summary) == 1
    assert summary[0]["month"] == "2026-11"
    assert summary[0]["top_category"] == "Shopping"
    assert summary[0]["change_percent"] is None


def test_monthly_summary_empty_file():
    assert monthly_summary(load("08_empty_only_header.csv")) == []