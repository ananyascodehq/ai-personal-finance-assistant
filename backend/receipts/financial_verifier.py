"""Compare the payable total with a reliably labelled receipt breakdown."""

import re
from dataclasses import dataclass
from decimal import Decimal, localcontext

from .extractor import (
    AMBIGUOUS_CURRENCIES,
    CURRENCY_MINOR_UNITS,
    TAX_DOCUMENT_HEADING,
    _FINAL_AMOUNT,
    _INLINE_EQUIVALENT,
    amount_line_indices,
    parse_money,
    receipt_lines,
)
from .ocr_engine import OCRResult
from .schemas import ExtractedReceipt, FinancialComponent, FinancialVerification

# The rule keys distinguish aggregates from their breakdowns.
_RULES = {
    "subtotal": (r"sub[ -]*total|net amount before tax", "subtotal", "Subtotal"),
    "sales_tax": (r"(?:total )?sales tax(?: amount)?", "tax", "Sales tax"),
    "tax": (r"(?:total )?tax(?:es)?(?: amount| total)?", "tax", "Total tax"),
    "gst": (r"(?:total )?GST(?: amount| total)?", "tax", "GST"),
    "cgst": (r"(?:total )?CGST(?: amount)?", "tax", "CGST"),
    "sgst": (r"(?:total )?SGST(?: amount)?", "tax", "SGST"),
    "igst": (r"(?:total )?IGST(?: amount)?", "tax", "IGST"),
    "vat": (r"(?:total )?VAT(?: amount)?", "tax", "VAT"),
    "discount": (r"(?:total )?discounts?(?: amount| total)?", "discount", "Total discount"),
    "coupon": (r"coupon(?: discount)?", "discount", "Coupon discount"),
    "member": (r"(?:member|membership) discount", "discount", "Member discount"),
    "promo": (r"promo(?:tional)? discount", "discount", "Promotional discount"),
    "fees": (r"(?:total )?(?:fees|charges)(?: total)?|fee amount", "charge", "Total charges"),
    "service": (r"service (?:charges?|fees?)", "charge", "Service charge"),
    "additional": (r"additional (?:charges?|fees?)", "charge", "Additional fee"),
    "delivery": (r"delivery (?:charge|fee)", "charge", "Delivery charge"),
    "convenience": (r"convenience (?:charge|fee)", "charge", "Convenience fee"),
    "handling": (r"handling (?:surcharge|charge|fee)", "charge", "Handling charge"),
    "environmental": (r"environmental levy(?: amount)?", "charge", "Environmental levy"),
    "rounding": (r"round[ -]*off|rounding(?: adjustment)?", "rounding", "Rounding adjustment"),
}
_LABEL = re.compile(
    r"^(?:" + "|".join(f"(?P<{key}>{rule[0]})" for key, rule in _RULES.items()) + r")\b",
    re.IGNORECASE,
)
_TAX = r"(?:sales tax|tax(?:es)?|GST|VAT)"
_DISCOUNTS = r"(?:discounts?|coupons?)"
_FEES = r"(?:fees?|(?:additional )?charges?|surcharges?|levy|levies)"
_INCLUDES = r"(?:incl\.?|includes?|including|inclusive of|after|with)\s+(?:all )?"
_EXCLUDES = r"(?:excl\.?|excludes?|excluding|exclusive of|before|without|do(?:es)? not include)\s+(?:all )?"
_IN_SUBTOTAL = r"in (?:the )?sub[ -]*total"
_FROM_SUBTOTAL = r"from (?:the )?sub[ -]*total"
_INCLUDED = rf"(?:(?:is|are) )?included(?: {_IN_SUBTOTAL})?"
_EXCLUDED = rf"(?:(?:is|are) )?(?:excluded(?: {_FROM_SUBTOTAL})?|not included(?: {_IN_SUBTOTAL})?)"
_TERMS = re.compile(
    rf"\b(?:(?P<tax_included>{_INCLUDES}{_TAX}|{_TAX}[ -]inclusive|{_TAX} {_INCLUDED})|"
    rf"(?P<tax_excluded>{_EXCLUDES}{_TAX}|{_TAX}[ -]exclusive|{_TAX} {_EXCLUDED})|"
    rf"(?P<tax_exempt>tax[ -]exempt|no tax(?: charged)?)|"
    rf"(?P<discount_included>{_INCLUDES}{_DISCOUNTS}|{_DISCOUNTS} {_INCLUDED})|"
    rf"(?P<discount_excluded>{_EXCLUDES}{_DISCOUNTS}|{_DISCOUNTS} {_EXCLUDED})|"
    rf"(?P<fee_included>{_INCLUDES}{_FEES}|{_FEES} {_INCLUDED})|"
    rf"(?P<fee_excluded>{_EXCLUDES}{_FEES}|{_FEES} {_EXCLUDED}))\b",
    re.IGNORECASE,
)
_SUBTOTAL_SCOPE = re.compile(rf"\b(?:{_IN_SUBTOTAL}|{_FROM_SUBTOTAL})$", re.IGNORECASE)
_GENERAL_SCOPE = re.compile(r"^(?:all )?(?:prices|amounts)(?: are)?\s+", re.IGNORECASE)
_RATE = re.compile(r"^\s*(?:\(\s*)?@?\s*[0-9]+(?:[.,][0-9]+)?\s*%\s*\)?")
_EMPTY_BRACKETS = re.compile(r"\([\s,;/]*\)|\[[\s,;/]*\]")
_UNKNOWN_ADJUSTMENT = re.compile(
    r"^(?:[\w-]+\s+){0,3}(?:adjustments?|surcharges?|levy|levies|rebates?|fees?|charges?|discounts?|coupons?)\b",
    re.IGNORECASE,
)
_PAYMENT_OR_REFERENCE = re.compile(
    r"^(?:converted (?:amount|total)|equivalent|approx(?:imately)? equivalent|coupon code|promo code)\b", re.IGNORECASE,
)


