from decimal import Decimal

import pytest

from backend.receipts.extractor import extract_receipt
from backend.receipts.financial_verifier import verify_financial_consistency
from backend.receipts.ocr_engine import OCRLine, OCRResult
from tests.receipt_financial_fixtures import FINANCIAL_RECEIPTS


def verify(*lines):
    ocr = OCRResult(tuple(line if isinstance(line, OCRLine) else OCRLine(line) for line in lines))
    receipt = extract_receipt(ocr)
    result = verify_financial_consistency(ocr, receipt)
    assert receipt.amount == result.payable_amount
    return result


@pytest.mark.parametrize("status", FINANCIAL_RECEIPTS)
def test_synthetic_verification_outcomes(status):
    result = verify(*FINANCIAL_RECEIPTS[status])
    assert result.status == status
    assert result.currency == "INR"
    assert [(item.kind, item.amount) for item in result.components] == [
        ("subtotal", Decimal("100.00")), ("tax", Decimal("18.00")), ("discount", Decimal("5.00")),
    ]
    if status == "inconclusive":
        assert result.method is result.expected_amount is result.difference is result.tolerance is None
        assert "whether the subtotal includes tax" in result.warnings[0]
    else:
        assert result.method == "tax_exclusive"
        assert result.expected_amount == Decimal("113.00")
        assert result.difference == (Decimal("0.00") if status == "consistent" else Decimal("-3.00"))
        assert result.tolerance == Decimal("0.01")
        assert result.model_dump(mode="json")["expected_amount"] == "113.00"


@pytest.mark.parametrize(("tax_lines", "expected", "labels"), [
    (("GST 18.00",), "118.00", ["GST"]),
    (("CGST 9.00", "SGST 9.00"), "118.00", ["CGST", "SGST"]),
    (("GST total 18.00", "CGST 9.00", "SGST 9.00", "Total tax 18.00"), "118.00",
     ["GST", "CGST", "SGST", "Total tax"]),
    (("IGST 18.00",), "118.00", ["IGST"]),
    (("Total tax 8.00", "Sales tax 8.00"), "108.00", ["Total tax", "Sales tax"]),
])
def test_tax_breakdowns_and_aggregates_are_counted_once(tax_lines, expected, labels):
    result = verify("Subtotal (excl. GST) 100.00", *tax_lines, f"Total INR {expected}")
    assert result.status == "consistent"
    assert result.expected_amount == Decimal(expected)
    assert [item.label for item in result.components if item.kind == "tax"] == labels


def test_aggregate_and_itemized_discounts_are_counted_once():
    result = verify(
        "Subtotal before tax 100.00", "GST 18.00", "Coupon discount -2.00",
        "Member discount 3.00", "Total discounts 5.00", "Total INR 113.00",
    )
    assert result.status == "consistent"
    assert result.expected_amount == Decimal("113.00")
    assert [item.amount for item in result.components if item.kind == "discount"] == [
        Decimal("2.00"), Decimal("3.00"), Decimal("5.00"),
    ]


@pytest.mark.parametrize(("line", "correct_total", "wrong_total"), [
    ("Environmental levy 3.00", "78.00", "75.00"),
    ("Handling surcharge 4.50", "79.50", "75.00"),
    ("Coupon 5.00", "70.00", "75.00"),
    ("Coupon -5.00", "70.00", "75.00"),
])
def test_named_adjustments_change_payable_and_cannot_be_ignored(line, correct_total, wrong_total):
    assert verify("Tax exempt", "Subtotal 75.00", line, f"Total INR {correct_total}").status == "consistent"
    assert verify("Tax exempt", "Subtotal 75.00", line, f"Total INR {wrong_total}").status == "mismatch"


def test_itemized_adjustments_not_double_counted_with_aggregate():
    result = verify("Subtotal incl. tax 80.00", "Handling surcharge 3.00", "Environmental levy 2.00",
                    "Total charges 5.00", "Coupon 2.00", "Total discounts 2.00", "Total EUR 83.00")
    assert result.status == "consistent"
    assert result.expected_amount == Decimal("83.00")


