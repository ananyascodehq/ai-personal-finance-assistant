"""Extract reviewable fields from receipt OCR using deterministic rules."""

import re
from datetime import date
from decimal import Decimal

from .ocr_engine import OCRLine, OCRResult
from .schemas import ExtractedReceipt

_FLAGS = re.IGNORECASE
_MONTHS = "January February March April May June July August September October November December".split()
_MONTH_NUMBERS = {
    name.casefold(): index
    for index, month in enumerate(_MONTHS, 1)
    for name in (month, month[:3])
}
_MONTH_NUMBERS["sept"] = 9
_DATE = re.compile(
    r"(?<!\w)(?:[0-9]{4}(?P<year_sep>[-/])[0-9]{1,2}(?P=year_sep)[0-9]{1,2}|"
    r"[0-9]{1,2}(?P<sep>[/.-])[0-9]{1,2}(?P=sep)[0-9]{4}|"
    r"[0-9]{1,2}\s+[a-z]{3,9}\.?\s+[0-9]{4}|"
    r"[a-z]{3,9}\.?\s+[0-9]{1,2},?\s+[0-9]{4})(?=$|[^\w]|T[0-9])", _FLAGS,
)
_NON_TRANSACTION_DATE = re.compile(
    r"\b(?:exp(?:iry|iration)?|use by|best before|mfg|manufactur\w*|"
    r"print(?:ed|ing)?|due|delivery|order by|valid (?:from|until))\b", _FLAGS,
)
_TRANSACTION_DATE = re.compile(r"\b(?:transaction|purchase|sale|payment)\s+date\b", _FLAGS)
_DATE_LABEL = re.compile(r"\b(?:date|dated)\b", _FLAGS)
_LABEL_END = re.compile(r"(?:\bdate|\bdated|\bexp|\bmfg)(?:\s*[/&]\s*time)?\s*[:.#-]*$", _FLAGS)

_FINAL_AMOUNT = re.compile(
    r"^(?P<label>grand total|net total|bill total|invoice total|amount paid|amount payable|"
    r"total payable|total amount(?: paid| due| payable)?|total due|amount due|"
    r"net payable|balance payable|balance due|total paid|total)(?:\b|(?=[0-9]+[.,][0-9]))\s*[:=]?\s*(?P<value>.*)$", _FLAGS,
)
_OTHER_TOTAL = re.compile(
    r"^(?:tax(?:es)?|sales tax|[csi]?gst|vat|discounts?|fees?|charges?|(?:service|delivery) (?:charge|fee)|"
    r"rounding|round[ -]*off|sav(?:ed|ings?)|items?|qty|quantity|cash|change|"
    r"tendered|before|excluding|excl|points)\b", _FLAGS,
)
# ISO 4217 minor units for the codes recognized by receipt extraction.
CURRENCY_MINOR_UNITS = {
    **dict.fromkeys(("JPY", "KRW", "VND"), 0),
    **dict.fromkeys((
        "INR", "USD", "EUR", "GBP", "CAD", "AUD", "AED", "SGD", "NZD", "CHF", "CNY", "HKD",
        "ZAR", "BDT", "NPR", "PKR", "LKR", "BRL", "CZK", "DKK", "HUF", "IDR", "MXN", "MYR",
        "NOK", "PHP", "PLN", "QAR", "SAR", "SEK", "THB", "TRY", "TWD",
    ), 2),
    **dict.fromkeys(("BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"), 3),
}
_CURRENCY = rf"(?:{'|'.join(CURRENCY_MINOR_UNITS)}|Rs\.?|[₹$€£¥])"
_MONEY_CURRENCY = rf"(?:{_CURRENCY}|(?-i:[A-Z]{{3}}))"
_CURRENCY_TAG = re.compile(rf"\(({_MONEY_CURRENCY})\)", _FLAGS)
_CURRENCY_LABEL = re.compile(rf"^(?:transaction\s+)?currency\s*[:=]?\s*({_MONEY_CURRENCY})$", _FLAGS)
_CURRENCY_TOKEN = re.compile(rf"(?<![^\W\d_]){_CURRENCY}(?![^\W\d_])", _FLAGS)
_EQUIVALENT_LABEL = r"(?:approx(?:imately)?|equivalent(?:\s+amount)?|converted\s+(?:amount|total))\b"
_EQUIVALENT = re.compile(rf"^(?:total(?:\s*[:=]\s*|\s+))?{_EQUIVALENT_LABEL}", _FLAGS)
_INLINE_EQUIVALENT = re.compile(rf"(?:\s*[(/;]\s*|\s+){_EQUIVALENT_LABEL}", _FLAGS)
_MONEY = re.compile(
    rf"(?P<sign>[+\-−])?\s*(?P<prefix>{_MONEY_CURRENCY})?\s*(?P<symbol>Rs\.?|[₹$€£¥])?\s*"
    rf"(?P<inner_sign>[+\-−])?\s*(?P<number>[0-9]+(?:[., ][0-9]+)*|\.\d+|nan|inf(?:inity)?)"
    rf"\s*(?P<suffix>{_MONEY_CURRENCY})?", _FLAGS,
)
_CURRENCY_NAMES = {"₹": "INR", "€": "EUR", "£": "GBP"}
AMBIGUOUS_CURRENCIES = {
    "$": {"USD", "CAD", "AUD", "SGD", "NZD", "HKD"},
    "¥": {"CNY", "JPY"},
    "RS": {"INR", "NPR", "PKR", "LKR"},
}
_CURRENCY_GLYPHS = str.maketrans({"＄": "$", "￥": "¥", "￡": "£"})

