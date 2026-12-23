# Receipt processing

The combined finance app uses local RapidOCR to extract a merchant, date and payable amount from a JPEG or PNG and suggest a category. Review and correct the draft before saving an INR expense.

## Setup and start

Use Python 3.12 and Node `^20.19.0 || >=22.12.0`. From the repository root in PowerShell, set up the environments if needed.

```powershell
py -3.12 -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
npm.cmd --prefix frontend ci
```

The pinned RapidOCR package includes the local models. The receipt engine verifies their digests before inference.

The normal chatbot uses Member A's configured `LLM_PROVIDER` (`groq` or `ollama`) and optional `LLM_FALLBACK`. Groq requires `GROQ_API_KEY`; Ollama requires the configured `OLLAMA_MODEL` to be available on the configured server. General-finance retrieval uses the existing finance documents and the Ollama `nomic-embed-text` embedding model. Configure these settings privately before using the normal chatbot. The isolated verification commands below disable dotenv loading.

Start the shared API on loopback with an isolated expense CSV. Set `$python` to the existing Python executable if the virtual environment is outside the worktree.

```powershell
$python = (Resolve-Path '.\venv\Scripts\python.exe').Path
$env:PYTHON_DOTENV_DISABLED = '1'
$env:RECEIPT_ENABLE_LIVE_RATES = '0'
$env:EXPENSE_CSV_PATH = Join-Path (Get-Location) ('.pytest_cache/manual-' + [guid]::NewGuid() + '.csv')
& $python -m uvicorn backend.api:app --host 127.0.0.1 --port 8000 --no-access-log
```

For manual verification with controlled chatbot answers and manual currency conversion, use the same command with `tests.receipt_browser_app:app` in place of `backend.api:app`. Set `RECEIPT_TEST_REFERENCE_RATES=0` for the manual-only test harness. Its synthetic chatbot deliberately answers every question with the current total spending. The normal `backend.api:app` uses the actual chatbot graph.

In a second terminal from the repository root, start Vite and open `http://127.0.0.1:5173`.

