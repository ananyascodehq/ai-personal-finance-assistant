import pandas as pd

from backend.analysis.processor import (
    REQUIRED_COLUMNS,
    clean_amount,
    clean_category,
    parse_dates,
)


def receipt_to_row(receipt, *, exact_amount=False):
    """Turn a confirmed receipt (merchant, date, amount, category) into an expense row."""
    return {
        "Date": receipt.date.isoformat() if receipt.date else None,
        "Category": receipt.category or "Uncategorized",
        "Amount": receipt.amount if exact_amount or receipt.amount is None else float(receipt.amount),
        "Description": receipt.merchant or "",
    }


def add_expenses(df, rows, default_year=2026):
    """Add expense rows (for example confirmed receipts) to already-cleaned data.
    Returns (new_df, warnings). Rows with a bad amount or date are skipped with a warning.
    The original df is not changed."""
    new = pd.DataFrame(rows, columns=REQUIRED_COLUMNS)
    new, amount_warnings = clean_amount(new)
    new, category_warnings = clean_category(new)
    new, date_warnings = parse_dates(new, default_year)
    warnings = amount_warnings + category_warnings + date_warnings
    if new.empty:
        return df.copy(), warnings
    new["Description"] = new["Description"].fillna("").astype(str).str.strip()
    combined = pd.concat([df, new], ignore_index=True)
    combined = combined.sort_values("Date", kind="stable").reset_index(drop=True)
    return combined, warnings