@pytest.mark.parametrize("line", ["Packaging surcharge 3.00", "Adjustment +4.00", "Credit card surcharge 2.00",
                                  "Environmental levy -3.00", "Coupon 5%"])
def test_unresolved_adjustment_prevents_consistent_classification(line):
    result = verify("Tax exempt", "Subtotal 75.00", line, "Total INR 75.00")
    assert result.status == "inconclusive"
    assert result.expected_amount is None


def test_unrecognized_financial_adjustment_before_subtotal_is_uncertain():
    result = verify("Packaging surcharge 3.00", "Subtotal including tax 75.00", "Total INR 75.00")
    assert result.status == "inconclusive"


def test_item_described_as_fee_before_subtotal_is_not_a_separate_adjustment():
    result = verify("Parking fee 50.00", "Subtotal before tax 50.00", "Tax 5.00", "Total INR 55.00")
    assert result.status == "consistent"


def test_item_price_and_tender_are_not_unknown_adjustments():
    result = verify("Bakery goods 75.00", "Tax exempt", "Subtotal 75.00", "Coupon code XZ123", "Cash 100.00",
                    "Change 25.00", "Total INR 75.00")
    assert result.status == "consistent"


@pytest.mark.parametrize(("payable", "status"), [("17.678", "consistent"), ("17.680", "mismatch")])
def test_three_decimal_components_use_verified_currency_context(payable, status):
    result = verify("Subtotal before tax 17.250", "Tax 0.425", "Rounding adjustment +0.003", f"Total KWD {payable}")
    assert result.status == status
    assert result.expected_amount == Decimal("17.678")
    assert result.tolerance == Decimal("0.001")


def test_ambiguous_grouping_in_three_decimal_currency_remains_inconclusive():
    result = verify("Subtotal before tax 1,234", "Tax 0.125", "Total KWD 1.359")
    assert result.status == "inconclusive"


@pytest.mark.parametrize("subtotal", ["Subtotal (incl. VAT) 118.00", "Net amount before tax 100.00"])
def test_explicit_tax_basis_determines_whether_tax_is_added(subtotal):
    result = verify(subtotal, "VAT 18.00", "Total INR 118.00")
    assert result.status == "consistent"
    assert result.method == ("tax_inclusive" if "incl." in subtotal else "tax_exclusive")
    assert result.expected_amount == Decimal("118.00")


@pytest.mark.parametrize(("heading", "subtotal", "tax_lines", "method"), [
    ("TAX INVOICE", "Subtotal before tax 100.00", ("Tax 18.00",), "tax_exclusive"),
    ("Tax  Invoice #8132", "Subtotal incl. VAT 118.00", ("VAT 18.00",), "tax_inclusive"),
    ("Tax Receipt", "Subtotal before tax 100.00", ("Tax", "18.00"), "tax_exclusive"),
    ("Tax-Bill: A-1042", "Subtotal before tax 100.00", ("Sales tax 18.00",), "tax_exclusive"),
])
def test_document_headings_do_not_supply_a_tax_component(heading, subtotal, tax_lines, method):
    result = verify(heading, subtotal, *tax_lines, "Total INR 118.00")
    assert (result.status, result.method) == ("consistent", method)
    assert result.expected_amount == Decimal("118.00")
    assert [item.amount for item in result.components if item.kind == "tax"] == [Decimal("18.00")]
    assert result.warnings == []


