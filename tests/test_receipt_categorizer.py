import pandas as pd
import pytest

from backend.analysis.processor import clean_category
from backend.receipts.categorizer import suggest_category


@pytest.mark.parametrize("merchant, expected", [
    ("Morning Star Café", "Food"), ("Northern PETROL PUMP", "Travel"), ("Forest Bookshop", "Shopping"),
    ("West Electricity Board", "Bills"), ("Cobalt Cinemas", "Entertainment"), ("Pinehurst Pharmacy", "Health"),
])
def test_unique_merchant_keywords_match_established_categories(merchant, expected):
    category = suggest_category(merchant, "")
    assert category == expected
    cleaned, warnings = clean_category(pd.DataFrame({"Category": [category.lower()]}))
    assert cleaned.loc[0, "Category"] == category
    assert warnings == []


@pytest.mark.parametrize("item, expected", [
    ("Brown RICE 130.50", "Food"), ("Bus-pass 25.00", "Travel"), ("Leather SHOES", "Shopping"),
    ("Mobile recharge 100", "Bills"), ("Cinema Tickets", "Entertainment"), ("blood test", "Health"),
])
def test_item_keywords_support_missing_merchants(item, expected):
    assert suggest_category(None, f"Receipt\n{item}\nTotal 200.00") == expected


def test_specific_merchant_wins_over_item_keywords_from_another_category():
    assert suggest_category("Airport Pharmacy", "Coffee\nConcert tickets\nMedicines") == "Health"


@pytest.mark.parametrize("merchant, items", [
    ("Hospital Cafe", "Sandwich"), (None, "Concert ticket\nPrescription medicine"),
    ("Unknown Merchant", "Tea\nPetrol\nTea"),
])
def test_conflicting_evidence_at_same_precedence_is_uncategorized(merchant, items):
    assert suggest_category(merchant, items) == "Uncategorized"


def test_multiple_keywords_at_same_precedence_can_support_one_category():
    assert suggest_category("Unknown Merchant", "Rice\nMilk\nBread") == "Food"


@pytest.mark.parametrize("merchant, items", [
    ("Generic Market", "TOTAL 100.00"), (None, ""), ("Parcel Services", ""),
    ("Supermarketplace", "sneakersmith caffeine shoeshine petrolatum"),
    ("Violet General", "Cash\nCard\nPayment: pharmacy card\nTotal: tea rewards\nThank you"),
])
def test_empty_generic_and_partial_word_evidence_uses_uncategorized(merchant, items):
    assert suggest_category(merchant, items) == "Uncategorized"


def test_generic_merchant_does_not_override_specific_items():
    assert suggest_category("Sunshine Market", "PARKING fee\nPayment: card") == "Travel"


@pytest.mark.parametrize(("merchant", "item", "expected"), [
    ("Unfamiliar merchant", "Croissant and yoghurt", "Food"),
    ("Unfamiliar merchant", "Airport shuttle", "Travel"),
    ("Unfamiliar merchant", "Ceramic dinner plates", "Shopping"),
    ("Unfamiliar merchant", "Phone case", "Shopping"),
    ("Unfamiliar merchant", "Household gas bill", "Bills"),
    ("Unfamiliar merchant", "Museum admission", "Entertainment"),
    ("Unfamiliar merchant", "Physiotherapy session", "Health"),
    ("Homewares boutique", "Coffee for staff", "Shopping"),
    ("Unfamiliar merchant", "Croissant\nFerry ticket", "Uncategorized"),
    ("Generic Shop", "Phone: 9876543210\nTotal 50.00", "Uncategorized"),
])
def test_general_category_vocabulary_and_phrase_boundaries(merchant, item, expected):
    assert suggest_category(merchant, item) == expected
