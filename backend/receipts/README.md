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

- If the selected payable amount is clearly foreign, the review shows the original amount and leaves the INR field blank. Enter a verified INR equivalent manually and explicitly confirm it. Confirmation rejects a direct numeric copy of the recognized foreign amount. The user supplies and verifies the INR value. The application does no conversion.
- A standalone `$`, `¥`, or `Rs` can represent more than one currency. When OCR cannot resolve the notation to a currency code, verify the receipt and enter an INR amount manually.
- An unmarked payable amount may be shown as a suggestion when the receipt has no competing currency evidence. Verify the original currency before confirming it. When competing values or currency cues make the association unclear, the INR field starts blank. A clearly identified equivalent is treated separately from the payable total.

## Receipt API

| Endpoint | Request | Success |
| --- | --- | --- |
| `POST /api/receipts/process` | Multipart form with one file in `image` | `200` with nullable `merchant`, `date`, `amount`, `currency` and `suggested_category`, plus `warnings` and `review_token` |
| `POST /api/receipts/confirm` | JSON with reviewed `merchant`, `date`, `amount`, `category`, `currency: "INR"`, `inr_confirmed: true`, `amount_source`, and the returned `review_token` | `201` with normalized confirmed values after storage succeeds |

Use a real calendar date in `YYYY-MM-DD` format and submit a positive plain decimal string such as `"950.00"`. Set `amount_source` to `"ocr"` for the unchanged OCR amount or `"manual"` for a user-entered amount. The signed review token binds the extracted amount and currency to the confirmation checks. If the server restarts during review, clear the image, select it again, and reprocess it to obtain a valid token. Error bodies use `{"detail":{"code":"…","message":"…"}}`.

The expense readers use Pandas numeric inference and clean numbers by stripping characters, including exponent markers. Confirmation rejects scientific notation and accepts amounts from `0.0001` up to values below `10000000000000000`, subject to the float remaining outside exponent notation. The API and CSV preserve submitted decimal precision. Pandas and downstream metrics use floats, so individual values and totals can round. Custom categories are supported. Merchant and category whitespace is normalized, category is title-cased, and both fields reject unsafe controls and spreadsheet formula prefixes.

## Shared CSV and integration

The standalone app defaults to `data/runtime/expenses.csv`. Override it with `EXPENSE_CSV_PATH`. Relative paths resolve from the repository root. Choose a runtime path separate from committed samples.

```csv
Date,Category,Amount,Description
2026-12-05,Food,950.00,ALDER KITE MARKET
```

The first successful save creates the file and header if needed. Subsequent saves validate the UTF-8 CSV header and row shape, preserve existing rows, and publish the updated file with a same-directory atomic replacement. Use one backend worker for the standalone app. The lock coordinates threads in that process. Windows file sharing can still prevent a save after the short retry window.

The existing analysis processor and metrics can read confirmed receipt rows. The chatbot can load them through `set_expense_file(path)`, which caches the cleaned data. Team decisions remain for the shared CSV path, writer coordination across processes and application-wide cache refresh. The receipt router can be mounted in the shared FastAPI app with `app.include_router(router)` using `backend.receipts.router.router`.

## Verification

From the repository root, run the Python suite using a fresh temporary directory. The smoke flag includes real OCR for the five synthetic fixtures in `data/test_receipts/`.

```powershell
.\venv\Scripts\python.exe -m pip check
$env:RUN_RECEIPT_OCR_SMOKE = '1'
$receiptTestTemp = Join-Path '.pytest_cache' ('receipt-tests-' + [guid]::NewGuid())
.\venv\Scripts\python.exe -m pytest -q --basetemp $receiptTestTemp
```

From `frontend`, run the browser tests and production build. The tests start local backend and frontend servers and use an isolated CSV under `.pytest_cache`. Use installed Microsoft Edge on Windows, or use Playwright Chromium with `RECEIPT_BROWSER_CHANNEL` unset.

```powershell
$env:RECEIPT_BROWSER_CHANNEL = 'msedge'
npm.cmd test
npm.cmd run build
```

OCR can miss text or split it into separate lines. Ambiguous names and conflicting totals may require manual entry. Numeric dates with two valid interpretations use day-first by default and produce a warning. The synthetic fixture results describe those specific files. The review button blocks repeated submissions while a save is in progress. Separate confirmations and retries after a lost response can create duplicate records.
