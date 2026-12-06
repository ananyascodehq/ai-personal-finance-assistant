"""Suggest existing expense categories from merchant and item keywords."""

import re
from unicodedata import combining, normalize


def _keywords(pattern: str) -> re.Pattern[str]:
    return re.compile(rf"\b(?:{pattern})\b")


# Each category has separate merchant and line-item vocabulary. Shared terms
# such as "market", "store", and "payment" provide no category evidence.
_RULES = {
    "Food": (
        _keywords(r"grocer(?:y|s|ies)?|supermarket|restaurant|cafe|coffee shop|deli|bakery|pizzeria|bistro|canteen"),
        _keywords(r"groceries|rice|vegetables?|milk|bread|muffins?|sandwich(?:es)?|salad|soup|lemonade|"
                  r"coffee|tea|pizza|pasta|dinner|lunch|snacks?"),
    ),
    "Travel": (
        _keywords(r"fuel|petrol pump|gas station|taxi|railways?|airline|car rental|parking|toll plaza"),
        _keywords(r"petrol|diesel|fuel|taxi|cab fare|bus (?:fare|pass|ticket)|metro (?:fare|pass|ticket)|"
                  r"(?:train|flight) ticket|parking fee|toll"),
    ),
    "Shopping": (
        _keywords(r"clothing|footwear|bookshop|department store|fashion|apparel|electronics store"),
        _keywords(r"clothes|shoes|sneakers|shirts?|trousers|headphones|laptop bag|phone case|handbag"),
    ),
    "Bills": (
        _keywords(r"electricity board|power utility|water utility|broadband|telecom"),
        _keywords(r"electricity|water bill|internet (?:bill|plan)|broadband|mobile (?:recharge|plan)|utility bill"),
    ),
    "Entertainment": (
        _keywords(r"cinemas?|movie theater|movie theatre|amusement park|arcade"),
        _keywords(r"movie tickets?|cinema tickets?|concert(?: tickets?)?|game tokens?|gaming|streaming subscription"),
    ),
    "Health": (
        _keywords(r"pharmacy|chemist|clinic|hospital|diagnostics|dental"),
        _keywords(r"(?:doctor|clinic) visit|medical consultation|blood test|prescription|medicines?|dental cleaning"),
    ),
}
_METADATA = re.compile(
    r"^(?:date|transaction|tax (?:invoice|id)|invoice|receipt|phone|tel|address|gstin|vat|www|"
    r"merchant|sold by|thank you|cash|change|credit card|debit card|card|payment|paid|upi|"
    r"gst|tax|total|subtotal|sub total|grand total|net total|amount|discount)\b"
)


def _normalized(text: str) -> str:
    folded = "".join(char for char in normalize("NFKD", text.casefold()) if not combining(char))
    return re.sub(r"[\W_]+", " ", folded).strip()


def suggest_category(merchant: str | None, raw_text: str) -> str:
    """Prefer a unique merchant match, then a unique line-item category.

    Conflicting evidence within the strongest available source and absent
    evidence both return the project's Uncategorized fallback.
    """
    merchant_text = _normalized(merchant or "")
    merchant_matches = {name for name, (pattern, _) in _RULES.items() if pattern.search(merchant_text)}
    if merchant_matches:
        return next(iter(merchant_matches)) if len(merchant_matches) == 1 else "Uncategorized"

    items = [line for part in raw_text.splitlines()
             if (line := _normalized(part)) and line != merchant_text and not _METADATA.match(line)]
    item_matches = {
        name for name, (_, pattern) in _RULES.items() if any(pattern.search(item) for item in items)
    }
    return next(iter(item_matches)) if len(item_matches) == 1 else "Uncategorized"
