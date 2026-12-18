import re
from datetime import datetime
from math import fsum, isfinite

import pandas as pd

REQUIRED_COLUMNS = ["Date", "Category", "Amount", "Description"]


class InvalidExpenseFile(ValueError):
    """Raised when an uploaded file cannot be used."""


def load_csv(file):
    """Read a CSV (file path or uploaded file) into a DataFrame."""
    try:
        return pd.read_csv(file, dtype=str, keep_default_na=False, na_values=[""])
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
    text = str(value).strip()
    text = re.sub(r"^(?:Rs\.?|INR|[₹$€£])\s*|\s*(?:Rs\.?|INR|[₹$€£])$", "", text, flags=re.IGNORECASE)
    if "," in text:
        if not re.fullmatch(r"[+-]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,2}(?:,[0-9]{2})+,[0-9]{3})(?:\.[0-9]*)?(?:[eE][+-]?[0-9]+)?", text):
            return None
        text = text.replace(",", "")
    if not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", text):
        return None
    try:
        number = float(text)
        return number if isfinite(number) else None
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

def drop_blank_rows(df):
    """Remove rows where every column is empty."""
    return df.dropna(how="all")


def clean_category(df):
    """Tidy category names: trim spaces, Title Case. Blank becomes 'Uncategorized'.
    Returns (clean_df, warnings)."""
    warnings = []
    df = df.copy()
    cleaned = []
    for index, raw in df["Category"].items():
        text = "" if pd.isna(raw) else " ".join(str(raw).split()).title()
        if text == "":
            warnings.append(f"Row {index + 2}: missing category, set to 'Uncategorized'")
            text = "Uncategorized"
        cleaned.append(text)
    df["Category"] = cleaned
    return df, warnings


def flag_duplicates(df):
    """Warn about exact duplicate rows. They are kept, since repeat purchases can be real."""
    warnings = []
    duplicated = df.duplicated(keep="first")
    for index in df.index[duplicated]:
        row = df.loc[index]
        warnings.append(
            f"Row {index + 2}: possible duplicate of an earlier row "
            f"({row['Date']}, {row['Category']}, {row['Amount']}) - kept"
        )
    return warnings

DATE_FORMATS = ["%d-%b-%Y", "%Y-%m-%d", "%d/%m/%Y"]


def _to_date(value, default_year):
    """Turn '01-Nov', '01-Nov-2026' or '2026-11-01' into a datetime, else None."""
    if pd.isna(value):
        return None
    text = str(value).strip()
    if not text:
        return None
    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(text, date_format)
        except ValueError:
            pass
    try:  # no year given, like "01-Nov"
        return datetime.strptime(f"{text}-{default_year}", "%d-%b-%Y")
    except ValueError:
        return None


def parse_dates(df, default_year=2026):
    """Convert Date to real dates, adding default_year when it is missing.
    Rows with unreadable dates are skipped. Returns (clean_df, warnings)."""
    warnings = []
    keep_rows = []
    dates = []
    for index, raw in df["Date"].items():
        date = _to_date(raw, default_year)
        if date is None:
            shown = "blank" if pd.isna(raw) else repr(raw)
            warnings.append(f"Row {index + 2}: invalid date {shown} skipped")
        else:
            keep_rows.append(index)
            dates.append(date)
    clean = df.loc[keep_rows].copy()
    clean["Date"] = pd.to_datetime(dates)
    return clean, warnings


def load_and_clean(file, default_year=2026):
    """Load a CSV and run every cleaning step.
    Returns (clean_df, warnings). Raises InvalidExpenseFile for unusable files."""
    df = drop_blank_rows(check_columns(load_csv(file)))
    warnings = flag_duplicates(df)
    for step in (clean_amount, clean_category):
        df, found = step(df)
        warnings += found
    df, found = parse_dates(df, default_year)
    warnings += found
    if not df.empty:
        try:
            total = fsum(df["Amount"])
        except OverflowError:
            raise InvalidExpenseFile("Expense amounts exceed the supported analysis range.") from None
        if not isfinite(total) or not isfinite(total / float(df["Amount"].min()) * 100):
            raise InvalidExpenseFile("Expense amounts exceed the supported analysis range.")
    df["Description"] = df["Description"].fillna("").astype(str).str.strip()
    df = df.sort_values("Date", kind="stable").reset_index(drop=True)
    return df, warnings