_MERCHANT_LABEL = re.compile(r"^(?:merchant|store|seller|sold by)\s*:\s*(.*)$", _FLAGS)
TAX_DOCUMENT_HEADING = re.compile(
    r"tax[\s-]+(?:invoice|receipt|bill)"
    r"(?:\s+[0-9]+|\s*(?:[#:]|no\b\.?\s*[:#]?)\s*[a-z0-9/-]*[0-9][a-z0-9/-]*)?"
    r"(?:\s+(?:original|duplicate)(?:\s+copy)?)?\s*[:.]?", _FLAGS,
)
_HEADER_NOISE = re.compile(
    r"^(?:(?:receipt|invoice|bill)\b|sales receipt\b|cash memo\b|"
    r"(?:order|transaction|reference|ref|terminal|register|table|counter|tax id|gstin|gst|vat|tin|"
    r"phone|tel|telephone|mobile|fax|contact|e-?mail|website|address|"
    r"payment|cash|card|upi|paid|visa|mastercard|amex|"
    r"thanks|thank you|welcome|customer|item|description|qty|quantity|price|rate)\b|"
    r"(?:https?://|www\.|p\.\s*o\.\s*box\b|opp\.?\s|near\s))", _FLAGS,
)
_BRANCH_DETAIL = re.compile(r"^(?:branch|outlet|location)\s*(?:[:#-]|\d)", _FLAGS)
_ADDRESS = re.compile(
    r"\b(?:street|road|avenue|lane|boulevard|highway|rd|st|ave|floor)\.?$|"
    r"^\d+[A-Z]?\s+.+\b(?:street|road|avenue|lane|boulevard|highway|rd|st|ave)\b|"
    r"\b(?:zip|pin(?:code)?|postal code|suite|floor)\s*[:#]?\s*\d|\b\d{5,6}$", _FLAGS,
)
_LEGAL_SUFFIX = re.compile(
    r"(?:private\s+limited|(?:pvt\.?\s+)?ltd\.?|limited|inc\.?|llc|llp|gmbh|plc)", _FLAGS,
)
_NAME_CONTINUES = re.compile(r"(?:\s+and|&)\s*$", _FLAGS)
_INLINE_ITEM_PRICE = re.compile(r"\s\d[\d,.]*[.,]\d{2}(?:\s*[₹$€£¥])?$")
_REFUND = re.compile(
    r"^(?:(?:tax\s+)?(?:credit note|refund receipt|return receipt)\b|"
    r"(?:refund|return|reversal)\s*[:#]?\s*$|"
    r"(?:transaction|transaction type|type)\s*:\s*(?:refund|return|reversal)\b)", _FLAGS,
)


def receipt_lines(ocr: OCRResult) -> tuple[OCRLine, ...]:
    """Normalize OCR lines while retaining boxes that still describe one line."""
    lines = []
    for line in ocr.lines:
        parts = line.text.splitlines()
        box = line.box if len(parts) == 1 else None
        lines.extend(OCRLine(part.strip(), box, line.score) for part in parts if part.strip())
    return tuple(lines)