```powershell
npm.cmd --prefix frontend run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

## Review and save

Open **Receipts** in the sidebar, or the paperclip in the chat window. Choose a JPEG or PNG up to 10 MiB and 20 megapixels, then select **Process Receipt**. Check the merchant, date, amount and category. Fill missing fields, confirm that the reviewed amount is in INR, and save it. Ambiguous fields can require manual review.

For foreign receipts, select the original currency and check the original amount and date. Enter a verified INR amount or use a manual exchange rate for a supported currency. Live reference rates default to disabled. Keep them disabled for local verification. Authorized normal usage can enable the existing automatic reference-rate conversion with `RECEIPT_ENABLE_LIVE_RATES=1`.

Financial verification compares the original OCR payable against the printed breakdown. Unresolved adjustments may produce an inconclusive result. The comparison is advisory and cannot establish receipt authenticity. The draft amount stays editable.

## API and storage

| Endpoint | Request | Success |
| --- | --- | --- |
| `GET /api/expenses/analysis` | Active dataset | `200` with the existing `/analyze` response structure |
| `POST /api/receipts/process` | One multipart file named `image` | `200` with the draft, warnings, verification and signed review token |
| `POST /api/receipts/convert` | JSON with the original currency, amount, date, review token and optional manual rate | `200` with the INR result and signed evidence for a calculated conversion |
| `POST /api/receipts/confirm` | JSON with the reviewed fields, amount source, review token and explicit INR confirmation. Include the signed conversion evidence for a calculated conversion. | `201` with the saved expense |

Use ISO dates (`YYYY-MM-DD`) and positive plain decimal strings. The conversion and confirmation JSON limits are 4 KiB and 4 MiB. At most two receipt processing requests are admitted at a time per process.

The active dataset defaults to `data/uploads/expenses.csv`. Set `EXPENSE_CSV_PATH` to select another runtime file. Relative paths resolve from the repository root. An existing legacy `data/runtime/expenses.csv` is used if it is the sole runtime file. If both default and legacy files exist, select the intended dataset explicitly. The application leaves both files intact until an explicit upload replaces the selected dataset. Tracked test fixtures are read-only.

Uploads validate the four required columns (`Date,Category,Amount,Description`), accepting case, surrounding whitespace and column reordering. The stored upload uses canonical headers and retains the original expense field text, including invalid rows that cleaning skips with warnings. Extra columns are omitted with an explicit warning. Malformed rows, duplicate required headers and uploads with no usable transactions are rejected. A missing active file returns an empty analysis until the first successful upload or receipt confirmation.

Both chatbot and analysis read the same cleaned snapshot under the shared process-local storage lock. Blank cells are missing values, while literal `NA` and `None` are preserved. Invalid dates and amounts are skipped consistently. Scientific notation is interpreted numerically, and non-finite or unrepresentable analysis values are rejected. Receipt and chatbot writers preserve validated Decimal amounts in plain decimal notation. File replacement is atomic.

Each review token is bound to the dataset generation when processing starts. Uploading a replacement invalidates prior reviews, and stale confirmation returns `409 dataset_changed`. Retry an uncertain confirmation with the same review and fields. For up to one hour from processing, an identical retry against the same generation returns the original success. A changed submission to a consumed review returns `409`. Failed writes leave the review retryable. The process retains up to 512 unexpired successes for the active dataset and returns `503` on new saves at capacity. Success is recorded immediately after atomic replacement. The chatbot reads the file on demand, so a subsequent reader failure does not repeat the write. A restart invalidates tokens and clears retry records.

## Test

Run Python with local OCR, dotenv loading and live services disabled.

```powershell
$env:PYTHON_DOTENV_DISABLED = '1'
$env:RUN_RECEIPT_OCR_SMOKE = '1'
Remove-Item Env:RUN_LLM_TESTS -ErrorAction SilentlyContinue
$env:RECEIPT_ENABLE_LIVE_RATES = '0'
Remove-Item Env:RUN_RECEIPT_FX_LIVE_SMOKE -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path '.pytest_cache' | Out-Null
$receiptTestTemp = Join-Path '.pytest_cache' ('receipt-tests-' + [guid]::NewGuid())
& $python -m pytest -q --basetemp $receiptTestTemp
& $python -m pip check
$env:RECEIPT_PYTHON = $python
$env:RECEIPT_BROWSER_CHANNEL = 'msedge'
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run test:receipt
npm.cmd --prefix frontend run build
```

Browser tests require installed Microsoft Edge or Playwright Chromium with the channel variable unset. They exercise the combined application, shared API, isolated CSV, controlled chatbot answers and simulated rates. Set `RECEIPT_PYTHON` to the absolute Python executable path when using a virtual environment outside the worktree. The Python smoke covers the five synthetic images in `data/test_receipts/`.

## Integration

Use one backend process. Synchronization and retry protection are process-local and have no durability across crashes, restarts or multiple workers. The shared React application includes chatbot and receipt navigation. Successful uploads clear the chat history and receipt review. Successful or uncertain saves clear chat history, and uncertain receipt confirmations can retry the same review.

The React dashboard fetches `GET /api/expenses/analysis` on load and again after a CSV upload, a receipt confirmation or a chat answer. It returns the existing `transactions`, `total`, `date_range`, `by_category`, `highest_category`, `top_3`, `monthly_summary`, `unusual_expenses`, `insights` and `warnings` structure. The empty response has zero transactions and total, empty categories and a null date range. The `POST /analyze` file endpoint remains available. Vite's proxy accepts `RECEIPT_API_TARGET` for the loopback shared API.

The production build and browser tests use the shared React entry point. `backend.main:app` remains as test infrastructure for the isolated receipt API regression tests. Keep real receipt data and signed review evidence out of logs and the repository.
