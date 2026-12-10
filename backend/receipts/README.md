# Receipt processing

The receipt app uses local RapidOCR to extract a merchant, date and payable amount from a JPEG or PNG and suggest a category. Review and correct the draft before saving an INR expense.

## Setup and start

Use Python 3.12 and Node `^20.19.0 || >=22.12.0`. From the repository root in PowerShell, set up the environments if needed.

```powershell
py -3.12 -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
npm.cmd --prefix frontend ci
```

The pinned RapidOCR package includes the local models. The receipt engine verifies their digests before inference.

Start the API on loopback with an isolated CSV.

```powershell
$env:RECEIPT_ENABLE_LIVE_RATES = '0'
$env:EXPENSE_CSV_PATH = Join-Path '.pytest_cache' ('receipt-manual-' + [guid]::NewGuid() + '.csv')
Write-Output $env:EXPENSE_CSV_PATH
.\venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

In a second terminal from the repository root, start Vite and open `http://127.0.0.1:5173`.

```powershell
npm.cmd --prefix frontend run dev -- --port 5173 --strictPort
```

## Review and save

Choose a JPEG or PNG up to 10 MiB and 20 megapixels, then select **Process Receipt**. Check the merchant, date, amount and category. Fill missing fields, confirm that the reviewed amount is in INR, and save it. Ambiguous fields can require manual review.

For foreign receipts, select the original currency and check the original amount and date. Enter a verified INR amount or use a manual exchange rate for a supported currency. Live Frankfurter reference rates default to disabled. Enable `RECEIPT_ENABLE_LIVE_RATES=1` only after team approval. The request sends the currency pair and, for a historical lookup, the date.

Financial verification compares the original OCR payable against the printed breakdown. A mismatch or inconclusive result is advisory. The draft amount stays editable.

## API and storage

| Endpoint | Request | Success |
| --- | --- | --- |
| `POST /api/receipts/process` | One multipart file named `image` | `200` with the draft, warnings, verification and signed review token |
| `POST /api/receipts/convert` | JSON with the original currency, amount, date, review token and optional manual rate | `200` with the INR result and signed evidence for a calculated conversion |
| `POST /api/receipts/confirm` | JSON with the reviewed fields, amount source, review token and explicit INR confirmation. Include the signed conversion evidence for a calculated conversion. | `201` with the saved expense |

Use ISO dates (`YYYY-MM-DD`) and positive plain decimal strings. The conversion and confirmation JSON limits are 4 KiB and 4 MiB. At most two receipt processing requests are admitted at a time per process.

The API defaults to `data/runtime/expenses.csv`. Set `EXPENSE_CSV_PATH` to override it. Relative paths resolve from the repository root. The UTF-8 CSV columns are exactly `Date,Category,Amount,Description`. Amounts are INR and the merchant is stored in Description. Each append preserves existing rows and replaces the CSV atomically.

Retry an uncertain confirmation with the same review and fields. For up to one hour from processing, a retry to the same resolved CSV returns the original success. A changed submission to a consumed review returns `409`. Failed writes leave the review retryable. The process retains up to 512 unexpired successes and returns `503` on new saves at capacity. After a review expires, check the expense file before processing the image again. A restart invalidates tokens and clears the retry records.

## Test

Run Python with local OCR and live rate retrieval disabled.

```powershell
$env:RUN_RECEIPT_OCR_SMOKE = '1'
$env:RECEIPT_ENABLE_LIVE_RATES = '0'
Remove-Item Env:RUN_RECEIPT_FX_LIVE_SMOKE -ErrorAction SilentlyContinue
$receiptTestTemp = Join-Path '.pytest_cache' ('receipt-tests-' + [guid]::NewGuid())
.\venv\Scripts\python.exe -m pytest -q --basetemp $receiptTestTemp
.\venv\Scripts\python.exe -m pip check
$env:RECEIPT_BROWSER_CHANNEL = 'msedge'
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
```

Browser tests require installed Microsoft Edge or Playwright Chromium with the channel variable unset. They use an isolated CSV and simulated rates. The Python smoke covers the five synthetic images in `data/test_receipts/`.

## Integration

Use one backend process and one CSV writer. Retry protection is process-local and has no durability across crashes, restarts or multiple workers. The standalone app is for loopback use.

Mount `backend.receipts.router.router` in the shared FastAPI host and mount `ReceiptWorkflow` in the shared React app. Vite proxies `/api/receipts` locally and accepts `RECEIPT_API_TARGET`. For the built UI, route the API on the same origin or configure the component's `apiBaseUrl` with the host's cross-origin policy.

Agree on the shared CSV path, reader refresh and account ownership before shared use. The chatbot currently requires an explicit reload, and the readers can interpret literal text such as `NA` and `None` as missing. Keep real receipt data and signed review evidence out of logs and the repository.
