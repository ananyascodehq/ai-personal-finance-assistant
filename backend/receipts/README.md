# Receipt processing

The receipt module uses RapidOCR and verifies the models in the installed package before running local OCR. It extracts a merchant, a transaction date and a payable amount, then suggests a category from the receipt text. The React review form lets users correct every field before FastAPI writes a confirmed INR expense to the shared CSV.

## Run locally

Use the existing Python 3.12 virtual environment and the project's Node.js and npm setup. From the repository root, run the following in PowerShell. The generated path keeps review data isolated from existing files.

```powershell
$env:EXPENSE_CSV_PATH = Join-Path '.pytest_cache' ('receipt-manual-' + [guid]::NewGuid().ToString('N') + '.csv')
Write-Output $env:EXPENSE_CSV_PATH
.\venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

From the repository root in another PowerShell terminal, start the frontend. Run `npm.cmd ci` first if dependencies have yet to be installed.

```powershell
Set-Location frontend
npm.cmd run dev -- --port 5173 --strictPort
```

Open `http://127.0.0.1:5173`. Vite proxies requests to port 8000. Set `RECEIPT_API_TARGET` before starting Vite to use another backend. The reusable `ReceiptWorkflow` component defaults to same-origin requests and accepts an `apiBaseUrl` prop.

## Review and confirm

Upload a JPEG or PNG up to 10 MiB and within the 20-megapixel image limit. Preview it, choose **Process Receipt**, and verify the merchant, date, amount and category. Fill any missing fields. The INR checkbox starts unchecked and resets whenever you edit a reviewed field. Processing, replacing and clearing images leave the expense file untouched.

- Explicit INR receipts use their original extracted amount. The review also lets you correct the original currency when needed.
- For foreign receipts, review the original currency, amount and transaction date. The app requests a reference rate automatically when the original fields are ready and live rates are enabled. A missing or ambiguous date requires manual entry or acceptance of the suggested date before lookup. The review shows the rate, its source and its effective date. Review the date when the source used an earlier published rate.
- A reliable payable number fills **Original receipt amount** even when the currency is unclear or conversion is unavailable. Standalone `$`, `¥` and `Rs` need a currency selection. Select INR only after verifying that the original payable amount was in INR. Competing totals and unreadable amounts leave the original amount blank.
- If reference rates are disabled or unavailable, enter a verified INR amount or supply a manual exchange rate. The backend uses the manual rate to calculate an INR amount locally. Changes to the original amount, currency or date discard the previous conversion. Editing the final INR amount uses the manual confirmation path.

## Financial consistency verification

Financial consistency compares the OCR payable amount with the receipt's printed breakdown in its original currency. It reuses the receipt OCR output and runs before any INR conversion. The review displays an advisory result and keeps the extracted payable amount available for correction and confirmation.