def extract_receipt(ocr: OCRResult, *, day_first: bool = True) -> ExtractedReceipt:
    """Extract partial fields. Day-first resolves dates with two valid orderings."""
    lines = receipt_lines(ocr)
    merchant, merchant_warning = _extract_merchant(lines)
    transaction_date, date_warning = _extract_date(lines, day_first)
    amount, currency, foreign_only, amount_warnings = _extract_amount(lines)
    return ExtractedReceipt(
        merchant=merchant,
        date=transaction_date,
        amount=amount,
        currency=currency,
        foreign_only=foreign_only,
        warnings=[warning for warning in (merchant_warning, date_warning) if warning] + amount_warnings,
        raw_text=ocr.raw_text,
    )


def _extract_merchant(lines: tuple[OCRLine, ...]) -> tuple[str | None, str | None]:
    candidates = []
    labelled = []
    consumed = -1
    for index, line in enumerate(lines[:10]):
        if index == consumed:
            continue
        text = line.text
        if _DATE.search(text) or _date_label_only(text) or _FINAL_AMOUNT.match(text):
            break
        label = _MERCHANT_LABEL.match(text)
        name_index = index
        if label:
            text = label[1].strip()
            if not text and index + 1 < len(lines):
                following = lines[index + 1].text
                if _MERCHANT_LABEL.match(following):
                    continue
                text = following
                name_index = index + 1
            if _DATE.search(text) or _DATE_LABEL.match(text) or _FINAL_AMOUNT.match(text):
                continue
        if (
            TAX_DOCUMENT_HEADING.fullmatch(text) or _REFUND.match(text) or _HEADER_NOISE.match(text) or _BRANCH_DETAIL.match(text)
            or _ADDRESS.search(text) or "@" in text
        ):
            continue
        if _INLINE_ITEM_PRICE.search(text) or _MONEY.fullmatch(text):
            break
        if not text or not text[0].isalpha() or sum(char.isalpha() for char in text) < 2:
            continue
        if not label and _amounts_below_or_to_right(lines, index):
            break
        previous = labelled if labelled and labelled[-1][0] == index - 1 else candidates
        if not label and previous and previous[-1][0] == index - 1:
            _, name = previous[-1]
            if _LEGAL_SUFFIX.fullmatch(text) or _NAME_CONTINUES.search(name):
                previous[-1] = (index, f"{name} {text}")
                continue
        if not _LEGAL_SUFFIX.fullmatch(text):
            (labelled if label else candidates).append((name_index, text))
            if name_index != index:
                consumed = name_index

    choices = {}
    for _, text in labelled or candidates:
        choices.setdefault(" ".join(text.casefold().split()), text)
    if not choices:
        return None, "Merchant name is missing or could not be identified in the receipt header."
    if len(choices) > 1:
        return None, "Merchant name is ambiguous because the receipt header has multiple plausible names."
    return next(iter(choices.values())), None


def _date_label_only(text: str) -> bool:
    stripped = text.strip(" :#.-")
    return bool(_LABEL_END.search(text) or _NON_TRANSACTION_DATE.fullmatch(stripped))


def _parse_date(text: str, day_first: bool) -> tuple[date | None, bool]:
    ambiguous = False
    if text[:4].isdigit():
        year, month, day = map(int, re.split(r"[-/]", text))
    elif len(text.split()) == 3:
        first_text, second_text, year_text = text.replace(",", "").split()
        day_text, month_text = (first_text, second_text) if first_text.isdigit() else (second_text, first_text)
        day, year = int(day_text), int(year_text)
        month = _MONTH_NUMBERS.get(month_text.rstrip(".").casefold(), 0)
    else:
        first, second, year = map(int, re.split(r"[/.-]", text))
        ambiguous = 1 <= first <= 12 and 1 <= second <= 12 and first != second
        if second > 12 or (first <= 12 and not day_first):
            month, day = first, second
        else:
            day, month = first, second
    try:
        return date(year, month, day), ambiguous
    except ValueError:
        return None, False


