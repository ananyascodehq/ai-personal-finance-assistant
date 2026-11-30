import re

import pandas as pd

REQUIRED_COLUMNS = ["Date", "Category", "Amount", "Description"]


class InvalidExpenseFile(ValueError):
    """Raised when an uploaded file cannot be used."""


def load_csv(file):
    """Read a CSV (file path or uploaded file) into a DataFrame."""
    try:
        return pd.read_csv(file)
    except pd.errors.EmptyDataError:
        raise InvalidExpenseFile("The file is empty.")
    except pd.errors.ParserError as error:
        raise InvalidExpenseFile(f"Could not read the file as a CSV: {error}")


def check_columns(df):
    """Make sure the 4 required columns exist (ignoring case and spaces).
    Returns the DataFrame with standard column names, in standard order."""
    found = {str(col).strip().lower(): col for col in df.columns}
    missing = [col for col in REQUIRED_COLUMNS if col.lower() not in found]
    if missing:
        raise InvalidExpenseFile("Missing columns: " + ", ".join(missing))
    renamed = df.rename(columns={found[col.lower()]: col for col in REQUIRED_COLUMNS})
    return renamed[REQUIRED_COLUMNS]

def _to_number(value):
    """Turn '1,250' or 'Rs 400' into a number. Returns None if impossible."""
    if pd.isna(value):
        return None
    # keep only digits, dots and minus signs (removes commas, Rs, currency symbols)
    text = re.sub(r"[^\d.\-]", "", str(value)).lstrip(".")
    try:
        return float(text)
    except ValueError:
        return None


def clean_amount(df):
    """Make Amount a positive number.
    Rows with blank, text, zero or negative amounts are skipped.
    Returns (clean_df, warnings)."""
    warnings = []
    keep_rows = []
    amounts = []
    for index, raw in df["Amount"].items():
        number = _to_number(raw)
        if number is None or number <= 0:
            shown = "blank" if pd.isna(raw) else repr(raw)
            warnings.append(f"Row {index + 2}: invalid amount {shown} skipped")
        else:
            keep_rows.append(index)
            amounts.append(number)
    clean = df.loc[keep_rows].copy()
    clean["Amount"] = amounts
    return clean, warnings