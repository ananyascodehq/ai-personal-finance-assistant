from dataclasses import dataclass


@dataclass(frozen=True)
class ReceiptCase:
    id: str
    scenario: str
    merchant: str | None
    date: str | None
    amount: str | None
    currency: str | None
    category: str
    financial: str
    body: tuple[str, ...]
    layout: str = "till"
    treatment: str = "plain"
    unavailable: tuple[tuple[str, str], ...] = ()


CASES = (
    ReceiptCase("R01", "Grocery, explicit GST components", "ALDER WREN GROCERY",
                "2025-01-16", "354.00", "INR", "Food", "consistent", (
                    "Date: 2025-01-16", "Rice and milk 300.00", "Subtotal before tax 300.00",
                    "CGST 27.00", "SGST 27.00", "Total INR 354.00",
                )),
    ReceiptCase("R02", "Restaurant, tax and discount", "BRINDLE SPOON BISTRO",
                "2025-02-17", "411.00", "INR", "Food", "consistent", (
                    "Date: 2025-02-17", "Pasta and soup 420.00", "Subtotal before tax 420.00",
                    "GST 21.00", "Discount 30.00", "Amount due INR 411.00",
                ), "invoice"),
    ReceiptCase("R03", "Fuel, inclusive subtotal and tender", "CEDAR KESTREL FUEL",
                "2025-03-18", "1200.00", "INR", "Travel", "consistent", (
                    "Date: 2025-03-18", "Diesel 20 L", "Subtotal incl. tax 1200.00",
                    "Total INR 1200.00", "Cash 1500.00", "Change 300.00",
                ), "wide"),
    ReceiptCase("R04", "Shopping, tax-inclusive EUR with comma decimals", "DUSK LOOM APPAREL",
                "2025-04-19", "79.90", "EUR", "Shopping", "consistent", (
                    "Date: 19 Apr 2025", "Shirt 79,90", "Subtotal incl. VAT 79,90",
                    "VAT 12,76", "Total EUR 79,90",
                ), "invoice"),
    ReceiptCase("R05", "Health, CHF and EUR equivalent", "EMBER FINCH PHARMACY",
                "2025-05-20", "54.50", "CHF", "Health", "consistent", (
                    "Date: 2025-05-20", "Prescription 50.00", "Subtotal before tax CHF 50.00",
                    "VAT CHF 4.50", "Amount due CHF 54.50", "Equivalent EUR 56.31",
                )),
    ReceiptCase("R06", "Broadband, additional fee and positive rounding", "FABLE BROADBAND",
                "2025-06-21", "615.01", "INR", "Bills", "consistent", (
                    "Date: 2025-06-21", "Broadband plan 500.00", "Subtotal before tax 500.00",
                    "GST 90.00", "Additional fee 25.00", "Rounding adjustment +0.01", "Total INR 615.01",
                ), "wide"),
    ReceiptCase("R07", "US restaurant, service charge and sales tax", "GULL QUILL RESTAURANT",
                "2025-07-22", "58.50", "USD", "Food", "consistent", (
                    "Date: 2025-07-22", "Dinner 50.00", "Subtotal before tax 50.00",
                    "Sales tax 3.50", "Service charge 5.00", "Total USD 58.50",
                ), "invoice"),
    ReceiptCase("R08", "UK shopping, delivery fee and coupon", "HEATHER ORBIT BOOKSHOP",
                "2025-08-23", "42.49", "GBP", "Shopping", "consistent", (
                    "Date: 2025-08-23", "Paperbacks 39.99", "Subtotal incl. VAT 39.99",
                    "Delivery fee 4.50", "Coupon discount 2.00", "Total GBP 42.49",
                )),
    ReceiptCase("R09", "Matching aggregate and GST details", "INDIGO MARSH SUPERMARKET",
                "2025-09-24", "236.00", "INR", "Food", "consistent", (
                    "Date: 2025-09-24", "Vegetables 200.00", "Subtotal before tax 200.00",
                    "GST total 36.00", "CGST 18.00", "SGST 18.00", "Amount due INR 236.00",
                ), "wide"),
    ReceiptCase("R10", "Conflicting aggregate and GST details", "JUNIPER DUNE GROCERY",
                "2025-10-25", "236.00", "INR", "Food", "inconclusive", (
                    "Date: 2025-10-25", "Rice 200.00", "Subtotal before tax 200.00",
                    "GST total 36.00", "CGST 17.00", "SGST 17.00", "Total INR 236.00",
                ), "invoice"),
    ReceiptCase("R11", "Printed payable conflicts with arithmetic", "KITE HARBOUR CLINIC",
                "2025-11-26", "238.50", "INR", "Health", "mismatch", (
                    "Date: 2025-11-26", "Clinic visit 220.00", "Subtotal before tax 220.00",
                    "GST 22.00", "Total INR 238.50",
                )),
    ReceiptCase("R12", "Percentage-only discount", "LARK VIOLET BAKERY",
                "2025-12-27", "93.00", "INR", "Food", "inconclusive", (
                    "Date: 2025-12-27", "Bread 100.00", "Subtotal before tax 100.00",
                    "GST 3.00", "Discount 10%", "Total INR 93.00",
                ), "wide"),
    ReceiptCase("R13", "Multiple discounts and negative rounding", "MICA BRANCH FOOTWEAR",
                "2025-01-28", "849.95", "INR", "Shopping", "consistent", (
                    "Date: 2025-01-28", "Sneakers 900.00", "Subtotal incl. GST 900.00",
                    "Member discount 30.00", "Coupon discount 20.00", "Round off -0.05",
                    "Total INR 849.95",
                )),
    ReceiptCase("R14", "Unspecified tax treatment", "NIMBUS WATER UTILITY",
                "2025-02-13", "85.60", "GBP", "Bills", "inconclusive", (
                    "Date: 2025-02-13", "Water bill 80.00", "Subtotal 80.00",
                    "VAT 5.60", "Amount due GBP 85.60",
                ), "invoice"),
    ReceiptCase("R15", "Missing subtotal; several printed amounts", "OPAL WHEEL FUEL",
                "2025-03-14", "962.40", "INR", "Travel", "inconclusive", (
                    "Date: 2025-03-14", "Petrol 12 L", "Price per litre 80.20",
                    "Total INR 962.40", "Cash 1000.00", "Change 37.60",
                ), "till", "rotate"),
    ReceiptCase("R16", "Mixed breakdown currencies", "PARCH SUNSET CAFE",
                "2025-04-15", "26.50", "CHF", "Food", "inconclusive", (
                    "Date: 2025-04-15", "Coffee 25.00", "Subtotal before tax CHF 25.00",
                    "VAT EUR 1.50", "Total CHF 26.50",
                ), "wide"),
    ReceiptCase("R17", "Low-contrast US receipt", "QUARTZ RIVER PHARMACY",
                "2025-05-16", "19.25", "USD", "Health", "consistent", (
                    "Date: 2025-05-16", "Medicines 19.25", "Tax exempt",
                    "Subtotal 19.25", "Total USD 19.25",
                ), "invoice", "low-contrast"),
    ReceiptCase("R18", "JPEG recompression and separate amount column", "REED SKY ELECTRONICS STORE",
                "2025-06-17", "77.50", "EUR", "Shopping", "consistent", (
                    "Date: 2025-06-17", "Headphones\t77.50", "Subtotal incl. VAT\t77.50",
                    "VAT\t12.92", "Amount due\tEUR 77.50",
                ), "wide", "jpeg"),
    ReceiptCase("R19", "Moderate blur and a separate amount column", "SABLE WING CANTEEN",
                "2025-07-18", "180.00", "INR", "Food", "consistent", (
                    "Date: 2025-07-18", "Lunch\t160.00", "Subtotal before tax\t160.00",
                    "GST\t8.00", "Service charge\t12.00", "Amount due\tINR 180.00",
                ), "wide", "blur"),
    ReceiptCase("R20", "Sideways image without EXIF orientation", "THISTLE RIDGE FUEL",
                "2025-08-19", "109.20", "USD", "Travel", "inconclusive", (
                    "Date: 2025-08-19", "Diesel 36 L", "Total USD 109.20", "Receipt no. 004876",
                ), "till", "sideways"),
    ReceiptCase("R21", "Missing merchant, category from line item", None,
                "2025-09-20", "75.00", "INR", "Food", "inconclusive", (
                    "Date: 2025-09-20", "Bread 75.00", "Total INR 75.00",
                ), unavailable=(("merchant", "missing"),)),
    ReceiptCase("R22", "Missing transaction date", "UMBER HAZEL DENTAL", None,
                "200.00", "INR", "Health", "consistent", (
                    "Receipt no. 7241", "Subtotal incl. tax 200.00", "Total INR 200.00",
                ), "invoice", unavailable=(("date", "missing"),)),
    ReceiptCase("R23", "Ambiguous day/month order", "VELLUM IVY CAFE", None,
                "27.00", "GBP", "Food", "inconclusive", (
                    "Date: 04/05/2025", "Tea and snacks 27.00", "Total GBP 27.00",
                ), unavailable=(("date", "locale ambiguous"),)),
    ReceiptCase("R24", "Contradictory transaction dates", "WILLOW LANTERN TELECOM", None,
                "430.00", "INR", "Bills", "inconclusive", (
                    "Date: 2025-10-15", "Date: 2025-10-16", "Mobile plan 430.00", "Total INR 430.00",
                ), "wide", unavailable=(("date", "conflicting"),)),
    ReceiptCase("R25", "Missing payable label", "YARROW PILOT GROCERY",
                "2025-10-21", None, None, "Food", "inconclusive", (
                    "Date: 2025-10-21", "Bread 75.00", "Subtotal 75.00", "GST 3.75",
                ), "invoice", unavailable=(("amount", "missing"), ("currency", "missing"))),
    ReceiptCase("R26", "Competing payable amounts in one currency", "ZEPHYR COBALT APPAREL",
                "2025-11-22", None, "INR", "Shopping", "inconclusive", (
                    "Date: 2025-11-22", "Shirt 490.00", "Amount due INR 490.00", "Amount due INR 590.00",
                ), unavailable=(("amount", "conflicting"),)),
    ReceiptCase("R27", "Unqualified dollar sign", "ACORN COMET RESTAURANT",
                "2025-12-23", "27.50", None, "Food", "inconclusive", (
                    "Date: 2025-12-23", "Dinner 27.50", "Subtotal incl. tax 27.50", "Total $27.50",
                ), "wide", unavailable=(("currency", "ambiguous symbol"),)),
    ReceiptCase("R28", "CHF payable and inline INR equivalent", "BRASS WATTLE PHARMACY",
                "2025-01-24", "54.50", "CHF", "Health", "consistent", (
                    "Date: 2025-01-24", "Subtotal before tax 50.00", "VAT 4.50",
                    "Amount due CHF 54.50 (equivalent INR 5100.00)",
                ), "wide"),
    ReceiptCase("R29", "Earlier generic total and later final payment", "CLOUD OCHRE SUPERMARKET",
                "2025-02-25", "117.80", "INR", "Food", "consistent", (
                    "Date: 2025-02-25", "Milk 120.00", "Subtotal incl. tax 120.00",
                    "Total INR 120.00", "Discount 2.20", "Amount paid INR 117.80",
                ), "invoice"),
    ReceiptCase("R30", "Detached currency and total on narrow paper", "DELTA CLOVER POWER UTILITY",
                "2025-03-26", "865.20", "INR", "Bills", "consistent", (
                    "Date: 2025-03-26", "Electricity 865.20", "Tax exempt", "Subtotal 865.20",
                    "Amount due", "INR", "865.20",
                ), "narrow"),
)
