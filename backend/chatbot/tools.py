"""Where the chatbot's tools get their expense data.

Day 1: just the data layer. It loads one CSV, cleans it, and holds the
result so every tool can read the same DataFrame.

    set_expense_file("data/test_data/01_nov_clean.csv")
    df = get_expenses()
"""

from pathlib import Path

from backend.analysis.processor import (
    InvalidExpenseFile,
    check_columns,
    clean_amount,
    clean_category,
    drop_blank_rows,
    load_csv,
)

DEFAULT_EXPENSE_FILE = "data/test_data/01_nov_clean.csv"

_expenses = None  # the cleaned DataFrame the tools use
_warnings = []    # notes from cleaning (skipped rows, etc.)
_path = None      # which file is loaded


def set_expense_file(path=DEFAULT_EXPENSE_FILE):
    """Load, check and clean a CSV, and make it the current expense data.

    Raises InvalidExpenseFile if the file can't be used. If that happens,
    the previously loaded file (if any) stays in place.
    Returns the list of cleaning warnings.
    """
    global _expenses, _warnings, _path

    path = Path(path)
    if not path.is_file():
        raise InvalidExpenseFile(f"File not found: {path}")

    df = check_columns(drop_blank_rows(load_csv(path)))
    df, warnings = clean_amount(df)
    df, category_warnings = clean_category(df)

    if df.empty:
        raise InvalidExpenseFile("No expenses found in the file.")

    _expenses = df
    _warnings = warnings + category_warnings
    _path = path
    return list(_warnings)


def get_expenses():
    """The current cleaned DataFrame. Loads the default file on first use."""
    if _expenses is None:
        set_expense_file(DEFAULT_EXPENSE_FILE)
    return _expenses
