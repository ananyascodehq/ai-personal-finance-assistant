from pathlib import Path

from backend.analysis.processor import check_columns, clean_amount, load_csv

DATA = Path(__file__).resolve().parent.parent / "data" / "test_data"


def clean(name):
    return clean_amount(check_columns(load_csv(DATA / name)))


def test_clean_file_has_no_warnings():
    df, warnings = clean("01_nov_clean.csv")
    assert len(df) == 45
    assert warnings == []


def test_messy_file_keeps_only_valid_amounts():
    df, warnings = clean("04_messy.csv")
    assert len(df) == 11
    assert len(warnings) == 4


def test_commas_and_currency_text_are_converted():
    df, _ = clean("04_messy.csv")
    amounts = list(df["Amount"])
    assert 1250.0 in amounts  # from "1,250"
    assert 400.0 in amounts   # from "Rs 400"


def test_warning_names_the_row():
    _, warnings = clean("04_messy.csv")
    assert any("Row 5" in w and "abc" in w for w in warnings)


def test_zero_is_skipped_but_decimals_and_large_values_stay():
    df, warnings = clean("10_huge_and_tiny.csv")
    assert len(df) == 3
    assert len(warnings) == 1
    assert 0.5 in list(df["Amount"])

def test_grouping_commas_do_not_change_invalid_amounts():
    from backend.analysis.processor import _to_number

    assert _to_number("1,234,567.89") == 1234567.89
    assert _to_number("12,34,567.89") == 1234567.89
    assert _to_number("1,23") is None
    assert _to_number("1e2,3") is None
    assert _to_number("1.2,3") is None
