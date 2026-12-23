from backend.analysis.insights import generate_insights
from backend.analysis.metrics import (
    category_details,
    daily_spending,
    filter_expenses,
    highest_category,
    monthly_summary,
    spend_by_category,
    summary_stats,
    top_categories,
    top_expenses,
    total_spend,
    unusual_expenses,
    weekday_spending,
)
from backend.analysis.processor import load_and_clean


def _date_range(df):
    if df.empty:
        return {"start": None, "end": None}
    return {
        "start": df["Date"].min().strftime("%Y-%m-%d"),
        "end": df["Date"].max().strftime("%Y-%m-%d"),
    }


def analyze_expenses(df, warnings=None, start=None, end=None, categories=None):
    """Everything the dashboard needs, as plain JSON-safe data.
    start, end ('YYYY-MM-DD') and categories are optional filters; without them
    the whole data set is analyzed, exactly as before."""
    everything = df
    df = filter_expenses(df, start, end, categories)
    total = total_spend(df)
    highest = highest_category(df)
    highest["percent"] = round(highest["amount"] / total * 100, 1) if total else 0.0
    insights = generate_insights(df)
    if df.empty and not everything.empty:
        insights = ["No expenses match the selected filters."]
    return {
        "transactions": int(len(df)),
        "total": total,
        "date_range": _date_range(df),
        "by_category": spend_by_category(df),
        "highest_category": highest,
        "top_3": top_categories(df),
        "monthly_summary": monthly_summary(df),
        "daily_spending": daily_spending(df),
        "weekday_spending": weekday_spending(df),
        "top_expenses": top_expenses(df),
        "category_details": category_details(df),
        "summary_stats": summary_stats(df),
        "unusual_expenses": unusual_expenses(df),
        "insights": insights,
        "warnings": list(warnings or []),
        "filters": {
            "applied": {"start": start, "end": end, "categories": list(categories or [])},
            "available_categories": sorted(everything["Category"].unique()) if not everything.empty else [],
            "date_bounds": _date_range(everything),
        },
    }


def analyze_file(file, default_year=2026, start=None, end=None, categories=None):
    """Load a CSV, clean it and analyze it. Raises InvalidExpenseFile for unusable files."""
    df, warnings = load_and_clean(file, default_year)
    return analyze_expenses(df, warnings, start, end, categories)