def _extract_date(lines: tuple[OCRLine, ...], day_first: bool) -> tuple[date | None, str | None]:
    candidates = []
    previous_label = ""
    for line in lines:
        matches = list(_DATE.finditer(line.text))
        start = 0
        for match in matches:
            context = line.text[start:match.start()].strip(" :#-–")
            if not context and start == 0:
                context = previous_label
            start = match.end()
            if _NON_TRANSACTION_DATE.search(context):
                continue
            rank = _date_rank(context)
            value, ambiguous = _parse_date(match[0], day_first)
            candidates.append((rank, value, ambiguous))
        previous_label = line.text if not matches and _date_label_only(line.text) else ""
        if not matches and _DATE_LABEL.search(line.text) and not _NON_TRANSACTION_DATE.search(line.text):
            if not previous_label:
                candidates.append((_date_rank(line.text), None, False))

    if not candidates:
        return None, "Transaction date is missing."
    highest = max(rank for rank, _, _ in candidates)
    preferred = [(value, ambiguous) for rank, value, ambiguous in candidates if rank == highest]
    values = {value for value, _ in preferred}
    if len(values) > 1:
        return None, "Transaction date is ambiguous because equally relevant date candidates conflict."
    selected = next(iter(values))
    if selected is None:
        return None, "Transaction date is invalid or uses an unsupported format."
    if all(ambiguous for _, ambiguous in preferred):
        convention = "day-first" if day_first else "month-first"
        return selected, f"Ambiguous numeric transaction date interpreted using the {convention} convention."
    return selected, None


def _date_rank(context: str) -> int:
    if _TRANSACTION_DATE.search(context):
        return 3
    return 2 if _DATE_LABEL.search(context) else 1


def _grouped_integer(text: str, separator: str) -> bool:
    sep = re.escape(separator)
    return bool(
        re.fullmatch(rf"\d{{1,3}}(?:{sep}\d{{3}})+", text)
        or (separator == "," and re.fullmatch(r"\d{1,2}(?:,\d{2})+,\d{3}", text))
    )


def _decimal_value(number: str, has_currency: bool, minor_units: int | None = None) -> Decimal:
    if " " in number:
        grouped = re.fullmatch(r"(\d{1,3}(?: \d{3})+)([.,]\d+)?", number)
        if not grouped:
            raise ValueError("invalid")
        if not grouped[2] and not has_currency:
            raise ValueError("ambiguous")
        number = grouped[1].replace(" ", "") + (grouped[2] or "")
    if not any(separator in number for separator in ".,"):
        return Decimal(number)
    if "." in number and "," in number:
        decimal_sep = "." if number.rindex(".") > number.rindex(",") else ","
        group_sep = "," if decimal_sep == "." else "."
        whole, fraction = number.rsplit(decimal_sep, 1)
        if not _grouped_integer(whole, group_sep) or not fraction.isdigit():
            raise ValueError("invalid")
        return Decimal(f"{whole.replace(group_sep, '')}.{fraction}")

    separator = "." if "." in number else ","
    if number.count(separator) > 1:
        if not _grouped_integer(number, separator):
            raise ValueError("invalid")
        return Decimal(number.replace(separator, ""))
    whole, _, fraction = number.partition(separator)
    if not fraction.isdigit() or (not whole and separator == ","):
        raise ValueError("invalid")
    if _grouped_integer(number, separator) and not (minor_units == 3 and separator == "." and len(fraction) == 3):
        raise ValueError("ambiguous")
    return Decimal(f"{whole}.{fraction}")


def _normalized_currency(token: str) -> str:
    token = token.upper().rstrip(".")
    return _CURRENCY_NAMES.get(token, token)


def _resolve_currency_symbols(currencies: set[str]) -> set[str]:
    return {
        currency for currency in currencies
        if not (currencies & AMBIGUOUS_CURRENCIES.get(currency, set()))
    }


def is_foreign_currency(currency: str | None) -> bool:
    return (
        currency is not None and currency != "INR"
        and bool(re.fullmatch(_CURRENCY, currency, _FLAGS))
        and "INR" not in AMBIGUOUS_CURRENCIES.get(currency, ())
    )


def parse_money(
    text: str, *, allow_nonpositive: bool = False, require_sign: bool = False, currency_hint: str | None = None,
) -> tuple[Decimal | None, set[str], str | None]:
    text = _CURRENCY_TAG.sub(r"\1", " ".join(text.translate(_CURRENCY_GLYPHS).split()))
    parenthesized = text.startswith("(") and text.endswith(")")
    if parenthesized:
        text = text[1:-1].strip()
    if text.endswith(("-", "−")):
        parenthesized = True
        text = text[:-1].rstrip()
    match = _MONEY.fullmatch(text)
    if not match or (match["sign"] and match["inner_sign"]):
        return None, set(), "invalid"
    currencies = {
        _normalized_currency(token)
        for token in (match["prefix"], match["symbol"], match["suffix"])
        if token
    }
    if any(_OTHER_TOTAL.fullmatch(token) for token in currencies):
        return None, set(), "invalid"
    resolved = _resolve_currency_symbols(currencies)
    context_currency = next(iter(resolved)) if len(resolved) == 1 else currency_hint if not resolved else None
    if currency_hint and resolved and context_currency != currency_hint:
        context_currency = None
    try:
        amount = _decimal_value(match["number"], bool(currencies), CURRENCY_MINOR_UNITS.get(context_currency))
    except ValueError as error:
        return None, currencies, str(error)
    if not amount.is_finite():
        return None, currencies, "invalid"
    sign = match["sign"] or match["inner_sign"]
    if require_sign and (not (parenthesized or sign) or (parenthesized and sign == "+")):
        return None, currencies, "missing-sign"
    if parenthesized or sign in {"-", "−"}:
        amount = amount.copy_negate()
    if amount <= 0 and not allow_nonpositive:
        return None, currencies, "non-positive"
    return amount, currencies, None


