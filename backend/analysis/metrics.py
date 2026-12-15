import pandas as pd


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