- The check reads labeled subtotals and net amounts before tax, aggregate and itemized taxes, monetary discounts, charges, and signed rounding adjustments. It uses amounts on the label's line or with a clear OCR layout association. Percentages, quantities, tendered cash, change, and currency equivalents stay outside the calculation.
- A tax-exclusive subtotal adds printed taxes and charges, subtracts discounts, and applies signed rounding. A tax-inclusive subtotal already covers tax. Inclusion qualifiers need to appear on the subtotal label or explicitly refer to the subtotal. General pricing statements alone leave the scope uncertain. An explicit tax exemption can establish that no tax was charged. Aggregate values take precedence when their printed breakdown agrees.
- **Consistent** means the OCR payable amount and calculated amount agree within tolerance. **Mismatch** means the breakdown supports a calculation and the difference exceeds tolerance. **Inconclusive** covers missing amounts, unclear tax treatment, overlapping or conflicting components, and unresolved or mixed currencies. A tax-exclusive subtotal needs a printed tax amount or an explicit exemption.
- The calculation uses Decimal and keeps the precision of the printed values. The tolerance is the smaller of one unit of the payable amount's printed precision or the recognized currency's ISO 4217 minor unit. Unknown minor units leave the result inconclusive. The signed difference is the OCR payable amount minus the calculated amount. [ISO 4217 maintenance agency](https://www.six-group.com/en/products-services/financial-information/market-reference-data/data-standards.html)

Only reliable printed monetary components are shown. The checker leaves unstructured item tables and unsupported layouts for manual review. A consistent result describes the arithmetic of the recognized values. Changes to the original currency or numeric amount mark the result as referring to the OCR extraction. Equivalent amount formatting and edits to a converted INR amount leave the original arithmetic result intact. A mismatch is advisory, and saving still requires explicit INR confirmation.

## Reference rates

Live retrieval defaults to disabled. After team approval, set `RECEIPT_ENABLE_LIVE_RATES=1` on the FastAPI backend and give it outbound HTTPS access to `api.frankfurter.dev`. Frankfurter's public API uses no account or API key. The browser continues to call the receipt API through the same origin or its configured `apiBaseUrl`. [Frankfurter documentation](https://frankfurter.dev/)

The backend retrieves `GET /v2/rate/{base}/INR`, adding `?date=YYYY-MM-DD` for a historical transaction. Today's transaction uses the latest published rate, with today determined in India Standard Time. Historical lookups never fall back to a latest-rate request. The backend accepts the provider's documented lookback of up to 14 days and exposes both dates. Responses dated after the requested date are rejected. The provider's historical coverage varies by pair and date. [Frankfurter v2 OpenAPI](https://api.frankfurter.dev/v2/openapi.json) · [Frankfurter methodology](https://frankfurter.dev/methodology/)

Only the original currency code, INR and the historical rate date are sent to Frankfurter. The receipt image, OCR output, merchant, category and transaction amount stay with the receipt app. Provider calls have a bounded socket timeout, a response-size limit and a bounded in-process cache. The cache keeps latest rates for 15 minutes and historical rates for 24 hours. The application shares a single lookup among concurrent requests for the same rate and uses no automatic provider retry.

Reference rates can differ from card or bank settlement amounts. The backend multiplies the original amount by the INR-per-unit rate using `Decimal` and rounds to two decimal places with `ROUND_HALF_UP`. For example, an exact INR result of `1.005` rounds to `1.01`. It validates the rounded amount against the shared expense range. An ordinary INR receipt can still save its unconverted reviewed amount using the existing precision rules.

## Receipt API

| Endpoint | Request | Success |
| --- | --- | --- |
| `POST /api/receipts/process` | Multipart form with one file in `image` | `200` with nullable `merchant`, `date`, `amount`, `currency` and `suggested_category`, plus `foreign_only`, `warnings`, `review_token`, `conversion_enabled`, `supported_currencies`, `date_needs_review` and `financial_verification` |
| `POST /api/receipts/convert` | JSON with `original_currency`, `original_amount`, `transaction_date`, `review_token` and optional `manual_rate` | `200` with original currency and amount, `target_currency`, `exchange_rate`, `transaction_date`, `effective_date`, `converted_amount`, `provider`, `rate_source`, `warnings` and any `conversion_token` |
| `POST /api/receipts/confirm` | JSON with reviewed `merchant`, `date`, `amount`, `category`, `currency: "INR"`, `inr_confirmed: true`, `amount_source`, and the returned `review_token` | `201` with normalized confirmed values after storage succeeds |

Use real calendar dates in `YYYY-MM-DD` format, supported uppercase currency codes and positive plain decimal strings such as `"54.50"`. Conversion accepts up to 64 characters in an original amount or manual rate. The requested date must be today or earlier. INR-to-INR uses a rate of 1 locally. Rate and amount response fields are decimal strings. A manual rate returns a null effective date and uses no provider. Processing and conversion leave expense storage untouched.

For confirmation, use `amount_source: "ocr"` for an unchanged OCR amount with recognized INR, `"manual"` for a user-entered INR amount, `"manual_rate"` for a result from a manually supplied rate, or `"conversion"` for a reference-rate result. When the original currency remains unresolved and could be INR, choose INR after verifying the receipt and submit `amount_source: "manual"` with `verified_original_currency: "INR"` to reuse the number. A signed `foreign_only` flag means the payable currency evidence excludes INR, even if it points to several foreign currencies. Those amounts require conversion or a separately entered INR equivalent.

The verification object contains the status, original currency or notation, extracted components, calculation method, and any expected amount, OCR payable amount, difference and tolerance. The monetary fields are decimal strings and unavailable values are null. It also includes an explanation and any reasons the result is inconclusive.

With either calculated result, send `conversion: {original_currency, original_amount, conversion_token}`. The signed conversion token binds the original fields, reviewed transaction date, rate, effective date, rate source and final INR amount to that receipt's signed review token. It expires after 15 minutes. A server restart invalidates both tokens and requires the image to be processed again. Errors use `{"detail":{"code":"…","message":"…"}}`.

The expense readers use Pandas numeric inference and clean numbers by stripping characters, including exponent markers. Confirmation rejects scientific notation and accepts amounts from `0.0001` up to values below `10000000000000000`, subject to the float remaining outside exponent notation. The API and CSV preserve submitted decimal precision. Pandas and downstream metrics use floats, so individual values and totals can round. Custom categories are supported. Merchant and category whitespace is normalized, category is title-cased, and both fields reject unsafe controls and spreadsheet formula prefixes.

## Shared CSV and integration

The standalone app defaults to `data/runtime/expenses.csv`. Override it with `EXPENSE_CSV_PATH`. Relative paths resolve from the repository root. Choose a runtime path separate from committed samples.

```csv
Date,Category,Amount,Description
2026-12-05,Food,950.00,ALDER KITE MARKET
```

The first successful save creates the file and header if needed. Subsequent saves validate the UTF-8 CSV header and row shape, preserve existing rows, and publish the updated file with a same-directory atomic replacement. All saved amounts are INR. The original currency, rate, effective date and conversion evidence are review-only fields. Use one backend worker for the standalone app because write locking, signing keys and the rate cache are process-local. Windows file sharing can still prevent a save after the short retry window.

The existing analysis processor and metrics can read confirmed receipt rows. The chatbot can load them through `set_expense_file(path)`, which caches the cleaned data. Team decisions remain for the shared CSV path, writer coordination across processes and application-wide cache refresh. The receipt router can be mounted in the shared FastAPI app with `app.include_router(router)` using `backend.receipts.router.router`.

## Verification

From the repository root, run the Python suite using a fresh temporary directory. The smoke flag includes real OCR for the five synthetic fixtures in `data/test_receipts/`.

```powershell
.\venv\Scripts\python.exe -m pip check
$env:RUN_RECEIPT_OCR_SMOKE = '1'
Remove-Item Env:RECEIPT_ENABLE_LIVE_RATES, Env:RUN_RECEIPT_FX_LIVE_SMOKE -ErrorAction SilentlyContinue
$receiptTestTemp = Join-Path '.pytest_cache' ('receipt-tests-' + [guid]::NewGuid())
.\venv\Scripts\python.exe -m pytest -q --basetemp $receiptTestTemp
```

From `frontend`, run the browser tests and production build. Browser tests use local servers, display **Simulated Frankfurter v2** for mocked reference rates, and write to an isolated CSV under `.pytest_cache`. Use installed Microsoft Edge on Windows, or use Playwright Chromium with `RECEIPT_BROWSER_CHANNEL` unset.

```powershell
$env:RECEIPT_BROWSER_CHANNEL = 'msedge'
npm.cmd test
npm.cmd run build
```

Generate the financial review examples from the repository root and upload them through the local app. The command prints the generated fixture directory under `.pytest_cache`.

```powershell
.\venv\Scripts\python.exe -m tests.receipt_financial_fixtures
```

| Image | Expected result | OCR payable | Calculated payable |
| --- | --- | --- | --- |
| `consistent.png` | Consistent | INR 113.00 | INR 113.00 |
| `mismatch.png` | Mismatch | INR 110.00 | INR 113.00 |
| `inconclusive.png` | Inconclusive with unclear tax treatment | INR 113.00 | Unavailable |
| `foreign.png` | Consistent in original currency | CHF 54.50 | CHF 54.50 |

After external API usage is approved, the optional smoke test can verify CHF to INR for 30 July 2007 against Frankfurter. It uses synthetic rate inputs only.

```powershell
$env:RECEIPT_ENABLE_LIVE_RATES = '1'
$env:RUN_RECEIPT_FX_LIVE_SMOKE = '1'
.\venv\Scripts\python.exe -m pytest -q tests/test_receipt_currency.py::test_live_frankfurter_historical_chf_to_inr
Remove-Item Env:RECEIPT_ENABLE_LIVE_RATES, Env:RUN_RECEIPT_FX_LIVE_SMOKE
```

OCR can miss text or split it into separate lines. Ambiguous names and conflicting totals may require manual entry. Numeric dates with two valid interpretations use day-first by default and produce a warning. The synthetic fixture results describe those specific files. The review button blocks repeated submissions while a save is in progress. Separate confirmations and retries after a lost response can create duplicate records.