def _box_geometry(line: OCRLine) -> tuple[float, float, float, float, float] | None:
    if not line.box or len(line.box) != 4:
        return None
    (left_x, left_y), (right_x, right_y), _, (_, bottom_y) = line.box
    width = right_x - left_x
    height = bottom_y - left_y
    if width <= 0 or height <= 0:
        return None
    center_x = sum(x for x, _ in line.box) / 4
    center_y = sum(y for _, y in line.box) / 4
    return width, height, center_x, center_y, (right_y - left_y) / width


def amount_line_indices(lines: tuple[OCRLine, ...], index: int, *, same_row_only: bool = False) -> list[int]:
    """Prefer a numeric box on the same (possibly sloped) printed row."""
    geometry = _box_geometry(lines[index])
    on_row = []
    near_row = []
    if geometry:
        width, height, x, y, slope = geometry
        for other_index, other in enumerate(lines):
            other_box = _box_geometry(other)
            if not other_box or not _looks_like_amount(other.text):
                continue
            other_width, other_height, other_x, other_y, other_slope = other_box
            dx = other_x - x
            if dx < (width + other_width) / 2:
                continue
            tolerance = max(height, other_height) * 0.6
            dy = other_y - y
            if abs(dy - slope * dx) <= tolerance:
                on_row.append(other_index)
            # A few pixels of OCR box tilt can be amplified over a wide receipt.
            elif (abs(dy) <= tolerance
                  and abs(slope - other_slope) <= 0.05
                  and abs(dy - (slope * width + other_slope * other_width) / (width + other_width) * dx) <= tolerance):
                near_row.append(other_index)
    if on_row:
        return on_row
    if any(abs(other_index - index) == 1 for other_index in near_row):
        return near_row
    if same_row_only:
        return []
    if index + 1 < len(lines) and _looks_like_amount(lines[index + 1].text):
        next_line = lines[index + 1]
        other_box = _box_geometry(next_line)
        if geometry and other_box:
            width, height, x, y, slope = geometry
            other_width, other_height, other_x, other_y, _ = other_box
            dy = other_y - y - slope * (other_x - x)
            horizontal_gap = abs(other_x - x) - (width + other_width) / 2
            if horizontal_gap > max(height, other_height) or not 0 < dy <= 2 * max(height, other_height):
                return []
        return [index + 1]
    return []


def _amounts_below_or_to_right(lines: tuple[OCRLine, ...], index: int) -> list[str]:
    return [lines[value_index].text for value_index in amount_line_indices(lines, index)]


def _looks_like_amount(text: str) -> bool:
    # Long standalone digit sequences can be receipt or phone numbers.
    cleaned = " ".join(text.translate(_CURRENCY_GLYPHS).strip("()-− ").split())
    return bool(_MONEY.fullmatch(cleaned) and not (
        _OTHER_TOTAL.match(cleaned) or _DATE.fullmatch(cleaned) or re.fullmatch(r"[0-9]{9,}", cleaned)
    ))


