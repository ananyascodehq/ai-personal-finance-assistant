from pathlib import Path

import pytest

from backend.analysis.insights import generate_insights
from backend.analysis.processor import load_and_clean

DATA = Path(__file__).resolve().parent.parent / "data" / "test_data"
BAD_FILES = {"11_wrong_column_names.csv", "12_missing_column.csv"}
GOOD_FILES = sorted(p.name for p in DATA.glob("*.csv") if p.name not in BAD_FILES)


def insights_for(name):
    df, _ = load_and_clean(DATA / name)
    return generate_insights(df)


def test_doc_example_category_sentence():
    texts = insights_for("03_doc_example.csv")
    assert any("Shopping accounts for 68% of your spending" in t for t in texts)


def test_tied_categories_are_reported_together():
    texts = insights_for("07_tie_highest_category.csv")
    assert any("tied" in t and "Food" in t and "Travel" in t for t in texts)


def test_multi_month_trend_names_both_months():
    texts = insights_for("02_multi_month_with_year.csv")
    assert any("increased 76%" in t and "Nov 2026" in t and "Oct 2026" in t for t in texts)


def test_unusual_expenses_are_summarised():
    texts = insights_for("01_nov_clean.csv")
    assert any("3 expenses were unusually high" in t and "14,000" in t for t in texts)


def test_savings_suggestion_appears():
    texts = insights_for("01_nov_clean.csv")
    assert any(t.startswith("Cutting") for t in texts)


def test_empty_file_gives_one_clear_message():
    assert insights_for("08_empty_only_header.csv") == ["No valid expenses were found in this file."]


@pytest.mark.parametrize("name", GOOD_FILES)
def test_every_file_gives_clean_text(name):
    texts = insights_for(name)
    assert texts and all(isinstance(t, str) and t for t in texts)
    assert not any("nan" in t.lower() for t in texts)


def test_blank_description_becomes_empty_text(tmp_path):
    path = tmp_path / "blank_description.csv"
    path.write_text("Date,Category,Amount,Description\n01-Nov,Food,100,\n02-Nov,Food,5000,\n03-Nov,Food,120,Lunch\n")
    df, _ = load_and_clean(path)
    assert list(df["Description"]) == ["", "", "Lunch"]
    assert not any("nan" in t.lower() for t in generate_insights(df))