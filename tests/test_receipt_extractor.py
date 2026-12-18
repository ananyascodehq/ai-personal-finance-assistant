from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend.receipts.extractor import extract_receipt
from backend.receipts.ocr_engine import OCRLine, OCRResult
from backend.receipts.schemas import ExtractedReceipt


def extract(*lines, **settings):
    ocr = OCRResult(tuple(line if isinstance(line, OCRLine) else OCRLine(line) for line in lines))
    return extract_receipt(ocr, **settings)


def box(x, y, width=60, height=12):
    return ((x, y), (x + width, y), (x + width, y + height), (x, y + height))


def test_extracts_all_fields_and_preserves_raw_text():
    lines = ("O’Neil & Sons, Ltd.", "Purchase date: 2026-12-05 09:12", "Grand Total: INR 950.0500")
    result = extract(*lines)

    assert result.merchant == "O’Neil & Sons, Ltd."
    assert result.date == date(2026, 12, 5)
    assert result.amount == Decimal("950.0500")
    assert str(result.amount) == "950.0500"
    assert result.currency == "INR"
    assert result.warnings == []
    assert result.raw_text == "\n".join(lines)


@pytest.mark.parametrize("name", ["NORTH STAR MART", "Nook and Needle", "market house", "Nook"])
def test_merchant_is_preserved_in_any_case(name):
    assert extract("TAX INVOICE", "Invoice No: ABC-19", name, "Date: 2026-12-05").merchant == name


@pytest.mark.parametrize("heading", [
    "TAX-INVOICE", "Tax  Invoice #8132", "Tax Receipt", "Tax-Bill: A-1042", "Tax Invoice 123", "Tax Invoice Original Copy",
])
def test_tax_document_headings_are_skipped_before_merchant(heading):
    assert extract(heading, "Cedar Market", "Date: 2026-12-05").merchant == "Cedar Market"


@pytest.mark.parametrize("merchant", ["Tax Invoice Solutions", "Tax-Invoice Labs", "Tax Receipt North"])
def test_tax_heading_words_can_be_part_of_a_merchant_name(merchant):
    assert extract(merchant, "Date: 2026-12-05").merchant == merchant


def test_skips_headers_addresses_ids_and_payment_labels():
    result = extract(
        "TAX INVOICE", "Invoice No: 1001", "50 Hill Street", "Cedar Road", "GSTIN 07ABCDE1234Z",
        "Tel: 9876543210", "Payment: Card", "Transaction ID: AB-12", "Date: 2026-12-05",
        "Bread", "32.50", "Total: 32.50",
    )
    assert result.merchant is None
    assert result.date == date(2026, 12, 5)
    assert result.amount == Decimal("32.50")
    assert any("Merchant name is missing" in warning for warning in result.warnings)


def test_explicit_split_merchant_resolves_header_with_multiple_names():
    result = extract("Trading Centre", "Merchant:", "Nook & Needle", "Date: 2026-12-05")
    assert result.merchant == "Nook & Needle"


def test_missing_split_merchant_stops_at_the_date():
    result = extract("Merchant:", "30.07.2007", "COFFEE", "Total CHF 54.50")
    assert result.merchant is None
    assert any("Merchant name is missing" in warning for warning in result.warnings)


def test_ambiguous_merchant_is_left_missing():
    result = extract("Nook & Needle", "Cedar Trading Company", "Date: 2026-12-05", "Total 75")
    assert result.merchant is None
    assert any("Merchant name is ambiguous" in warning for warning in result.warnings)
    assert result.amount == Decimal("75")


def test_item_name_with_separate_price_is_not_a_merchant():
    assert extract("Receipt", "Coffee", "15.00", "Total 15.00").merchant is None