@pytest.mark.parametrize(("tax_lines", "warning"), [
    (("Tax",), "Total tax has no reliably associated monetary amount."),
    (("Tax N/A",), "Total tax has an invalid or unclear monetary amount."),
    (("GST 18.00", "CGST 8.00", "SGST 8.00"), "GST disagrees with its printed breakdown."),
])
def test_document_heading_preserves_genuine_tax_uncertainty(tax_lines, warning):
    result = verify("TAX INVOICE", "Subtotal before tax 100.00", *tax_lines, "Total INR 118.00")
    assert result.status == "inconclusive"
    assert result.expected_amount is None
    assert result.payable_amount == Decimal("118.00")
    assert set(result.warnings) - {"The tax-exclusive subtotal needs a printed tax amount or a tax exemption."} == {
        warning,
    }


@pytest.mark.parametrize(("qualifier", "subtotal", "method"), [
    ("VAT included in subtotal", "118.00", "tax_inclusive"),
    ("Subtotal includes VAT", "118.00", "tax_inclusive"),
    ("VAT excluded from subtotal", "100.00", "tax_exclusive"),
    ("VAT is not included in the subtotal", "100.00", "tax_exclusive"),
    ("Subtotal excludes VAT", "100.00", "tax_exclusive"),
])
def test_standalone_statement_can_establish_tax_basis_when_it_names_the_subtotal(qualifier, subtotal, method):
    result = verify(f"Subtotal {subtotal}", "VAT 18.00", qualifier, "Total INR 118.00")
    assert result.status == "consistent"
    assert result.method == method
    assert result.expected_amount == Decimal("118.00")


@pytest.mark.parametrize(("qualifier", "payable"), [
    ("Prices include GST", "100.00"),
    ("Tax included", "100.00"),
    ("Prices exclude GST", "118.00"),
    ("Tax excluded", "118.00"),
])
def test_general_tax_statements_cannot_determine_subtotal_treatment(qualifier, payable):
    result = verify("Subtotal 100.00", "GST 18.00", qualifier, f"Total INR {payable}")
    assert result.status == "inconclusive"
    assert result.expected_amount is None
    assert any("whether the subtotal includes tax" in warning for warning in result.warnings)


def test_explicitly_included_discounts_and_charges_are_not_counted_again():
    result = verify(
        "Subtotal incl. VAT 118.00", "Discount included in subtotal",
        "Fees included in subtotal", "Discount 5.00", "Service charge 1.00", "VAT 18.00", "Total INR 118.00",
    )
    assert result.status == "consistent"
    assert result.expected_amount == Decimal("118.00")
    assert "includes discounts" in result.explanation
    assert "includes fees" in result.explanation


@pytest.mark.parametrize(("statement", "component", "total", "label"), [
    ("All prices include discounts", "Discount 5.00", "100.00", "discounts"),
    ("Discounts are included", "Discount 5.00", "100.00", "discounts"),
    ("All prices exclude discounts", "Discount 5.00", "95.00", "discounts"),
    ("All prices include fees", "Service charge 5.00", "100.00", "fees"),
    ("Fees are included", "Service charge 5.00", "100.00", "fees"),
    ("All prices exclude fees", "Service charge 5.00", "105.00", "fees"),
    ("All amounts do not include fees", "Service charge 5.00", "105.00", "fees"),
])
def test_general_adjustment_statements_leave_subtotal_treatment_unresolved(statement, component, total, label):
    result = verify("Tax exempt", "Subtotal 100.00", component, statement, f"Total INR {total}")
    assert result.status == "inconclusive"
    assert result.expected_amount is None
    assert f"The receipt does not establish whether the subtotal includes {label}." in result.warnings


def test_subtotal_scope_on_one_qualifier_does_not_extend_to_an_unscoped_qualifier():
    result = verify(
        "Subtotal 118.00", "VAT 18.00", "Service charge 2.00",
        "Tax included in subtotal; fees included", "Total INR 118.00",
    )
    assert result.status == "inconclusive"
    assert result.expected_amount is None
    assert result.warnings == ["The receipt does not establish whether the subtotal includes fees."]


