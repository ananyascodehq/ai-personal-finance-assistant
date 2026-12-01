from pathlib import Path

from backend.analysis.processor import (
    check_columns,
    clean_category,
    drop_blank_rows,
    flag_duplicates,
    load_csv,
)

DATA = Path(__file__).resolve().parent.parent / "data" / "test_data"


def raw(name):
    return check_columns(load_csv(DATA / name))


def test_blank_rows_are_dropped():
    before = raw("04_messy.csv")
    after = drop_blank_rows(before)
    assert len(after) == len(before) - 1


def test_categories_are_tidied():
    df, _ = clean_category(drop_blank_rows(raw("04_messy.csv")))
    assert set(df["Category"]) == {"Food", "Shopping", "Travel", "Bills", "Uncategorized"}


def test_missing_category_gets_a_warning():
    _, warnings = clean_category(drop_blank_rows(raw("04_messy.csv")))
    assert len(warnings) == 1
    assert "Row 10" in warnings[0]
    assert "Uncategorized" in warnings[0]


def test_clean_file_is_unchanged():
    df, warnings = clean_category(raw("01_nov_clean.csv"))
    assert warnings == []
    assert set(df["Category"]) == {
        "Food", "Travel", "Shopping", "Bills", "Entertainment", "Health",
    }


def test_duplicate_is_flagged_but_kept():
    warnings = flag_duplicates(raw("04_messy.csv"))
    assert len(warnings) == 1
    assert "Row 14" in warnings[0]


def test_clean_file_has_no_duplicates():
    assert flag_duplicates(raw("01_nov_clean.csv")) == []