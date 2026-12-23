import pandas as pd
from backend.analysis.processor import InvalidExpenseFile

def total_spend(df):
    """Total of all expenses."""
    return float(df["Amount"].sum())


def spend_by_category(df):
    """Dict of category: amount, highest first."""
    totals = df.groupby("Category")["Amount"].sum().sort_values(ascending=False, kind="stable")
    return {category: float(amount) for category, amount in totals.items()}


def top_categories(df, n=3):
    """List of {category, amount, percent} for the n biggest categories."""
    total = total_spend(df)
    top = list(spend_by_category(df).items())[:n]
    return [
        {"category": category, "amount": amount, "percent": round(amount / total * 100, 1)}
        for category, amount in top
    ]


def highest_category(df):
    """{'categories': [...], 'amount': x}. Holds more than one category if tied."""
    totals = spend_by_category(df)
    if not totals:
        return {"categories": [], "amount": 0.0}
    top_amount = max(totals.values())
    winners = [c for c, a in totals.items() if round(a, 2) == round(top_amount, 2)]
    return {"categories": winners, "amount": top_amount}


def unusual_expenses(df):
    """Expenses more than 2x the median of their own category, biggest first."""
    if df.empty:
        return []
    medians = df.groupby("Category")["Amount"].transform("median")
    flagged = df[df["Amount"] > 2 * medians].sort_values("Amount", ascending=False)
    results = []
    for index, row in flagged.iterrows():
        amount = float(row["Amount"])
        median = float(medians[index])
        results.append({
            "date": row["Date"].strftime("%Y-%m-%d") if hasattr(row["Date"], "strftime") else str(row["Date"]),
            "category": row["Category"],
            "amount": amount,
            "description": row["Description"],
            "reason": (
                f"\u20b9{amount:,.0f} on {row['Category']} is {amount / median:.1f}x "
                f"your usual {row['Category']} expense (median \u20b9{median:,.0f})"
            ),
        })
    return results

def spending_on(df, category):
    """Total spent on one category (case-insensitive). 0.0 if there is none."""
    wanted = str(category).strip().lower()
    match = df[df["Category"].astype(str).str.strip().str.lower() == wanted]
    return float(match["Amount"].sum())


def monthly_summary(df):
    """One entry per month: total, top category and % change vs the previous month."""
    if df.empty:
        return []
    months = df["Date"].dt.strftime("%Y-%m")
    results = []
    previous_total = None
    for month in sorted(months.unique()):
        rows = df[months == month]
        total = float(rows["Amount"].sum())
        top = spend_by_category(rows)
        change = None
        if previous_total:
            change = round((total - previous_total) / previous_total * 100, 1)
        results.append({
            "month": month,
            "total": total,
            "top_category": next(iter(top)),
            "change_percent": change,
        })
        previous_total = total
    return results

def daily_spending(df):
    """Total spent on each day, in date order: [{'date': '2026-11-01', 'total': 450.0}, ...]."""
    if df.empty:
        return []
    days = df.groupby(df["Date"].dt.strftime("%Y-%m-%d"))["Amount"].sum()
    return [{"date": day, "total": float(total)} for day, total in days.items()]

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def weekday_spending(df):
    """Total spent on each day of the week, Monday first. Always seven entries."""
    totals = df.groupby(df["Date"].dt.day_of_week)["Amount"].sum() if not df.empty else {}
    return [{"day": name, "total": float(totals.get(i, 0.0))} for i, name in enumerate(WEEKDAYS)]


def top_expenses(df, n=5):
    """The n biggest single expenses, largest first."""
    biggest = df.sort_values("Amount", ascending=False, kind="stable").head(n)
    return [
        {
            "date": row["Date"].strftime("%Y-%m-%d"),
            "category": row["Category"],
            "amount": float(row["Amount"]),
            "description": row["Description"],
        }
        for _, row in biggest.iterrows()
    ]


def category_details(df):
    """One entry per category, biggest first: total, number of expenses, average and share."""
    if df.empty:
        return []
    total = total_spend(df)
    grouped = (
        df.groupby("Category")["Amount"]
        .agg(["sum", "count", "mean"])
        .sort_values("sum", ascending=False, kind="stable")
    )
    return [
        {
            "category": name,
            "total": float(row["sum"]),
            "count": int(row["count"]),
            "average": round(float(row["mean"]), 2),
            "percent": round(float(row["sum"]) / total * 100, 1),
        }
        for name, row in grouped.iterrows()
    ]


def summary_stats(df):
    """Headline numbers for cards: averages, busiest day, days with spending, largest expense."""
    if df.empty:
        return {
            "average_per_transaction": 0.0,
            "average_per_day": 0.0,
            "days_with_spending": 0,
            "busiest_day": None,
            "largest_expense": None,
        }
    days = daily_spending(df)
    total = total_spend(df)
    span = (df["Date"].max() - df["Date"].min()).days + 1
    return {
        "average_per_transaction": round(total / len(df), 2),
        "average_per_day": round(total / span, 2),
        "days_with_spending": len(days),
        "busiest_day": max(days, key=lambda day: day["total"]),
        "largest_expense": top_expenses(df, 1)[0],
    }


def filter_expenses(df, start=None, end=None, categories=None):
    """Keep only expenses inside a date range and/or in the chosen categories.
    start and end are 'YYYY-MM-DD' (the end day is included). All filters are optional."""
    try:
        start_date = pd.Timestamp(start) if start else None
    except (ValueError, TypeError):
        raise InvalidExpenseFile(f"Start date {start!r} is not a valid date (use YYYY-MM-DD).")
    try:
        end_date = pd.Timestamp(end) if end else None
    except (ValueError, TypeError):
        raise InvalidExpenseFile(f"End date {end!r} is not a valid date (use YYYY-MM-DD).")
    if start_date is not None and end_date is not None and start_date > end_date:
        raise InvalidExpenseFile("The start date is after the end date.")

    result = df
    if start_date is not None:
        result = result[result["Date"] >= start_date]
    if end_date is not None:
        result = result[result["Date"] < end_date + pd.Timedelta(days=1)]
    if categories:
        wanted = {str(name).strip().lower() for name in categories}
        result = result[result["Category"].astype(str).str.strip().str.lower().isin(wanted)]
    return result.reset_index(drop=True)