@pytest.mark.parametrize(("header", "merchant"), [
    (("Nook &", "Needle", "Private Limited"), "Nook & Needle Private Limited"),
    (("Seller:", "Nook & Needle", "LLC"), "Nook & Needle LLC"),
    (("Nook & Needle", "50 Hill Street, Cedar Grove", "Tel: 9876543210",
      "Website: example.test", "Fax: 1234567890"), "Nook & Needle"),
    (("Nook & Needle", "Branch: Cedar Grove", "Outlet #42"), "Nook & Needle"),
])
def test_merchant_continuations_and_header_metadata(header, merchant):
    assert extract(*header, "Date: 2026-12-05", "Total 75").merchant == merchant


@pytest.mark.parametrize("text", [
    "29/02/2024", "29-02-2024", "2024-02-29", "29.02.2024", "29 Feb 2024",
    "29 February 2024", "29 feb. 2024 14:37", "2024-02-29T14:37:10",
    "2024/02/29", "February 29, 2024", "Feb. 29 2024",
])
def test_supported_dates_and_leap_year(text):
    result = extract(f"Date: {text}")
    assert result.date == date(2024, 2, 29)
    assert not any("date" in warning.lower() for warning in result.warnings)


@pytest.mark.parametrize("text", ["29/02/2023", "31/04/2026", "13/13/2026", "2026-00-12", "12 Whim 2026", "2026-12-05xx",
                                  "February 29, 2023", "2026/04/31", "2026/12-05"])
def test_invalid_dates_are_not_corrected(text):
    result = extract(f"Transaction Date: {text}")
    assert result.date is None
    assert any("date is invalid" in warning for warning in result.warnings)


@pytest.mark.parametrize("day_first, expected", [(True, date(2026, 12, 5)), (False, date(2026, 5, 12))])
def test_configurable_ambiguous_numeric_date(day_first, expected):
    result = extract("Receipt date:", "05/12/2026 13:15", day_first=day_first)
    assert result.date == expected
    assert any(("day-first" if day_first else "month-first") in warning for warning in result.warnings)


def test_explicit_date_outweighs_unlabelled_or_unrelated_dates():
    result = extract(
        "2026-11-30", "Expiry date", "2026-12-27", "Printed on 2026-12-06",
        "Mfg: 2026-09-02", "Invoice date:", "2026-12-05", "Payment due 2026-12-20",
    )
    assert result.date == date(2026, 12, 5)
    assert extract("Expiry", "2026-12-27").date is None


def test_conflicting_trusted_dates_are_unresolved():
    result = extract("Invoice date: 2026-12-04", "Receipt date: 2026-12-05")
    assert result.date is None
    assert any("date is ambiguous" in warning for warning in result.warnings)


def test_invalid_labelled_date_is_not_replaced_by_unlabelled_date():
    result = extract("2026-10-30", "Transaction Date: illegible")
    assert result.date is None
    assert any("date is invalid" in warning for warning in result.warnings)


def test_identical_date_repeated_in_two_formats():
    result = extract("Date: 2026-12-05", "Invoice date: 05/12/2026")
    assert result.date == date(2026, 12, 5)
    assert not any("date" in warning.lower() for warning in result.warnings)


def test_new_date_formats_keep_priorities_and_merchant_boundary():
    result = extract("Cedar Books", "Transaction Date: Apr 21, 2025", "Expiry date: 2026/04/30",
                     "Printed on May 2, 2025", "Book 400", "Total INR 400")
    assert result.merchant == "Cedar Books"
    assert result.date == date(2025, 4, 21)
    assert extract("Purchase date: 2025/04/21", "Payment date: Apr 22, 2025").date is None


@pytest.mark.parametrize("label", ["TOTAL", "Grand Total", "NET TOTAL", "BILL TOTAL", "AMOUNT PAID",
                                   "AMOUNT PAYABLE", "TOTAL PAYABLE", "TOTAL AMOUNT", "NET PAYABLE", "Balance due"])
def test_same_line_final_payment_labels(label):
    assert extract(f"{label}: 95.00").amount == Decimal("95.00")