@pytest.mark.parametrize(("adjustment", "component", "total"), [
    ("Discount excluded from subtotal", "Discount 5.00", "95.00"),
    ("Fees excluded from subtotal", "Service charge 5.00", "105.00"),
])
def test_an_explicitly_excluded_adjustment_requires_a_printed_amount(adjustment, component, total):
    prefix = ("No tax charged", "Subtotal 100.00", adjustment)
    assert verify(*prefix, "Total INR 100.00").status == "inconclusive"
    result = verify(*prefix, component, f"Total INR {total}")
    assert result.status == "consistent"
    assert result.expected_amount == Decimal(total)


@pytest.mark.parametrize("statement", ["Prices exclude discounts", "All prices do not include discounts"])
def test_a_general_statement_conflicting_with_a_subtotal_qualifier_is_inconclusive(statement):
    result = verify(
        "Tax exempt", "Subtotal after discounts INR 100.00", "Discount 5.00",
        statement, "Total INR 100.00",
    )
    assert result.status == "inconclusive"
    assert result.expected_amount is None
    assert any("conflicting indicators for discounts" in warning for warning in result.warnings)


@pytest.mark.parametrize(("rounding", "total", "adjustment"), [
    ("+0.02", "120.02", "0.02"), ("-0.02", "119.98", "-0.02"),
    ("(0.02)", "119.98", "-0.02"), ("0.02-", "119.98", "-0.02"),
])
def test_additional_charges_and_signed_rounding(rounding, total, adjustment):
    result = verify(
        "Subtotal before tax 100.00", "GST 18.00", "Service charges 1.50", "Additional fee 0.50",
        f"Round off {rounding}", f"Total INR {total}",
    )
    assert result.status == "consistent"
    assert result.expected_amount == Decimal(total)
    assert result.components[-1].amount == Decimal(adjustment)


@pytest.mark.parametrize(("subtotal", "total", "currency", "status", "tolerance"), [
    ("100.00", "100.01", "INR", "consistent", "0.01"),
    ("100.00", "99.98", "INR", "mismatch", "0.01"),
    ("1000.00", "1000.001", "EUR", "consistent", "0.001"),
    ("1000.00", "1000.002", "EUR", "mismatch", "0.001"),
    ("100", "101", "JPY", "consistent", "1"),
    ("100", "102", "JPY", "mismatch", "1"),
    ("100", "101", "CHF", "mismatch", "0.01"),
    ("100", "101", "IDR", "mismatch", "0.01"),
    ("1000.000", "1000.001", "KWD", "consistent", "0.001"),
    ("1000.000", "1000.002", "KWD", "mismatch", "0.001"),
    ("1000.995", "1001", "BHD", "mismatch", "0.001"),
])
def test_currency_and_printed_precision_tolerance(subtotal, total, currency, status, tolerance):
    result = verify("Tax exempt", f"Subtotal {subtotal}", f"Total {currency} {total}")
    assert result.currency == currency
    assert result.status == status
    assert result.tolerance == Decimal(tolerance)


def test_unknown_currency_precision_cannot_produce_a_consistency_result():
    ocr = OCRResult((OCRLine("No tax charged"), OCRLine("Subtotal 100.00"), OCRLine("Total ABC 100.00")))
    extracted = extract_receipt(ocr)
    assert extracted.amount == Decimal("100.00")
    assert extracted.currency is None
    for receipt in (extracted, extracted.model_copy(update={"currency": "ABC"})):
        result = verify_financial_consistency(ocr, receipt)
        assert result.status == "inconclusive"
        assert result.expected_amount is result.difference is result.tolerance is None
        assert result.payable_amount == Decimal("100.00")


