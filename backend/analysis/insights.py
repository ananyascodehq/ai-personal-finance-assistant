import pandas as pd

from backend.analysis.metrics import (
    highest_category,
    monthly_summary,
    spend_by_category,
    total_spend,
    unusual_expenses,
)

DISCRETIONARY = ["Shopping", "Entertainment"]


def _money(amount):
    return f"\u20b9{amount:,.0f}"


def _names(names):
    names = list(names)
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + " and " + names[-1]


def _month_label(month):
    return pd.Timestamp(month + "-01").strftime("%b %Y")


def category_insights(df):
    total = total_spend(df)
    top = highest_category(df)
    by_category = spend_by_category(df)
    insights = []
    if len(top["categories"]) == 1:
        share = top["amount"] / total * 100
        insights.append(
            f"{top['categories'][0]} accounts for {share:.0f}% of your spending "
            "and is your highest spending category."
        )
    else:
        insights.append(
            f"{_names(top['categories'])} are tied as your highest spending "
            f"categories at {_money(top['amount'])} each."
        )
    if len(by_category) >= 4:
        names = list(by_category)[:3]
        share = sum(by_category[name] for name in names) / total * 100
        insights.append(f"Your top 3 categories ({_names(names)}) make up {share:.0f}% of your spending.")
    return insights


def trend_insights(df):
    summary = monthly_summary(df)
    if len(summary) >= 2:
        last, before = summary[-1], summary[-2]
        change = last["change_percent"]
        if change is None:
            return []
        if abs(change) < 1:
            return [f"Your spending in {_month_label(last['month'])} was about the same as in {_month_label(before['month'])}."]
        direction = "increased" if change > 0 else "decreased"
        return [
            f"Spending {direction} {abs(change):.0f}% in {_month_label(last['month'])} "
            f"compared with {_month_label(before['month'])}."
        ]
    first = df[df["Date"].dt.day <= 15]["Amount"].sum()
    second = df[df["Date"].dt.day > 15]["Amount"].sum()
    if first == 0 or second == 0:
        return []
    change = (second - first) / first * 100
    if abs(change) < 10:
        return ["Your spending was fairly steady through the month."]
    direction = "higher" if change > 0 else "lower"
    return [f"You spent {abs(change):.0f}% {direction} in the second half of the month than in the first half."]


def unusual_insights(df):
    flagged = unusual_expenses(df)
    if not flagged:
        return []
    biggest = flagged[0]
    verb = "expense was" if len(flagged) == 1 else "expenses were"
    detail = f" ({biggest['description']})" if biggest["description"] else ""
    return [
        f"{len(flagged)} {verb} unusually high. The largest was "
        f"{_money(biggest['amount'])} on {biggest['category']}{detail}."
    ]


def savings_insights(df):
    total = total_spend(df)
    by_category = spend_by_category(df)
    top = highest_category(df)
    insights = []
    if len(top["categories"]) == 1 and top["amount"] / total >= 0.4:
        insights.append(
            f"{top['categories'][0]} is 40% or more of your spending, "
            "so it is the best place to look for savings."
        )
    flexible = [name for name in DISCRETIONARY if name in by_category]
    flexible_total = sum(by_category[name] for name in flexible)
    if flexible and flexible_total / total >= 0.25:
        insights.append(
            f"Cutting {_names(flexible)} spending by 20% would save about "
            f"{_money(flexible_total * 0.2)}."
        )
    return insights


def generate_insights(df):
    """Plain-English observations about the spending, most important first."""
    if df.empty:
        return ["No valid expenses were found in this file."]
    return (
        category_insights(df)
        + trend_insights(df)
        + unusual_insights(df)
        + savings_insights(df)
    )