@pytest.mark.parametrize("text, expected, currency", [
    ("1,234.50", "1234.50", None), ("12,34,567.8500", "1234567.8500", None),
    ("1,234,567", "1234567", None), ("1.234,50 EUR", "1234.50", "EUR"),
    ("₹1\u202f234.50", "1234.50", "INR"), ("INR Rs. 20.45", "20.45", "INR"),
    ("(INR) 1234.567", "1234.567", "INR"), ("CAD $15.25", "15.25", "CAD"),
])
def test_amount_formats_and_exact_precision(text, expected, currency):
    result = extract(f"AMOUNT PAYABLE: {text}")
    assert str(result.amount) == expected
    assert result.currency == currency
    if currency and currency != "INR":
        assert any("needs review" in warning for warning in result.warnings)


@pytest.mark.parametrize(("lines", "expected", "currency"), [
    (("Total KWD 72.315",), "72.315", "KWD"),
    (("Currency: OMR", "Amount due 16.275"), "16.275", "OMR"),
    (("Total payable ￥ 42.50",), "42.50", "¥"),
    (("Total", "￥", "51.40"), "51.40", "¥"),
    (("TOTAL92.40",), "92.40", None),
])
def test_explicit_three_decimal_currency_and_narrow_ocr_normalization(lines, expected, currency):
    result = extract(*lines)
    assert (result.amount, result.currency) == (Decimal(expected), currency)
    if currency == "¥":
        assert any("ambiguous" in warning for warning in result.warnings)


@pytest.mark.parametrize("lines", [
    ("TOTAL USD 12.345",), ("Total KWD 1,234",), ("TOTAL 12.345",),
    ("Subtotal92.40",), ("TOTAL9240",), ("Previous balance due 92.40",),
    ("Amount due INR 92.40", "Balance due INR 71.25"),
])
def test_new_amount_support_keeps_ambiguous_and_nonpayable_values_unresolved(lines):
    assert extract(*lines).amount is None


def test_split_amount_and_currency_label():
    result = extract("TOTAL (INR)", "1615.75")
    assert result.amount == Decimal("1615.75")
    assert result.currency == "INR"


def test_foreign_currency_declared_separately_requires_review():
    result = extract("Currency: EUR", "TOTAL 30.00")
    assert result.amount == Decimal("30.00")
    assert result.currency == "EUR"
    assert any("EUR needs review" in warning for warning in result.warnings)


@pytest.mark.parametrize("lines", [
    ("Currency: EUR", "TOTAL USD 30.00"),
    ("TOTAL USD 30.00 INR",),
    ("TOTAL 30.00", "Subtotal USD 29.00", "Equivalent EUR 25.00"),
    ("TOTAL USD 30.00", "TOTAL EUR 30.00"),
    ("TOTAL XYZ 30.00",),
    ("TOTAL 30.00 XYZ",),
])
def test_unresolved_currency_keeps_a_reliable_payable_number(lines):
    result = extract(*lines)
    assert (result.amount, result.currency) == (Decimal("30.00"), None)
    assert any("currency is ambiguous or unrecognized" in warning for warning in result.warnings)


@pytest.mark.parametrize(("notation", "currency"), [
    ("$54.50", "$"), ("¥54.50", "¥"), ("Rs. 54.50", "RS"),
    ("CHF54.50", "CHF"), ("54.50 €", "EUR"), ("USD 54.50", "USD"),
    ("GBP 54.50", "GBP"), ("£54.50", "GBP"), ("PKR Rs 54.50", "PKR"),
    ("54.50 SEK", "SEK"), ("MXN 54.50", "MXN"),
])
def test_explicit_and_ambiguous_currency_notation(notation, currency):
    result = extract(f"Total: {notation}")
    assert (result.amount, result.currency) == (Decimal("54.50"), currency)
    expected_warning = "ambiguous" if currency in {"$", "¥", "RS"} else "cannot be saved directly as INR"
    assert any(expected_warning in warning for warning in result.warnings)


