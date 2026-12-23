import json
from pathlib import Path

import pytest

from backend.analysis.analyze import analyze_file
from backend.analysis.processor import InvalidExpenseFile

DATA = Path(__file__).resolve().parent.parent / "data" / "test_data"
BAD_FILES = {"11_wrong_column_names.csv", "12_missing_column.csv"}
GOOD_FILES = sorted(p.name for p in DATA.glob("*.csv") if p.name not in BAD_FILES)

EXPECTED_KEYS = {
     "transactions", "total", "date_range", "by_category", "highest_category",
    "top_3", "monthly_summary", "daily_spending", "weekday_spending",
    "top_expenses", "category_details", "summary_stats", "unusual_expenses",
    "insights", "warnings", "filters",
}


def test_result_has_every_key():
    assert set(analyze_file(DATA / "01_nov_clean.csv")) == EXPECTED_KEYS


def test_clean_file_numbers_are_consistent():
    result = analyze_file(DATA / "01_nov_clean.csv")
    assert result["transactions"] == 45
    assert sum(result["by_category"].values()) == pytest.approx(result["total"])
    assert result["highest_category"]["categories"] == ["Shopping"]
    assert result["highest_category"]["percent"] == 38.5
    assert result["date_range"] == {"start": "2026-11-01", "end": "2026-11-30"}


def test_warnings_are_passed_through():
    result = analyze_file(DATA / "04_messy.csv")
    assert len(result["warnings"]) == 8


def test_bad_file_raises_clear_error():
    with pytest.raises(InvalidExpenseFile, match="Description"):
        analyze_file(DATA / "12_missing_column.csv")


@pytest.mark.parametrize("name", GOOD_FILES)
def test_result_is_strict_json(name):
    # allow_nan=False makes json.dumps fail on NaN, which a real API response would also reject
    json.dumps(analyze_file(DATA / name), allow_nan=False)