@pytest.mark.parametrize(("lines", "warning"), [
    (("GST 18.00", "Total INR 118.00"), "subtotal is missing"),
    (("Subtotal before tax 100.00", "GST 18.00"), "payable total is missing"),
    (("Subtotal 100.00", "GST 18.00", "Total INR 118.00"), "whether the subtotal includes tax"),
    (("Subtotal before tax 100.00", "Total INR 100.00"), "needs a printed tax amount"),
    (("Subtotal before tax 100.00", "GST 18%", "Total INR 118.00"), "GST has no reliably associated"),
    (("Subtotal before tax 100.00", "GST 18.00", "Discount 5%", "Total INR 113.00"),
     "Total discount has no reliably associated"),
    (("Subtotal before tax 100.00", "Subtotal before tax 99.00", "GST 18.00", "Total INR 118.00"),
     "Subtotal has conflicting"),
    (("Subtotal before tax 100.00", "GST 18.00", "CGST 8.00", "SGST 8.00", "Total INR 118.00"),
     "GST disagrees"),
    (("Subtotal before tax 100.00", "CGST 9.00", "CGST 9.00", "Total INR 118.00"),
     "CGST has conflicting"),
    (("Subtotal before tax 100.00", "VAT 18.00", "Sales tax 18.00", "Total INR 118.00"),
     "named taxes may overlap"),
    (("Subtotal before tax 100.00", "GST 18.00", "Discount 8.00", "Member discount 4.00", "Total INR 110.00"),
     "Total discount disagrees"),
    (("Subtotal before tax 100.00", "Prices include GST", "GST 18.00", "Total INR 118.00"),
     "conflicting tax inclusion"),
    (("Subtotal before tax CHF 100.00", "VAT EUR 18.00", "Total CHF 118.00"),
     "VAT has conflicting or different currency"),
    (("Subtotal before tax 100.00", "GST 18.00", "Total $118.00"), "currency is unresolved"),
    (("Subtotal before tax 100.00", "GST 18.00", "Total 118.00"), "currency is unresolved"),
])
def test_ambiguous_missing_or_mixed_evidence_is_inconclusive(lines, warning):
    result = verify(*lines)
    assert result.status == "inconclusive"
    assert result.expected_amount is result.difference is result.tolerance is None
    assert any(warning in message for message in result.warnings)


@pytest.mark.parametrize("invalid", [
    "GST -18.00", "GST NaN", "Service charge Infinity", "Round off 0.02", "Subtotal -100.00",
])
def test_invalid_financial_values_are_not_included(invalid):
    result = verify("Subtotal before tax 100.00", invalid, "Total INR 100.00")
    assert result.status == "inconclusive"
    assert result.expected_amount is None
    assert any("invalid or unclear" in warning for warning in result.warnings)
    assert [(item.kind, item.amount) for item in result.components] == [("subtotal", Decimal("100.00"))]


def test_only_printed_monetary_components_are_returned():
    result = verify(
        "Tax exempt", "Subtotal CHF 100.00", "Receipt 55781", "Qty 3", "Points 750",
        "Cash tendered 120.00", "Change 20.00", "Total CHF 100.00", "Equivalent EUR 104.21",
    )
    assert result.status == "consistent"
    assert [(item.label, item.amount, item.currency) for item in result.components] == [
        ("Subtotal", Decimal("100.00"), "CHF"),
    ]
    assert result.expected_amount == Decimal("100.00")


def box(x, y, width=40, height=10):
    return ((x, y), (x + width, y), (x + width, y + height), (x, y + height))


def test_adjacent_and_geometry_associated_amounts():
    result = verify(
        "Subtotal before tax", "100.00",
        OCRLine("CGST @ 9%", box(20, 50)), OCRLine("9.00", box(180, 50)),
        "SGST", "9.00", "Total INR 118.00",
    )
    assert result.status == "consistent"
    assert [item.amount for item in result.components] == [Decimal("100.00"), Decimal("9.00"), Decimal("9.00")]


def test_same_ocr_box_cannot_supply_two_components():
    result = verify(
        OCRLine("Subtotal before tax", box(10, 50)),
        OCRLine("GST", box(60, 50)), OCRLine("100.00", box(180, 50)), "Total INR 200.00",
    )
    assert result.status == "inconclusive"
    assert not result.components
    assert any("conflicting financial evidence" in warning for warning in result.warnings)
