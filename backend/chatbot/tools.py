"""The chatbot's expense data and the tools that read it.

The loader reads one CSV, cleans it, and holds the result so every tool
uses the same DataFrame. The tools wrap the functions in
backend/analysis/metrics.py and do no calculations of their own.

    set_expense_file("data/test_data/01_nov_clean.csv")
    get_total_spend.invoke({})
"""

import csv
from pathlib import Path

from langchain_core.tools import tool

from backend.analysis.expenses import receipt_to_row
from backend.analysis.metrics import (
    highest_category,
    spend_by_category,
    top_categories,
    total_spend,
    unusual_expenses,
)
from backend.analysis.processor import (
    InvalidExpenseFile,
    _to_date,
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


def add_expense(date, category, amount, description=""):
    """Append one confirmed expense (e.g. from a receipt) to the loaded CSV, then reload it.

    Raises InvalidExpenseFile for a bad date/amount/category or if no file is loaded.
    """
    get_expenses()  # make sure a file is loaded
    # /analyze skips rows with no readable date, so saving one would make the totals differ
    if _to_date(date, default_year=2026) is None:
        raise InvalidExpenseFile(f"An expense needs a valid date, got {date!r}.")
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        raise InvalidExpenseFile(f"Amount must be a number, got {amount!r}.")
    if amount <= 0 or not str(category).strip():
        raise InvalidExpenseFile("An expense needs a category and an amount above 0.")

    with open(_path, newline="", encoding="utf-8-sig") as f:
        text = f.read()
    header = next(csv.reader([text.splitlines()[0]]))  # keep the file's own column order
    row = {"Date": date, "Category": str(category).strip(), "Amount": f"{amount:g}",
           "Description": description}
    with open(_path, "a", newline="", encoding="utf-8") as f:
        if not text.endswith(("\n", "\r")):
            f.write("\n")  # otherwise the new row is glued onto the last one
        # match the file's headers ignoring case and spaces, as check_columns does
        csv.writer(f).writerow([row.get(name.strip().title(), "") for name in header])
    return set_expense_file(_path)


def add_receipt(receipt):
    """Save one confirmed receipt (merchant, date, amount, category) as an expense."""
    row = receipt_to_row(receipt)
    return add_expense(row["Date"], row["Category"], row["Amount"], row["Description"])


@tool
def get_total_spend() -> str:
    """Total amount spent across all expenses.
    Example question: "How much did I spend in total?" """
    try:
        total = total_spend(get_expenses())
    except InvalidExpenseFile as error:
        return str(error)

    return f"Total spent: ₹{total:,.0f}"


@tool
def get_spend_by_category(category: str) -> str:
    """Amount spent on one category, e.g. Food.
    Example question: "How much did I spend on food?" """
    try:
        totals = spend_by_category(get_expenses())
    except InvalidExpenseFile as error:
        return str(error)

    for name, amount in totals.items():
        if name.lower() == category.strip().lower():
            return f"Spent on {name}: ₹{amount:,.0f}"

    return f"No category called {category}. Categories are: {', '.join(totals)}"


@tool
def get_top_categories(n: int = 3) -> str:
    """The n biggest spending categories with amount and percent.
    Example question: "What are my top 3 expense categories?" """
    if n < 1:
        return "n must be 1 or more."
    try:
        top = top_categories(get_expenses(), n)
    except InvalidExpenseFile as error:
        return str(error)

    lines = [
        f"{rank}. {item['category']}: ₹{item['amount']:,.0f} ({item['percent']}%)"
        for rank, item in enumerate(top, start=1)
    ]
    return "Top categories:\n" + "\n".join(lines)


@tool
def get_highest_category() -> str:
    """The category with the highest spending (mentions ties).
    Example question: "Where did I spend the most?" """
    try:
        result = highest_category(get_expenses())
    except InvalidExpenseFile as error:
        return str(error)

    names = result["categories"]
    amount = result["amount"]
    if len(names) == 1:
        return f"Highest spending category: {names[0]} (₹{amount:,.0f})"
    return f"Tie for highest: {' and '.join(names)}, each ₹{amount:,.0f}"


@tool
def get_unusual_expenses() -> str:
    """Expenses much larger than usual for their category.
    Example question: "Were there any unusual expenses?" """
    try:
        unusual = unusual_expenses(get_expenses())
    except InvalidExpenseFile as error:
        return str(error)

    if not unusual:
        return "No unusual expenses found."
    lines = [f"- {item['date']}: {item['description']}. {item['reason']}" for item in unusual]
    return "Unusual expenses:\n" + "\n".join(lines)


@tool
def get_saving_suggestions() -> str:
    """Spending by category (biggest first) to base saving advice on.
    Example question: "Where can I save money?" """
    try:
        expenses = get_expenses()
        totals = spend_by_category(expenses)
        top = top_categories(expenses, 3)
    except InvalidExpenseFile as error:
        return str(error)

    lines = [f"- {name}: ₹{amount:,.0f}" for name, amount in totals.items()]
    biggest = ", ".join(f"{item['category']} ({item['percent']}%)" for item in top)
    return (
        "Spending by category:\n" + "\n".join(lines)
        + f"\nBiggest share of spending: {biggest}"
        + "\nSuggest savings using only these numbers."
    )


EXPENSE_TOOLS = [
    get_total_spend,
    get_spend_by_category,
    get_top_categories,
    get_highest_category,
    get_unusual_expenses,
    get_saving_suggestions,
]
