"""The chatbot's expense tools use the same cleaned dataset as analysis."""

from decimal import Decimal, InvalidOperation
from math import isfinite

from langchain_core.tools import tool

from backend.analysis.expenses import receipt_to_row
from backend.analysis.metrics import (
    highest_category,
    spend_by_category,
    top_categories,
    total_spend,
    unusual_expenses,
)
from backend.analysis.processor import InvalidExpenseFile, _to_date
from backend.expense_storage import (
    DEFAULT_EXPENSE_FILE, STORAGE_LOCK, ExpenseStorageError, active_path,
    append_expense, read_expenses, select_expense_file,
)


def set_expense_file(path=None):
    """Select a validated CSV, or read the configured active dataset."""
    if path is None:
        return read_expenses()[1]
    return select_expense_file(path)


def get_expenses():
    """Return the current cleaned expense data without a stale cache."""
    try:
        return read_expenses()[0]
    except (OSError, UnicodeError, ExpenseStorageError) as error:
        raise InvalidExpenseFile("Could not read the active expense CSV.") from error


def add_expense(date, category, amount, description=""):
    """Append one expense through the shared atomic writer."""
    if _to_date(date, default_year=2026) is None:
        raise InvalidExpenseFile(f"An expense needs a valid date, got {date!r}.")
    try:
        amount = Decimal(str(amount))
    except (InvalidOperation, ValueError):
        raise InvalidExpenseFile("Amount must be a number.") from None
    if not amount.is_finite() or amount <= 0 or not isfinite(float(amount)) or float(amount) == 0:
        raise InvalidExpenseFile("An expense needs a finite amount above 0.")
    if category is None or not str(category).strip():
        raise InvalidExpenseFile("An expense needs a category.")
    row = {"Date": date, "Category": str(category).strip(), "Amount": format(amount, "f"),
           "Description": description if description is not None else ""}
    with STORAGE_LOCK:
        try:
            return append_expense(active_path(), row)
        except ExpenseStorageError as error:
            raise InvalidExpenseFile(str(error)) from error


def add_receipt(receipt):
    """Save one confirmed receipt as an expense without a float round-trip."""
    row = receipt_to_row(receipt, exact_amount=True)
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
    if not names:
        return "No expenses found."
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
