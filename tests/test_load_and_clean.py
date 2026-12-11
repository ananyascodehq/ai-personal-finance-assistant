from pathlib import Path

import pandas as pd
import pytest

from backend.analysis.processor import InvalidExpenseFile, load_and_clean, parse_dates

DATA = Path(__file__).resolve().parent.parent / "data" / "test_data"


def test_parse_dates_handles_all_formats():
    df = pd.DataFrame({
        "Date": ["01-Nov", "02-Nov-2025", "2026-11-03", "03/11/2026"],
        "Category": ["Food"] * 4,
        "Amount": [1.0] * 4,
        "Description": ["x"] * 4,
    })
    result, warnings = parse_dates(df, 2026)
    assert list(result["Date"].dt.strftime("%Y-%m-%d")) == [
        "2026-11-01", "2025-11-02", "2026-11-03", "2026-11-03",
    ]
    assert warnings == []


def test_year_is_added_when_missing():
    df, warnings = load_and_clean(DATA / "01_nov_clean.csv")
    assert len(df) == 45
    assert warnings == []
    assert set(df["Date"].dt.year) == {2026}
    assert set(df["Date"].dt.month) == {11}


def test_default_year_can_be_changed():
    df, _ = load_and_clean(DATA / "03_doc_example.csv", default_year=2025)
    assert set(df["Date"].dt.year) == {2025}


def test_multi_month_file_keeps_all_months():
    df, _ = load_and_clean(DATA / "02_multi_month_with_year.csv")
    assert len(df) == 129
    assert set(df["Date"].dt.month) == {9, 10, 11}


def test_result_is_sorted_by_date():
    df, _ = load_and_clean(DATA / "01_nov_clean.csv")
    assert df["Date"].is_monotonic_increasing


def test_messy_file_is_cleaned_with_warnings():
    df, warnings = load_and_clean(DATA / "04_messy.csv")
    assert len(df) == 8
    assert len(warnings) == 8
    assert set(df["Category"]) == {"Food", "Shopping", "Uncategorized"}
    assert any("not a date" in w for w in warnings)
    assert any("31-Nov" in w for w in warnings)


def test_bad_files_give_clear_errors():
    with pytest.raises(InvalidExpenseFile):
        load_and_clean(DATA / "11_wrong_column_names.csv")
    with pytest.raises(InvalidExpenseFile, match="Description"):
        load_and_clean(DATA / "12_missing_column.csv")


def test_header_only_file_gives_empty_result():
    df, warnings = load_and_clean(DATA / "08_empty_only_header.csv")
    assert df.empty
    assert warnings == []