@dataclass(frozen=True)
class _Observed:
    component: FinancialComponent
    amount_line: int


def _qualifiers(text: str) -> tuple[list[re.Match[str]], str]:
    terms = list(_TERMS.finditer(text))
    remaining = _EMPTY_BRACKETS.sub("", _TERMS.sub("", text))
    return terms, remaining.strip(" \t:=;")


def _component_currency(tags: set[str], payable_currency: str | None) -> tuple[str | None, bool]:
    if payable_currency and payable_currency not in AMBIGUOUS_CURRENCIES:
        compatible = all(tag == payable_currency or payable_currency in AMBIGUOUS_CURRENCIES.get(tag, ()) for tag in tags)
        return payable_currency, compatible
    return (next(iter(tags)) if len(tags) == 1 else None), len(tags) <= 1


def _extract_components(
    ocr: OCRResult, currency: str | None,
) -> tuple[dict[str, _Observed], set[str], set[str], list[str]]:
    lines = receipt_lines(ocr)
    # A detached numeric box already assigned to a bare payable label cannot supply a component.
    payable_boxes = {
        source
        for index, line in enumerate(lines)
        if (match := _FINAL_AMOUNT.match(line.text)) and not match["value"]
        for source in amount_line_indices(lines, index)
    }
    groups: dict[str, list[_Observed]] = {}
    terms: set[str] = set()
    unscoped_terms: set[str] = set()
    warnings: list[str] = []
    subtotal_seen = False
    for index, line in enumerate(lines):
        if TAX_DOCUMENT_HEADING.fullmatch(line.text):
            continue
        statement, remaining = _qualifiers(_GENERAL_SCOPE.sub("", line.text))
        if statement and not remaining.rstrip(".!"):
            for qualifier in statement:
                whole_receipt_exemption = (
                    qualifier.lastgroup == "tax_exempt"
                    and qualifier[0] == line.text.rstrip(".!")
                )
                target = terms if whole_receipt_exemption or _SUBTOTAL_SCOPE.search(qualifier[0]) else unscoped_terms
                target.add(qualifier.lastgroup)
            continue
        match = _LABEL.match(line.text)
        if _PAYMENT_OR_REFERENCE.match(line.text):
            continue
        if not match:
            unknown = _UNKNOWN_ADJUSTMENT.match(line.text)
            explicit_adjustment = unknown and re.search(r"\b(?:adjustments?|surcharges?|levy|levies|rebates?)$", unknown[0], re.IGNORECASE)
            if unknown and (subtotal_seen or (explicit_adjustment and re.search(r"\d", line.text[unknown.end():]))):
                warnings.append("A printed financial adjustment has an unclear meaning or amount.")
            continue
        key = match.lastgroup
        _, kind, label = _RULES[key]
        value = line.text[match.end():].strip(" \t:=")
        subtotal_terms = set()
        if key == "subtotal":
            subtotal_seen = True
            qualifiers, value = _qualifiers(value)
            subtotal_terms.update(term.lastgroup for term in (*qualifiers, *_TERMS.finditer(match[0])))
            terms.update(subtotal_terms)
        if inline_equivalent := _INLINE_EQUIVALENT.search(value):
            value = value[:inline_equivalent.start()].rstrip()
        rate = _RATE.match(value)
        if rate:
            value = value[rate.end():].strip(" \t:=")
        sources = [index] if value else amount_line_indices(lines, index, same_row_only=bool(rate))
        if not sources and subtotal_terms:
            continue
        if len(sources) != 1 or sources[0] in payable_boxes:
            warnings.append(f"{label} has no reliably associated monetary amount.")
            continue
        source = sources[0]
        amount, tags, issue = parse_money(
            value or lines[source].text, allow_nonpositive=kind != "subtotal", require_sign=kind == "rounding",
            currency_hint=currency,
        )
        if issue or amount is None or (amount < 0 and kind not in {"discount", "rounding"}):
            warnings.append(f"{label} has an invalid or unclear monetary amount.")
            continue
        component_currency, compatible = _component_currency(tags, currency)
        if not compatible:
            warnings.append(f"{label} has conflicting or different currency evidence.")
            continue
        if kind == "discount":
            amount = amount.copy_abs()
        component = FinancialComponent(kind=kind, label=label, amount=amount, currency=component_currency)
        groups.setdefault(key, []).append(_Observed(component, source))

    uses: dict[int, set[str]] = {}
    for key, observations in groups.items():
        for observation in observations:
            uses.setdefault(observation.amount_line, set()).add(key)
    components = {}
    for key, observations in groups.items():
        first = observations[0]
        repeated_detail = len(observations) > 1 and key not in {"subtotal", "tax", "gst", "discount", "fees"}
        if repeated_detail or any(
            len(uses[item.amount_line]) > 1 or item.component != first.component for item in observations
        ):
            warnings.append(f"{first.component.label} has conflicting financial evidence.")
            continue
        components[key] = first
    return components, terms, unscoped_terms, list(dict.fromkeys(warnings))