@pytest.mark.parametrize("total", [
    ("Total: CHF 54.50",),
    ("Amount payable: 54.50 CHF",),
    ("Total", "CHF", "54.50"),
    ("Total CHF 54.50 (Equivalent EUR 36.33)",),
])
def test_swiss_payable_is_selected_ahead_of_separately_labelled_equivalent(total):
    result = extract("Alpine House", "Silver Ridge", "30.07.2007", *total, "Total: equivalent EUR 36.33")
    assert result.merchant is None
    assert result.date == date(2007, 7, 30)
    assert (result.amount, result.currency) == (Decimal("54.50"), "CHF")
    assert any("equivalent" in warning for warning in result.warnings)


@pytest.mark.parametrize("totals", [
    ("Total 54.50", "Equivalent EUR 36.33"),
    ("Total 54.50", "EUR 36.33"),
    ("Amount payable 54.50 (Equivalent EUR 36.33)",),
])
def test_unmarked_swiss_payable_is_retained_without_using_the_equivalent(totals):
    result = extract(*totals)
    assert (result.amount, result.currency) == (Decimal("54.50"), None)
    assert any("currency is ambiguous" in warning for warning in result.warnings)


@pytest.mark.parametrize("totals", [
    ("Total CHF 54.50", "Total EUR 36.33"),
    ("Total CHF 54.50 / EUR 36.33",),
])
def test_swiss_total_is_withheld_when_the_payable_amount_cannot_be_distinguished(totals):
    result = extract(*totals)
    assert (result.amount, result.currency) == (None, None)
    assert any("ambiguous" in warning for warning in result.warnings)


def test_spatial_amount_can_precede_label_in_ocr_order():
    result = extract(
        OCRLine("45.00", box(230, 100)), OCRLine("TOTAL", box(15, 100)),
        OCRLine("19.00", box(230, 121)),
    )
    assert result.amount == Decimal("45.00")


def test_spatial_amount_uses_sloped_printed_row():
    rotated_label = ((10, 120), (70, 108), (72, 120), (12, 132))
    result = extract(OCRLine("45.00", box(210, 80)), OCRLine("TOTAL", rotated_label))
    assert result.amount == Decimal("45.00")


def test_wide_receipt_row_with_small_label_box_tilt():
    label = ((10, 100), (90, 103), (89, 143), (9, 140))
    lines = [OCRLine("Balance due", label), OCRLine("JPY 2710", box(730, 100, 120, 40))]
    assert (extract(*lines).amount, extract(*lines).currency) == (Decimal("2710"), "JPY")
    assert extract(*lines, OCRLine("JPY 2850", box(950, 100, 120, 40))).amount is None
    assert extract(OCRLine("Balance due", label), OCRLine("JPY 2710", box(730, 160, 120, 40))).amount is None


def test_amount_ignores_subtotal_tax_discount_cash_and_change():
    result = extract(
        "Rice 500.00", "SUB TOTAL 500.00", "TOTAL TAX 25.00", "GST 25.00", "Discount 10.00",
        "Total 515.00", "Cash Tendered 1000.00", "Change 485.00", "Receipt No: 500293",
    )
    assert result.amount == Decimal("515.00")


def test_explicit_payable_outweighs_bare_total_and_flags_difference():
    result = extract("TOTAL 90.00", "AMOUNT PAYABLE 85.00")
    assert result.amount == Decimal("85.00")
    assert any("less specific total differs" in warning for warning in result.warnings)


@pytest.mark.parametrize("lines", [
    ("GRAND TOTAL 150.00", "AMOUNT PAYABLE 140.00"), ("TOTAL 1,234",),
    ("TOTAL 1.234",), ("TOTAL 10.00", "TOTAL sometimes"),
])
def test_conflicting_or_ambiguous_amounts_are_unresolved(lines):
    result = extract(*lines)
    assert result.amount is None
    assert any("amount is ambiguous" in warning for warning in result.warnings)


