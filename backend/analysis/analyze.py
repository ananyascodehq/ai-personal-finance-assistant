from backend.analysis.insights import generate_insights
from backend.analysis.metrics import (
    highest_category,
    monthly_summary,
    spend_by_category,
    top_categories,
    total_spend,
    unusual_expenses,
)
from backend.analysis.processor import load_and_clean


def _date_range(df):
    if df.empty:
        return {"start": None, "end": None}
    return {
        "start": df["Date"].min().strftime("%Y-%m-%d"),
        "end": df["Date"].max().strftime("%Y-%m-%d"),
    }


def analyze_expenses(df, warnings=None):
    """Everything the dashboard needs, as plain JSON-safe data."""
    total = total_spend(df)
    highest = highest_category(df)
    highest["percent"] = round(highest["amount"] / total * 100, 1) if total else 0.0
    return {
        "transactions": int(len(df)),
        "total": total,
        "date_range": _date_range(df),
        "by_category": spend_by_category(df),
        "highest_category": highest,
        "top_3": top_categories(df),
        "monthly_summary": monthly_summary(df),
        "unusual_expenses": unusual_expenses(df),
        "insights": generate_insights(df),
        "warnings": list(warnings or []),
    }


def analyze_file(file, default_year=2026):
    """Load a CSV, clean it and analyze it. Raises InvalidExpenseFile for unusable files."""
    df, warnings = load_and_clean(file, default_year)
    return analyze_expenses(df, warnings)