def _aggregate(
    amounts: dict[str, Decimal], total: str, detail: tuple[str, ...], warnings: list[str],
) -> Decimal | None:
    breakdown = [amounts[key] for key in detail if key in amounts]
    aggregate = amounts.get(total)
    if aggregate is not None:
        if breakdown and aggregate != sum(breakdown):
            warnings.append(f"{_RULES[total][2]} disagrees with its printed breakdown.")
        return aggregate
    return sum(breakdown) if breakdown else None


def _tax_total(amounts: dict[str, Decimal], warnings: list[str]) -> Decimal | None:
    gst = _aggregate(amounts, "gst", ("cgst", "sgst", "igst"), warnings)
    tax_amounts = {key: amounts[key] for key in ("tax", "vat", "sales_tax") if key in amounts}
    if gst is not None:
        tax_amounts["gst"] = gst
    if "tax" not in tax_amounts and len(tax_amounts) > 1:
        warnings.append("The named taxes may overlap without a separate total tax amount.")
    return _aggregate(tax_amounts, "tax", ("gst", "vat", "sales_tax"), warnings)


def verify_financial_consistency(ocr: OCRResult, receipt: ExtractedReceipt) -> FinancialVerification:
    """Compare the printed breakdown with the original OCR payable amount."""
    observed, terms, unscoped_terms, warnings = _extract_components(ocr, receipt.currency)
    amounts = {key: item.component.amount for key, item in observed.items()}
    payable = receipt.amount
    response = FinancialVerification(
        currency=receipt.currency, payable_amount=payable,
        components=[item.component for item in observed.values()], explanation="",
    )
    minor_units = CURRENCY_MINOR_UNITS.get(receipt.currency)
    if not receipt.currency or receipt.currency in AMBIGUOUS_CURRENCIES:
        warnings.append("The original payable currency is unresolved.")
    elif minor_units is None:
        warnings.append("The original currency's minor unit is unknown.")
    if payable is None:
        warnings.append("A reliable payable total is missing.")
    if "subtotal" not in amounts:
        warnings.append("A reliable subtotal is missing.")

    included_tax = "tax_included" in terms
    excluded_tax = "tax_excluded" in terms
    exempt = "tax_exempt" in terms
    all_terms = terms | unscoped_terms
    if {"tax_included", "tax_excluded"} <= all_terms:
        warnings.append("The receipt has conflicting tax inclusion indicators.")
    for key, label in (("discount", "discounts"), ("fee", "fees")):
        inclusion_terms = {f"{key}_included", f"{key}_excluded"}
        if inclusion_terms <= all_terms:
            warnings.append(f"The receipt has conflicting indicators for {label} included in the subtotal.")
        elif inclusion_terms & unscoped_terms and not inclusion_terms & terms:
            warnings.append(f"The receipt does not establish whether the subtotal includes {label}.")

    # Widen precision for the largest integer and smallest printed fraction before summation.
    values = list(amounts.values()) + ([payable] if payable is not None else [])
    with localcontext() as context:
        if values:
            context.prec = max(28, max(value.adjusted() for value in values)
                               - min(value.as_tuple().exponent for value in values) + len(str(len(values))) + 2)
        tax = _tax_total(amounts, warnings)
        discount = _aggregate(amounts, "discount", ("coupon", "member", "promo"), warnings)
        charge = _aggregate(amounts, "fees", ("service", "additional", "delivery", "convenience", "handling", "environmental"), warnings)
        if exempt and tax:
            warnings.append("The receipt indicates tax exemption and also prints a positive tax amount.")
        if "discount_excluded" in terms and discount is None:
            warnings.append("The subtotal excludes discounts, but no reliable discount amount was found.")
        if "fee_excluded" in terms and charge is None:
            warnings.append("The subtotal excludes fees, but no reliable fee amount was found.")
        if not (included_tax or excluded_tax or exempt or tax == 0):
            warnings.append("The receipt does not establish whether the subtotal includes tax.")
        elif excluded_tax and tax is None and not exempt:
            warnings.append("The tax-exclusive subtotal needs a printed tax amount or a tax exemption.")

        if warnings:
            response.explanation = "The receipt breakdown does not support a reliable comparison."
            response.warnings = warnings
            return response

        expected = amounts["subtotal"]
        if not included_tax and tax is not None:
            expected += tax
        if charge is not None and "fee_included" not in terms:
            expected += charge
        if discount is not None and "discount_included" not in terms:
            expected -= discount
        if "rounding" in amounts:
            expected += amounts["rounding"]
        if expected < 0:
            response.explanation = "The printed components produce a negative expected payable amount."
            return response
        printed_unit = Decimal(1).scaleb(min(0, payable.as_tuple().exponent))
        currency_unit = Decimal(1).scaleb(-minor_units)
        tolerance = min(printed_unit, currency_unit)
        difference = payable - expected
        consistent = difference.copy_abs() <= tolerance

    response.status = "consistent" if consistent else "mismatch"
    response.method = "tax_inclusive" if included_tax else "tax_exclusive" if excluded_tax else "no_tax"
    response.expected_amount = expected
    response.difference = difference
    response.tolerance = tolerance
    response.explanation = (
        "The printed breakdown matches the OCR payable amount within tolerance."
        if consistent else "The printed breakdown and OCR payable amount differ. Review the receipt before saving."
    )
    if discount is not None and "discount_included" in terms:
        response.explanation += " The subtotal already includes discounts."
    if charge is not None and "fee_included" in terms:
        response.explanation += " The subtotal already includes fees."
    return response