@pytest.mark.parametrize(("lines", "currency"), [
    (("Total INR 500.00", "Total INR 550.00"), "INR"),
    (("Grand total CHF 54.50", "Amount payable CHF 59.50", "Total INR 1823.35"), "CHF"),
    (("Total USD $14.00", "Total 15.00 USD (Equivalent EUR 13.25)", "Total equivalent INR 1260.00"), "USD"),
    (("Total", "EUR", "20.00", "Total (EUR)", "25.00"), "EUR"),
    (("Total INR 500.00", "Total USD 550.00"), None),
    (("Total $14.00", "Total $15.00"), None),
    (("Total USD 14.00", "Total $15.00"), None),
    (("Total INR 500.00", "Total 550.00", "Currency: INR"), None),
    (("Total INR 500.00", "Total INR 550.00", "Currency: CHF"), None),
    (("Total INR 500.00", "Total INR 0.00"), None),
])
def test_conflicting_payables_keep_only_currency_established_by_each_candidate(lines, currency):
    result = extract(*lines)
    assert (result.amount, result.currency) == (None, currency)
    assert result.foreign_only is (currency not in (None, "INR"))
    assert any("amount is ambiguous" in warning for warning in result.warnings)


@pytest.mark.parametrize("number", ["twelve", "NaN", "Infinity", "12,34,56", "10.00 15.00", "54.50 TAX"])
def test_invalid_amounts_are_unresolved(number):
    result = extract(f"Total: {number}")
    assert result.amount is None
    assert any("amount is invalid" in warning for warning in result.warnings)


@pytest.mark.parametrize("number", ["0", "0.00", "-12.50", "(12.50)", "12.50-"])
def test_non_positive_amounts_require_review(number):
    result = extract(f"Total: {number}")
    assert result.amount is None
    assert any("zero or negative" in warning for warning in result.warnings)


def test_positive_value_on_refund_is_not_a_positive_expense():
    result = extract("CREDIT NOTE", "TOTAL 20.00")
    assert result.amount is None
    assert any("Refund or credit receipts" in warning for warning in result.warnings)


def test_refund_heading_does_not_hide_readable_merchant():
    result = extract("REFUND RECEIPT", "Cedar Travel", "Date: 2025-03-17", "Total INR 42.50")
    assert result.merchant == "Cedar Travel"
    assert result.amount is None


def test_refund_policy_does_not_turn_a_sale_into_a_credit_receipt():
    result = extract("North Store", "Refund policy applies within 15 days", "TOTAL 20.00")
    assert result.amount == Decimal("20.00")


@pytest.mark.parametrize("lines", [
    ("Phone 1234567890", "Subtotal: 128.00", "Cash tendered 500", "Change 300"),
    ("Total", "1234567890"), ("TOTAL", "Receipt No: 12345"),
    ("Total", "Equivalent EUR 36.33"), ("Total", "VAT 10.00"),
])
def test_unrelated_numbers_do_not_fill_a_missing_amount(lines):
    result = extract(*lines)
    assert result.amount is result.currency is None
    assert any("amount is missing" in warning for warning in result.warnings)


def test_empty_ocr_and_independent_warning_defaults():
    result = extract()
    assert (result.merchant, result.date, result.amount, result.category) == (None, None, None, None)
    assert result.raw_text == ""
    assert len(result.warnings) == 3
    first = ExtractedReceipt()
    first.warnings.append("Review")
    assert ExtractedReceipt().warnings == []


def test_partial_extraction_from_malformed_and_multiline_ocr_text():
    result = extract(
        "\x00 ???\nTAX INVOICE", "Date: 2026-12-05", OCRLine("TOTAL\n38.00", box(20, 50)), " \t ",
    )
    assert result.merchant is None
    assert result.date == date(2026, 12, 5)
    assert result.amount == Decimal("38.00")
    assert result.raw_text.startswith("\x00 ???")


def test_pydantic_json_uses_iso_date_and_exact_decimal_string():
    result = extract("Village Market", "Date 2026-12-05", "TOTAL 1234.5600")
    assert result.model_dump()["date"] == date(2026, 12, 5)
    assert result.model_dump(mode="json")["date"] == "2026-12-05"
    assert result.model_dump(mode="json")["amount"] == "1234.5600"
    assert ExtractedReceipt.model_validate_json(result.model_dump_json()) == result
    with pytest.raises(ValidationError):
        ExtractedReceipt(amount=Decimal("Infinity"))