def _extract_amount(lines: tuple[OCRLine, ...]) -> tuple[Decimal | None, str | None, bool, list[str]]:
    if any(_REFUND.match(line.text) for line in lines[:10]):
        return None, None, False, ["Refund or credit receipts require review and cannot be treated as positive expenses."]
    candidates = []
    equivalents = False
    declared = {_normalized_currency(label[1]) for line in lines
                if (label := _CURRENCY_LABEL.match(line.text.translate(_CURRENCY_GLYPHS)))}
    currency_hint = next(iter(declared)) if len(declared) == 1 else None
    for index, line in enumerate(lines):
        if _EQUIVALENT.match(line.text):
            equivalents = True
            continue
        match = _FINAL_AMOUNT.match(line.text)
        if not match or _OTHER_TOTAL.match(match["value"]):
            continue
        rank = 1 if match["label"].casefold() == "total" else 2
        value = re.sub(r"^in\s+", "", match["value"].translate(_CURRENCY_GLYPHS), flags=_FLAGS)
        if inline_equivalent := _INLINE_EQUIVALENT.search(value):
            value = value[:inline_equivalent.start()].rstrip()
            equivalents = True
        currency_tag = _CURRENCY_TAG.fullmatch(value)
        currency_label = currency_tag[1] if currency_tag else value
        currency_label = currency_label if re.fullmatch(_CURRENCY, currency_label, _FLAGS) else None
        if not value or currency_label:
            values = _amounts_below_or_to_right(lines, index)
            if not value and not values and index + 1 < len(lines):
                next_text = lines[index + 1].text.translate(_CURRENCY_GLYPHS)
                if re.fullmatch(_CURRENCY, next_text, _FLAGS):
                    currency_label = next_text
                    values = _amounts_below_or_to_right(lines, index + 1)
            if currency_label:
                values = [f"{currency_label} {number}" for number in values]
        else:
            values = [value]
        candidates.extend((rank, *parse_money(value, currency_hint=currency_hint)) for value in values)

    if not candidates:
        return None, None, False, ["Final payable amount is missing."]
    highest = max(rank for rank, _, _, _ in candidates)
    preferred = [(value, currency, issue) for rank, value, currency, issue in candidates if rank == highest]
    amounts = {amount for amount, _, _ in preferred if amount is not None}
    currencies = {currency for _, tags, _ in preferred for currency in tags}
    currencies.update(declared)
    currencies = _resolve_currency_symbols(currencies)
    # Other currency cues can inform review without invalidating a reliable payable number.
    currency_evidence = {
        _normalized_currency(token[0])
        for line in lines
        if any(char.isdigit() for char in line.text) or re.fullmatch(_CURRENCY, line.text.translate(_CURRENCY_GLYPHS), _FLAGS)
        for token in _CURRENCY_TOKEN.finditer(line.text.translate(_CURRENCY_GLYPHS))
    }
    currency_evidence = _resolve_currency_symbols(currency_evidence | currencies)
    currency = next(iter(currencies), None) if len(currencies) == 1 else None
    if currency and not re.fullmatch(_CURRENCY, currency, _FLAGS):
        currency = None
    issues = {issue for _, _, issue in preferred if issue}
    if (
        len(amounts) > 1 or "ambiguous" in issues
        or (amounts and issues) or ("invalid" in issues and len(currency_evidence) > 1)
    ):
        if not (
            len(amounts) > 1 and not issues and currency in CURRENCY_MINOR_UNITS
            and all(_resolve_currency_symbols(tags) == {currency} for _, tags, _ in preferred)
        ):
            currency = None
        return None, currency, is_foreign_currency(currency), [
            "Final payable amount is ambiguous. Review competing values, separators, or currencies.",
        ]
    if not amounts:
        if "non-positive" in issues:
            return None, currency, False, ["Final payable amount is zero or negative. Review the transaction type."]
        return None, currency, False, ["Final payable amount is invalid or uses an unsupported numeric format."]

    amount = next(iter(amounts))
    warnings = []
    if currency is None and (currency_evidence or equivalents):
        warnings.append("Final payable currency is ambiguous or unrecognized. Select the original currency after checking the receipt.")
    elif currency in AMBIGUOUS_CURRENCIES:
        warnings.append(f"The currency notation {currency} is ambiguous. Verify the original currency.")
    elif currency and currency != "INR":
        warnings.append(f"Currency {currency} needs review. The original amount cannot be saved directly as INR.")
    if equivalents or currency_evidence - currencies:
        warnings.append("The receipt shows another currency or equivalent. Verify the final payable amount.")
    if any(
        rank < highest and value is not None
        and (value != amount or (other_currencies and _resolve_currency_symbols(other_currencies) != currencies))
        for rank, value, other_currencies, _ in candidates
    ):
        warnings.append("A less specific total differs from the final-payment label. Review the amount and currency.")
    foreign_only = bool(currencies) and all(is_foreign_currency(token) for token in currencies)
    return amount, currency, foreign_only, warnings
