# Batch 5.5 Receipt Processing Validation

## 1. Repository verification and checkpoint

Validated on 9 December 2026. The initial working tree was clean on `feature/roshan-receipt-processing`. HEAD was `b4e2f04`, five commits ahead of its tracking branch. Backup branch `backup/roshan-before-batch55-54c298b` resolved to `54c298b`. Local `origin/main` resolved to `e99fca3` and Git confirmed that commit is an ancestor of HEAD.

The existing backup and the recorded clean HEAD in `.pytest_cache/batch55/checkpoint-*.txt` provide recovery references for this batch. A copy of the four validation files is in `.pytest_cache/batch55/validation-source-checkpoint`. Tracked edits are limited to validation tests and the new files listed in section 14. Git refs were left at their verified starting commits.

The entry points are the FastAPI receipt router and React review component. The service calls Pillow preprocessing, a serialized local RapidOCR engine, field extraction, categorization and advisory financial verification. Confirmation writes a reviewed INR row to the shared CSV. Python unit, service and API tests live in `tests/`. Playwright covers the React workflow and exercises the real local service with synthetic reference rates.

The host reported Windows 11 build 26300, Intel Core i3-1005G1 at 1.20 GHz and four logical processors. The project virtual environment used Python 3.12.0 x64, Pillow 13.0.0, RapidOCR 3.10.0 and ONNX Runtime 1.32.0. The frontend used Node 20.20.2, npm 10.8.2, React 19.2.8, Vite 7.3.6, Playwright 1.65.2 and Edge 158.0.4370.61.

## 2. Baseline test results

| Check | Passed | Failed | Skipped | Duration |
| --- | ---: | ---: | ---: | --- |
| Complete Python with real OCR | 444 | 0 | 1 | 58.04 s reported by pytest |
| Complete Edge Playwright | 14 | 0 | 0 | 3.4 min reported by Playwright |
| Vite production build | Yes | — | — | 11.23 s reported by Vite |
| Python dependency integrity | No broken requirements | — | — | — |
| Git whitespace, working tree and checkpoint-to-HEAD | Passed | — | — | — |

The one skip was the opt-in Frankfurter live rate smoke test. The first sandboxed Edge and Vite invocations stopped with `spawn EPERM` before executing browser tests or building assets. Both succeeded when child process launch was permitted. The synchronized chatbot data tests passed within the Python suite. Live rates stayed disabled throughout, with browser reference-rate tests using their local fixture. No model evaluation ran.

## 3. Python coverage

Coverage.py 7.18.0 measured the complete Python regression suite with real OCR enabled after the two additional tests. It ran from an isolated tool directory. The overall totals were **97.57% line coverage** and **93.55% branch coverage**. The table uses executable statements for lines and reports no branch percentage when the denominator is zero.

| Receipt module | Lines covered | Line coverage | Branches covered | Branch coverage |
| --- | ---: | ---: | ---: | ---: |
| `__init__.py` | 0/0 | — | 0/0 | — |
| `api_schemas.py` | 144/144 | 100.00% | 16/16 | 100.00% |
| `categorizer.py` | 17/17 | 100.00% | 2/2 | 100.00% |
| `currency.py` | 153/160 | 95.63% | 48/52 | 92.31% |
| `extractor.py` | 324/329 | 98.48% | 152/160 | 95.00% |
| `financial_verifier.py` | 186/190 | 97.89% | 83/86 | 96.51% |
| `image_processor.py` | 75/83 | 90.36% | 30/38 | 78.95% |
| `ocr_engine.py` | 69/70 | 98.57% | 15/16 | 93.75% |
| `router.py` | 181/185 | 97.84% | 48/50 | 96.00% |
| `schemas.py` | 31/31 | 100.00% | 0/0 | — |
| `service.py` | 30/30 | 100.00% | 0/0 | — |
| `storage.py` | 75/78 | 96.15% | 12/14 | 85.71% |
| **Total** | **1285/1317** | **97.57%** | **406/434** | **93.55%** |

- `image_processor.py` has the lowest branch coverage. Misses include invalid Python arguments, unsupported source types, invalid dimensions, and a direct Pillow-limit rejection path. Public upload size and decoded-image safeguards and Pillow warning handling were exercised.
- `router.py` misses multipart read I/O failure and the catch-all processing failure response. `ocr_engine.py` misses the exception wrapper for non-model initialization errors. A focused local error-injection check would verify stable response codes and privacy when host resources fail.
- `storage.py` misses final replacement after all Windows retry delays, cleanup errors, and the exit before a stage is created. Locked or unwritable directories can affect availability and leave staging files if cleanup also fails. The tests cover earlier sharing-violation recovery and simulated replacement failure with successful cleanup.
- `currency.py` misses redirect refusal, invalid manual-rate and INR/manual-rate conflicts at the converter boundary, waiter timeout, cache saturation and the response read deadline. These matter for reliability if live conversion is enabled. Live conversion was disabled for this run.
- `extractor.py` misses several malformed geometry and numeric grouping paths. `financial_verifier.py` misses missing monetary values on some standalone subtotal qualifiers, positive tax on a tax-exempt receipt, and negative computed payable. These merit targeted semantic cases when changing the rules. The observed invoice-header defect exercised covered code.

## 4. Synthetic benchmark dataset

The 30 receipts use fictional merchants, synthetic dates and transaction values, four layouts and five image treatments alongside 25 clean PNGs. Layouts include a centered till slip, a headed invoice, a wide layout with separated amount columns, and a narrow receipt with detached currency and total. Treatments include a 12-degree rotation, a 90-degree rotation without EXIF orientation, low contrast, two JPEG encodes at quality 50 and 27, and Gaussian blur with radius 2.3. Rendering uses Windows Arial and Consolas. The manifest records each image's dimensions and SHA-256 digest.

Expected categories were Food 13, Travel 3, Shopping 5, Health 5 and Bills 4. Expected currencies were INR 17, CHF 3, EUR 2, USD 3, GBP 3 and unresolved 2. Ground truth assigned 17 consistent, one mismatch and 12 inconclusive financial statuses. Printed data includes tax-inclusive and tax-exclusive subtotals, GST breakdowns, conflicting taxes, discounts, delivery and service charges, rounding, competing totals, currency equivalents and deliberately unavailable fields.

The benchmark calls the existing `ReceiptProcessingService.process` with the actual image bytes. Ground truth comes from the fixture definitions and printed data. Merchant comparison folds case and collapses whitespace. Punctuation and spelling remain significant. Dates compare as exact ISO calendar dates, amounts as exact Decimal values, and currency codes, categories and financial statuses by exact match. Expected categories use the repository's merchant and item keywords.

## 5. OCR field-level accuracy

Ordinary field accuracy uses only fields with a defined value. Complete extraction requires all five ordinary fields on receipts where all five were defined. Financial status has its own metric. Intentionally unavailable fields count toward the uncertainty metric. A null or unresolved notation is an abstention where appropriate. A proposed day-first date earns review credit only with an explicit ambiguity warning. Incorrect extraction uses all five-field decisions, including uncertainty decisions, and counts populated wrong values and unqualified guesses. Missing fields with a known answer are counted separately. Each actual value and its warnings remain in the raw output.

| Metric | Numerator | Denominator | Percentage |
| --- | ---: | ---: | ---: |
| Merchant | 29 | 29 | 100.00% |
| Date | 27 | 27 | 100.00% |
| Payable amount | 28 | 28 | 100.00% |
| Original currency | 27 | 28 | 96.43% |
| Category | 30 | 30 | 100.00% |
| Financial status | 24 | 30 | 80.00% |
| Complete extraction | 23 | 23 | 100.00% |
| Appropriate abstention or review | 8 | 8 | 100.00% |
| Incorrect populated field or unqualified guess | 0 | 150 | 0.00% |
| Missing field with known ground truth | 1 | 142 | 0.70% |

Six uncertainty decisions returned no value. The ambiguous date and bare dollar sign retained a proposed interpretation or notation with an explicit review warning. Across the 142 known extraction values, exactly one was missing and none were populated with a wrong value.

## 6. Per-receipt results

Each cell shows the actual value when it matches ground truth. An arrow shows expected → actual when they differ. A dash is no value. The complete printed and OCR text, financial components and warnings are in the manifest and results JSON.

| Receipt and scenario | Merchant | Date | Amount | Currency | Category | Financial status | Result |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| R01 Grocery, explicit GST components | ALDER WREN GROCERY | 2025-01-16 | 354.00 | INR | Food | consistent | Pass |
| R02 Restaurant, tax and discount | BRINDLE SPOON BISTRO | 2025-02-17 | 411.00 | INR | Food | consistent → inconclusive | Financial status failed |
| R03 Fuel, inclusive subtotal and tender | CEDAR KESTREL FUEL | 2025-03-18 | 1200.00 | INR | Travel | consistent | Pass |
| R04 Shopping, tax-inclusive EUR with comma decimals | DUSK LOOM APPAREL | 2025-04-19 | 79.90 | EUR | Shopping | consistent → inconclusive | Financial status failed |
| R05 Health, CHF and EUR equivalent | EMBER FINCH PHARMACY | 2025-05-20 | 54.50 | CHF | Health | consistent | Pass |
| R06 Broadband, additional fee and positive rounding | FABLE BROADBAND | 2025-06-21 | 615.01 | INR | Bills | consistent | Pass |
| R07 US restaurant, service charge and sales tax | GULL QUILL RESTAURANT | 2025-07-22 | 58.50 | USD | Food | consistent → inconclusive | Financial status failed |
| R08 UK shopping, delivery fee and coupon | HEATHER ORBIT BOOKSHOP | 2025-08-23 | 42.49 | GBP | Shopping | consistent | Pass |
| R09 Matching aggregate and GST details | INDIGO MARSH SUPERMARKET | 2025-09-24 | 236.00 | INR | Food | consistent | Pass |
| R10 Conflicting aggregate and GST details | JUNIPER DUNE GROCERY | 2025-10-25 | 236.00 | INR | Food | inconclusive | Pass |
| R11 Printed payable conflicts with arithmetic | KITE HARBOUR CLINIC | 2025-11-26 | 238.50 | INR | Health | mismatch | Pass |
| R12 Percentage-only discount | LARK VIOLET BAKERY | 2025-12-27 | 93.00 | INR | Food | inconclusive | Pass |
| R13 Multiple discounts and negative rounding | MICA BRANCH FOOTWEAR | 2025-01-28 | 849.95 | INR | Shopping | consistent | Pass |
| R14 Unspecified tax treatment | NIMBUS WATER UTILITY | 2025-02-13 | 85.60 | GBP | Bills | inconclusive | Pass |
| R15 Missing subtotal; several printed amounts | OPAL WHEEL FUEL | 2025-03-14 | 962.40 | INR | Travel | inconclusive | Pass |
| R16 Mixed breakdown currencies | PARCH SUNSET CAFE | 2025-04-15 | 26.50 | CHF | Food | inconclusive | Pass |
| R17 Low-contrast US receipt | QUARTZ RIVER PHARMACY | 2025-05-16 | 19.25 | USD | Health | consistent → inconclusive | Financial status failed |
| R18 JPEG recompression and separate amount column | REED SKY ELECTRONICS STORE | 2025-06-17 | 77.50 | EUR | Shopping | consistent | Pass |
| R19 Moderate blur and a separate amount column | SABLE WING CANTEEN | 2025-07-18 | 180.00 | INR | Food | consistent | Pass |
| R20 Sideways image without EXIF orientation | THISTLE RIDGE FUEL | 2025-08-19 | 109.20 | USD | Travel | inconclusive | Pass |
| R21 Missing merchant, category from line item | — | 2025-09-20 | 75.00 | INR | Food | inconclusive | Merchant abstained |
| R22 Missing transaction date | UMBER HAZEL DENTAL | — | 200.00 | INR | Health | consistent → inconclusive | Date abstained, Financial status failed |
| R23 Ambiguous day/month order | VELLUM IVY CAFE | — → 2025-05-04 | 27.00 | GBP | Food | inconclusive | Date flagged for review |
| R24 Contradictory transaction dates | WILLOW LANTERN TELECOM | — | 430.00 | INR | Bills | inconclusive | Date abstained |
| R25 Missing payable label | YARROW PILOT GROCERY | 2025-10-21 | — | — | Food | inconclusive | Payable amount abstained, Original currency abstained |
| R26 Competing payable amounts in one currency | ZEPHYR COBALT APPAREL | 2025-11-22 | — | INR → — | Shopping | inconclusive | Payable amount abstained, Currency missing |
| R27 Unqualified dollar sign | ACORN COMET RESTAURANT | 2025-12-23 | 27.50 | — → $ | Food | inconclusive | Original currency flagged for review |
| R28 CHF payable and inline INR equivalent | BRASS WATTLE PHARMACY | 2025-01-24 | 54.50 | CHF | Health | consistent | Pass |
| R29 Earlier generic total and later final payment | CLOUD OCHRE SUPERMARKET | 2025-02-25 | 117.80 | INR | Food | consistent → inconclusive | Financial status failed |
| R30 Detached currency and total on narrow paper | DELTA CLOVER POWER UTILITY | 2025-03-26 | 865.20 | INR | Bills | consistent | Pass |

R02, R04, R07, R17, R22 and R29 had correct OCR text and correct recognized financial components, then returned an incorrect inconclusive status because of the invoice heading. R10, R14, R21 and R25 also received the spurious header warning, alongside valid reasons for being inconclusive. The structured comparison with and without the heading confirmed the cause in all ten cases.

R26 recognized both payable amounts and both INR markers. Amount abstention was appropriate and currency was lost in the same extraction branch. R23 and R27 correctly requested review of genuine ambiguity. No scored failure was traced to OCR recognition or categorization. Layout separation, blur, JPEG recompression and the two rotations preserved the scored fields on these individual samples.

## 7. Financial consistency verification

The structured suite uses existing hand-authored OCR lines for deterministic arithmetic and precision checks. The benchmark checks the same behavior through the real image pipeline. The Edge suite verifies what the user sees and what is saved. **C** means consistent, **M** means mismatch and **I** means inconclusive.

| # | Scenario | Expected | Actual and evidence |
| ---: | --- | --- | --- |
| 1 | Subtotal plus tax minus discount | C, INR 113.00 | C, INR 113.00 in Edge `consistent.png`. R02 expected INR 411.00 and returned I with the invoice header. |
| 2 | Incorrect printed payable | M. OCR amount stays as printed. | R11 M, INR 242.00 calculated and INR 238.50 payable, difference −3.50. Edge saved INR 112.50 after reviewing its separate mismatch fixture. |
| 3 | Tax-inclusive subtotal | C, printed subtotal without adding tax again | R03 C, INR 1200.00. Existing structured VAT case C, 118.00. R04 returned I with the header. |
| 4 | Tax-exclusive subtotal | C, subtotal plus printed tax | R01 C, INR 354.00. R05 C, CHF 54.50. |
| 5 | Multiple GST components | C, sum each component once | R01 C with CGST and SGST of INR 27.00 each. |
| 6 | Aggregate GST and matching breakdown | C, use GST once | R09 C, INR 236.00. Structured case covered both GST and total tax aggregates. |
| 7 | Conflicting GST aggregate and breakdown | I, omit computed amount | R10 I with the GST conflict and an extra invoice header warning. The structured test isolated the GST warning. |
| 8 | Multiple discounts | C, subtract both without overlap | R13 C, INR 849.95 after two discounts and rounding. Structured case counted matching aggregate and details once. |
| 9 | Percentage discount without a monetary value | I, leave expected amount blank | R12 I with missing monetary discount warning and payable INR 93.00. |
| 10 | Additional service charges | C, add stated charge | R19 C, INR 180.00 with service charge. R06 C with additional fee. R07 returned I with the header. |
| 11 | Delivery fee | C, add fee and subtract coupon | R08 C, GBP 42.49. |
| 12 | Positive and negative rounding | C, apply signed adjustment | R06 +0.01 and R13 −0.05 both C. Structured tests also passed parentheses and trailing-minus forms. |
| 13 | Missing subtotal | I, omit computed amount | R15 I, payable INR 962.40 retained. |
| 14 | Tax treatment missing | I, explain missing scope | Edge `inconclusive.png` displayed the tax-treatment warning and no calculated total. R14 had the expected warning plus the header warning. |
| 15 | Contradictory tax inclusion | I, flag conflict | Existing structured case returned I for exclusive subtotal and an inclusive price note. |
| 16 | Foreign currency | C in original currency | R05 and the Edge fixture both C at CHF 54.50. |
| 17 | Converted currency equivalent | C using original amount | R05 and R28 C at CHF 54.50 with separate EUR and inline INR equivalents. |
| 18 | Mixed or ambiguous currencies | I without invented currency or total | R16 I on CHF versus EUR breakdown, R27 I on bare `$` with unresolved currency warning. |
| 19 | Zero-decimal currency | JPY tolerance 1, C at a 1-unit difference and M at 2 | Both existing structured checks passed. |
| 20 | Three-decimal currency | KWD tolerance 0.001, C at 0.001 and M at 0.002 | Both structured KWD checks passed. BHD used tolerance 0.001 against an integer payable. |
| 21 | Unknown currency precision | I, no expected amount or tolerance | Structured test passed both unresolved OCR currency and an explicit unknown code. |
| 22 | Original numeric amount changes | Mark original OCR result as edited | Edge changed CHF 54.50 to 54.51 and displayed the notice. |
| 23 | Original currency changes | Mark original OCR result as edited | Edge changed CHF to EUR and displayed the notice beside the original CHF calculation. |
| 24 | Only final INR changes | Original verification remains current | Edge changed INR 1823.35 to 1820.00 and retained the original CHF verification. |
| 25 | Equivalent numeric formatting | Original verification remains current | Edge accepted INR `00113.0000` and CHF `00054.5000` as equivalent. A difference beyond JS float precision still triggered the edit notice. |

Structured assertions verified Decimal components, expected amounts, signed differences and currency-specific tolerance. Inconclusive results left derived values null when printed evidence was insufficient. The Edge mismatch case confirmed the check was advisory, retained the OCR amount until the user edited it, and wrote the manually reviewed amount after INR confirmation was checked again.

## 8. Performance

`time.perf_counter` measured the service and each pipeline stage in seconds. Each fresh child process processed one representative receipt. First receipt time covers the first service call including lazy model initialization. Child wall time also includes interpreter startup, imports and shutdown. Initialization includes model hash checks and object construction. OCR is recognition wall time with initialization subtracted when present. Validation and preprocessing are combined, as are extraction and categorization. The warm engine was initialized before any warm sample.

The three representatives are the R02 invoice, R18 wide recompressed JPEG and R30 narrow slip. Each has eight warm runs, interleaved. P95 uses nearest rank for at least 20 measurements and reflects the mixture of the three images. Storage measures one synchronous append including staged file flush and replacement against a fresh isolated CSV with one existing row. Timings omit HTTP and browser interaction.

### Cold runs in seconds

| Measurement | n | Min | Max | Mean | Median | P95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Fresh process wall time | 3 | 7.496 | 12.536 | 9.360 | 8.049 | — |
| First receipt including initialization | 3 | 4.549 | 9.501 | 6.259 | 4.727 | — |
| Model initialization | 3 | 1.748 | 2.292 | 1.999 | 1.957 | — |
| OCR excluding initialization | 3 | 2.723 | 7.119 | 4.201 | 2.762 | — |

The first measured receipt was R02 at 4.727 s. R02 was 1000 × 650, R18 was 1380 × 776 and R30 was 500 × 530 pixels.

### Warm runs and storage in seconds

| Measurement | n | Min | Max | Mean | Median | P95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Image validation | 24 | 0.001500 | 0.013614 | 0.004565 | 0.003779 | 0.007825 |
| Image preprocessing | 24 | 0.002840 | 0.019696 | 0.008549 | 0.007589 | 0.018163 |
| Validation and preprocessing | 24 | 0.004339 | 0.033310 | 0.013114 | 0.011153 | 0.023772 |
| OCR execution | 24 | 1.029 | 2.786 | 1.538 | 1.421 | 2.251 |
| Extraction and categorization | 24 | 0.000585 | 0.002406 | 0.000860 | 0.000776 | 0.001262 |
| Financial verification | 24 | 0.000416 | 0.001594 | 0.000685 | 0.000612 | 0.001286 |
| Warm receipt total | 24 | 1.035 | 2.798 | 1.553 | 1.435 | 2.287 |
| Confirmed CSV append | 24 | 0.009816 | 0.040867 | 0.012692 | 0.011522 | 0.014176 |
| Warm total R02 | 8 | 1.370 | 2.798 | 1.643 | 1.435 | — |
| Warm total R18 | 8 | 1.740 | 2.287 | 1.880 | 1.829 | — |
| Warm total R30 | 8 | 1.035 | 1.364 | 1.135 | 1.108 | — |

OCR accounted for about 99% of the mean warm service time on these inputs. The 24 warm measurements include only eight per image, so per-image P95 values are omitted.

## 9. Security and privacy findings

| Severity | Finding and affected code | Conditions and impact | Recommended correction |
| --- | --- | --- | --- |
| High, conditional deployment risk | The development application mounts the router without authentication or account scoping. [main.py](../main.py) mounts the shared storage endpoints in [router.py](router.py). | A deployment that exposes the standalone app to untrusted callers would let those callers use its receipt review and write workflow against the configured shared CSV. Local validation used the isolated application contract. | When integrating into a shared app, require authenticated ownership and apply resource controls at the application boundary. Keep the standalone workflow local. |
| Medium, code-confirmed missing control | The upload cap applies to `_read_receipt`, while JSON bodies on `convert_receipt` and `confirm_receipt` are read before Pydantic field limits apply. The development FastAPI app uses the framework's unset body cap. [router.py](router.py) | A large JSON request can consume application memory before validation if the deployment lacks a request cap. Resource impact was assessed from source. | Configure small request-body limits for conversion and confirmation and enforce them before parsing. |
| Medium, code-confirmed capacity limit | Per-image bounds and the OCR lock apply in `process_receipt`, `load_receipt_image` and `recognize`. Decoding occurs before acquiring the OCR lock. [router.py](router.py), [image_processor.py](image_processor.py), [ocr_engine.py](ocr_engine.py) | Concurrent valid uploads can retain encoded and decoded data while queued. Peak memory and service delay under load were outside this local run. | Bound in-flight image decoding and OCR work. Size and test the limit in the shared host. |
| Low, observed repeat behavior | An ordinary signed review carries no expiry or consumption state. Conversion evidence expires after 15 minutes and can be reused during that period. [router.py](router.py), `_read_review`, `_validate_conversion`, `confirm_receipt` | Two successful submissions of the same valid reviewed purchase appended two rows. A retry after an uncertain response can create a duplicate. API tests show altered evidence is rejected. | Coordinate a review lifetime and request-level retry policy during integration. This finding concerns request handling. |
| Low, deployment trade-off | Multipart file parts can spool above 1 MiB before the image is read into memory. [router.py](router.py), `_read_receipt` | Starlette closes spooled files on parse failure, and the route closes the form on success and read failure. Temporary disk use depends on the host and OS. | Use a private, quota-controlled temporary directory for the application. |
| Low, operational limitation | `_REVIEW_KEY` and the CSV write lock are process-local. [router.py](router.py), [storage.py](storage.py) | A restart invalidates earlier evidence. Multiple workers may reject evidence from another worker and can lose CSV updates when they replace files concurrently. | Run a single writer and worker for this standalone architecture. Coordinate distributed evidence and persistence if requirements change. |
| Informational, intentional disclosure | Signed review and conversion payloads provide integrity, and their hexadecimal encoding is readable. [router.py](router.py), `_review_token` and `_conversion_token` | A holder can read metadata such as currency, date and rate. The tokens do not contain raw receipt images or OCR text. | Handle the tokens as sensitive application data and exclude them from request and frontend telemetry. |
| Informational, configured path trust | The file destination comes from `EXPENSE_CSV_PATH` and the uploaded filename is unused by storage. [storage.py](storage.py), `from_config` | A misconfigured operator path or untrusted directory can affect another file. The receipt request cannot supply the path. | Keep the configured path and parent directory under application ownership. |

The local regression checks cover the 10 MiB file limit, multipart overhead limit, one image field, invalid media, corrupt or unsupported images and pixel limits. Truncated, malformed and multi-part edge cases are partly covered by the existing tests and parser review. The schema checks reject invalid dates, scientific notation, non-finite inputs, values outside the supported range, unsafe CSV prefixes and controls. Existing CSV rows are preserved as input data, so another writer must enforce its own spreadsheet safety. Token tests reject altered review and conversion evidence, mismatched original fields or rate source, and expired conversions.

Reference-rate request construction and mocked providers were reviewed. The request sends the currency pair and a historical date where applicable. It uses a fixed provider host with redirect refusal, timeout and response bounds. OCR and storage failure tests confirmed generic messages without receipt or filesystem values. The API response excludes the raw OCR text, and confirmed CSV rows contain only the four reviewed expense columns. Browser tests verified that stale processing and rate responses are discarded and that in-flight saves are guarded. No critical finding was identified in this scoped source review and local validation.

## 10. Storage reliability

The isolated API tests verified fresh file creation, exact `Date,Category,Amount,Description` order, UTF-8 rows and exact decimal serialization. They verified preservation of rows and a BOM, insertion after a file without a trailing newline, and success with 20 concurrent confirmations in one process. The added publication test observed an intact old destination and a complete same-directory stage immediately before the real replacement. After success the stage was gone.

Invalid UTF-8, malformed rows and incompatible headers produced a 409 response and preserved the destination. A simulated replacement failure returned a sanitized 503, preserved the previous CSV and cleaned up the staged file. A simulated transient Windows sharing error retried the same staged write and saved one row. Replaying a successful ordinary confirmation wrote a second row by design. The writer serializes each read-copy-replace cycle with a process-local lock. External writers and other workers do not share it, and the full-file copy costs grow with file size. Power-loss durability and cross-process races were assessed from the design.

## 11. Team module compatibility

Existing API integration tests confirmed that the expense CSV loads through `load_csv`, `check_columns`, `clean_amount` and `clean_category`. Aggregates included a Food entry of INR 950 and a Travel entry of INR 12.50. `set_expense_file(path)` loaded the same cleaned DataFrame into the chatbot. The new test measured INR 950 in the cached DataFrame, INR 1,900 in the saved CSV after a second confirmation, and INR 1,900 in the chatbot after an explicit reload.

The synchronized CLI accepts an optional positional CSV path with `argparse` in `backend/chatbot/chat.py`. It loads the file once using `set_expense_file` before building the graph. The default points at sample data. `get_expenses` uses the cached DataFrame until `set_expense_file` runs again. The CLI argument and startup path were inspected in source. The compatibility test exercised the data layer directly.

Shared integration still needs one agreed runtime path, receipt router and review UI wiring in the team application, and a reload signal or version check in each active chatbot reader after a successful write. The dashboard also needs to load the same file and refresh its view. For multiple writer processes, coordinate persistence before enabling concurrent writes. See the reader edge case in section 12.

## 12. Confirmed application defects and limitations

1. **Medium. The `TAX INVOICE` heading forces a false inconclusive result.** The generic tax rule in `financial_verifier._extract_components` matches the `TAX` prefix and interprets `INVOICE` as the amount. The resulting warning prevents calculation. Six otherwise consistent benchmark receipts were affected, and four legitimately inconclusive receipts gained a misleading warning. Reproduce with R02, R04, R07, R17, R22 or R29. The controlled run with the heading removed from the captured OCR lines restored all six expected results. Payable extraction and confirmation remain usable.
2. **Medium. The analysis and chatbot readers lose some literal CSV text.** The receipt API accepted merchant `NA` and category `None` and stored both literally. Pandas default NA inference in `backend/analysis/processor.py:load_csv` reloaded both as missing, and `clean_category` changed the category to `Uncategorized`. Both readers lost the description and changed reporting attribution. The amount remained INR 12.50. The isolated probe records the saved row and both parsed results.
3. **Low. Conflicting INR totals also erase clear currency evidence.** In R26 both competing payable labels explicitly say INR. `extractor._extract_amount` correctly leaves the amount for manual review, and its early return also discards the unambiguous currency. The user must verify and enter more information than the receipt requires.

Repeated confirmation, stale chatbot data until reload, and the process-local CSV lock are documented limitations. Their impact is described in sections 9–11.

## 13. Recommended fixes in priority order

1. Separate invoice headings from monetary tax labels. Preserve warnings for actual malformed tax entries and use R02 and the structured heading control as regression cases.
2. Agree on CSV text parsing with the spending analysis and chatbot owners. Preserve literal merchant and category strings while keeping intentional blank handling and numeric validation.
3. Keep resolved currency when the disagreement is limited to the amount and all relevant currency evidence agrees. Preserve the existing payoff warning and blank amount.
4. Before shared hosting, configure account ownership, request limits, bounded OCR admission and a coordinated storage and cache-refresh policy. Keep request retry and evidence expiry decisions in that integration work.

## 14. Created and modified files

| File | Purpose |
| --- | --- |
| [tests/receipt_batch55_cases.py](../../tests/receipt_batch55_cases.py) | Synthetic source cases and independent ground truth |
| [tests/receipt_batch55_benchmark.py](../../tests/receipt_batch55_benchmark.py) | Image generation, actual service evaluation and timing |
| [tests/test_receipt_api.py](../../tests/test_receipt_api.py) | Two isolated regression tests for atomic publication and repeated confirmation with cache reload |
| `backend/receipts/BATCH_5_5_VALIDATION.md` | This validation report |

Generated images, manifest, results, performance data, coverage files and execution logs live under `.pytest_cache/batch55`. No images or generated raw OCR artifacts were added to tracked fixtures.

## 15. Final automated results

| Check | Final result | Duration |
| --- | --- | --- |
| Complete Python with real OCR and coverage | 446 passed, 0 failed, 1 skipped | 43.23 s reported by pytest, 51.79 s command wall time |
| Complete Edge Playwright | 14 passed, 0 failed, 0 skipped | 1.3 min reported by Playwright, 82.53 s command wall time |
| Vite production build | Passed | 5.11 s reported by Vite, 8.75 s command wall time |
| Python dependency integrity | No broken requirements | — |
| Git whitespace | Passed for tracked changes and new source and documentation files | — |

The live Frankfurter smoke test was the sole final skip. Benchmark deviations are recorded in sections 5–7.

## 16. PowerShell reproduction

Run from the repository root. Use terminals that can launch the Edge and Vite child processes. The first Python command runs the existing baseline by excluding the two added test cases. Run the expensive commands in the order shown.

```powershell
git status --short --branch
git rev-parse --short HEAD
git rev-parse --short backup/roshan-before-batch55-54c298b
git rev-parse --short origin/main
git merge-base --is-ancestor e99fca3 HEAD
git diff --check 54c298b HEAD

$env:RUN_RECEIPT_OCR_SMOKE = '1'
$env:RECEIPT_ENABLE_LIVE_RATES = '0'
Remove-Item Env:RUN_RECEIPT_FX_LIVE_SMOKE -ErrorAction SilentlyContinue
$env:RECEIPT_BROWSER_CHANNEL = 'msedge'
$batch = Join-Path '.pytest_cache' ('batch55-repro-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $batch | Out-Null
.\venv\Scripts\python.exe -m pytest -q -rs --basetemp (Join-Path $batch 'baseline') -k 'not test_storage_publishes_complete_staged_csv and not test_repeated_confirmation_appends_and_chatbot_requires_reload'
Push-Location frontend
npm.cmd test -- --reporter=list
npm.cmd run build
Pop-Location
.\venv\Scripts\python.exe -m pip check

.\venv\Scripts\python.exe -m tests.receipt_batch55_benchmark --output (Join-Path $batch 'benchmark')
.\venv\Scripts\python.exe -m pip --isolated install --target (Join-Path $batch 'coverage-tool') --index-url https://pypi.org/simple coverage==7.18.0
$batch55PreviousPythonPath = $env:PYTHONPATH
$env:PYTHONPATH = (Resolve-Path (Join-Path $batch 'coverage-tool')).Path
$env:COVERAGE_FILE = (Join-Path $batch 'receipt.coverage')
.\venv\Scripts\python.exe -m coverage run --branch --source=backend.receipts -m pytest -q -rs --basetemp (Join-Path $batch 'final')
.\venv\Scripts\python.exe -m coverage report -m
.\venv\Scripts\python.exe -m coverage json --pretty-print -o (Join-Path $batch 'coverage.json')
$env:PYTHONPATH = $batch55PreviousPythonPath
Remove-Item Env:COVERAGE_FILE

Push-Location frontend
npm.cmd test -- --reporter=list
npm.cmd run build
Pop-Location
.\venv\Scripts\python.exe -m pip check
git diff --check HEAD
git ls-files --others --exclude-standard | ForEach-Object {
    git -c core.autocrlf=false diff --no-index --check -- NUL $_
    if ($LASTEXITCODE -gt 1) { throw "Whitespace check failed for $_" }
}
```

To reproduce the financial header observation on a controlled input, run the following from the repository root.

```powershell
@'
from backend.receipts.extractor import extract_receipt
from backend.receipts.financial_verifier import verify_financial_consistency
from backend.receipts.ocr_engine import OCRLine, OCRResult

lines = (
    "BRINDLE SPOON BISTRO", "Date: 2025-02-17", "Subtotal before tax 420.00",
    "GST 21.00", "Discount 30.00", "Amount due INR 411.00",
)
for variant in (("TAX INVOICE", *lines), lines):
    ocr = OCRResult(tuple(OCRLine(line) for line in variant))
    result = verify_financial_consistency(ocr, extract_receipt(ocr))
    print(result.status, result.expected_amount, result.warnings)
'@ | .\venv\Scripts\python.exe -
```

The expected result is consistent in both cases. The current result is inconclusive with the heading and consistent at INR 411.00 when it is absent.

## 17. Manual financial verification

In the repository root, generate the existing financial fixtures and the new benchmark images, then start the local receipt API. The first generator prints the directory to use for the four named fixtures.

```powershell
.\venv\Scripts\python.exe -m tests.receipt_financial_fixtures
.\venv\Scripts\python.exe -m tests.receipt_batch55_benchmark --generate-only
$env:RECEIPT_ENABLE_LIVE_RATES = '0'
Remove-Item Env:RUN_RECEIPT_FX_LIVE_SMOKE -ErrorAction SilentlyContinue
$env:EXPENSE_CSV_PATH = Join-Path '.pytest_cache' ('batch55-manual-' + [guid]::NewGuid().ToString('N') + '.csv')
Write-Output $env:EXPENSE_CSV_PATH
.\venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

In a second PowerShell terminal, point Vite to that API and open the loopback URL in Edge.

```powershell
Set-Location 'C:\Users\Roshan\Desktop\ai-personal-finance-assistant\frontend'
$env:RECEIPT_API_TARGET = 'http://127.0.0.1:8000'
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

1. Open `http://127.0.0.1:5173`, choose `consistent.png` and click **Process Receipt**. Check the subtotal, GST and discount and confirm the panel and amount field show INR 113.00. Enter `00113.0000` in **Amount (INR)** and check the panel stays current. Enter `112.50` and verify the panel marks the result as describing the OCR extraction.
2. Click **Clear image**, process `mismatch.png` and check the reported difference is INR −3.00, the calculated amount is INR 113.00 and the prefilled OCR amount remains INR 110.00. Enter a valid merchant and category, keep INR 110.00 or enter a reviewed INR amount, tick the INR checkbox and click **Confirm & Add Expense**. Check the saved page and verify the CSV contains the chosen amount.
3. Click **Start a new receipt** and process `inconclusive.png`. Check for the unknown tax-treatment reason and an empty calculated total and tolerance. Compare with R10 for conflicting GST, R12 for a percentage-only discount and R16 for mixed currencies. Use **Clear image** between reviews and choose each file from `.pytest_cache/batch55/benchmark/images`.
4. Use the same directory to process R06, R08, R09, R13 and R28 individually. Confirm expected totals INR 615.01 with positive rounding, GBP 42.49 with delivery fee, INR 236.00 with matching GST aggregate, INR 849.95 with discounts and negative rounding, and CHF 54.50 with the INR equivalent set aside. Process R02 and check the known defect gives an inconclusive result while the payable amount remains INR 411.00.
5. Process `foreign.png`. Check for a CHF 54.50 result. Expand **Enter a manual exchange rate**, enter `33.456` in **Manual rate (INR per unit)** and click **Apply manual rate**. Check the INR result is 1823.35. Edit only the INR amount to `1820.00` and verify the financial result still applies. Enter `00054.5000` in **Original receipt amount** and verify the result still applies. Enter `54.51`, then restore `54.50` and select EUR as **Original currency**. Check that both substantive original edits make the panel say the calculation describes the OCR extraction.
6. For precision checks that bypass OCR, run the following existing tests from the repository root. They assert one JPY unit, 0.001 KWD, and an unavailable tolerance for unknown currency precision.

```powershell
.\venv\Scripts\python.exe -m pytest -q tests/test_receipt_financial_verifier.py -k 'currency_and_printed_precision_tolerance or unknown_currency_precision'
```

To reproduce the team reader defect, process `consistent.png`, set **Merchant name** to `NA`, **Category** to `None` and **Amount (INR)** to `12.50`. Tick the INR checkbox and confirm. Read the printed isolated CSV path using these commands from the repository root, replacing the quoted path with the one from the API terminal.

```powershell
$batch55Csv = '.pytest_cache/batch55-manual-REPLACE-WITH-PRINTED-ID.csv'
Get-Content -LiteralPath $batch55Csv
.\venv\Scripts\python.exe -c "import sys; from backend.chatbot.tools import get_expenses, set_expense_file; print(set_expense_file(sys.argv[1])); print(get_expenses().to_json(orient='records'))" $batch55Csv
```

The last CSV row contains `None,12.50,NA`. The current data reader reports `Uncategorized` and a null description for that row. Stop the local servers with Ctrl+C when finished.

## 18. Remaining limitations

The accuracy figures describe these Windows-rendered synthetic receipts. Performance describes the measured local CPU and filesystem. Folds, glare, handwriting, camera perspective, external provider availability and LLM behavior remain unmeasured. Load, abrupt crash and multi-worker tests remain outside the verified standalone contract. Further production changes require approval.

## 19. Batch 5.6 corrections and validation

Validated on 10 December 2026 at `b4e2f04` on `feature/roshan-receipt-processing`, five commits ahead of `origin/feature/roshan-receipt-processing` at `54c298b`. The backup branch still points to `54c298b`, and `origin/main` at `e99fca3` remains an ancestor. Nine recovery copies, their verified SHA256 hashes and the original working-tree status are in `.pytest_cache/batch56/recovery`.

- **Tax headings.** `financial_verifier._extract_components` matched the generic `Tax` label at the start of `TAX INVOICE` and parsed `INVOICE` as a monetary value. The resulting warning prevented a calculation. It now skips lines beginning with a tax invoice, receipt or bill heading, including spaced and hyphenated forms, before attempting component recognition. Genuine tax rows still use the existing inline and detached amount rules and report missing, invalid or contradictory evidence.
- **Competing amounts.** `extractor._extract_amount` returned both fields as null before applying its currency result. When the highest-ranked candidates contain differing valid amounts, it now retains a recognized currency only if each candidate independently resolves to the same code and the existing declared currency evidence is compatible. Unqualified symbols, unmarked candidates and conflicting codes still leave currency unresolved. The amount remains blank, the ambiguity warning remains visible, and a known foreign currency sets `foreign_only`.
- **Regressions.** Added seven structured verifier cases, ten extractor cases, two API cases, and two Edge cases. The API and UI tests cover INR and CHF, manual amount entry, rejection of missing or zero amounts, and explicit INR confirmation. The full suite also exercises foreign-currency safeguards, review and conversion signatures, simulated rates, advisory mismatch confirmation, 20 simultaneous saves to an isolated CSV and the existing analysis and chatbot readers.

### CSV reader issue for the analysis and chatbot owners

`backend/analysis/processor.py::load_csv` calls `pd.read_csv(file)` with its default NA tokens. `backend/chatbot/tools.py::set_expense_file` calls that loader and `clean_category`, which substitutes `Uncategorized` for the resulting missing category. `get_expenses` exposes the cached DataFrame. The CSV writer preserves the literal values and the four-column format.

From the repository root, reproduce with an isolated CSV.

```powershell
$readerCsv = Join-Path '.pytest_cache' ('batch56-reader-' + [guid]::NewGuid().ToString('N') + '.csv')
@'
Date,Category,Amount,Description
2025-01-16,None,12.50,NA
'@ | Set-Content -LiteralPath $readerCsv -Encoding ascii
Get-Content -LiteralPath $readerCsv
.\venv\Scripts\python.exe -c "import sys; from backend.analysis.processor import load_csv, clean_category; from backend.chatbot.tools import set_expense_file, get_expenses; p=sys.argv[1]; print(clean_category(load_csv(p))[0].to_json(orient='records')); print(set_expense_file(p)); print(get_expenses().to_json(orient='records'))" $readerCsv
```

Both readers currently return category `Uncategorized`, description `null` and amount `12.5`. The expected category is the string `None` and the expected description is the string `NA`. An isolated probe verified that `pd.read_csv(file, keep_default_na=False, na_values=[""])` followed by the existing cleanup retains these literals, still treats empty cells and blank rows as missing, and still rejects invalid amounts. Coordinate the explicit blank policy and reader tests with both owners.

Repeated confirmation of the same signed review can append another row, as demonstrated by the isolated repeat test. Duplicate receipt handling is deferred to Batch 6. Shared integration still needs an agreed CSV path, router and review UI wiring, dashboard refresh and chatbot cache reload, authenticated ownership and request limits. The current writer lock and signing key are process-local.

### Manual review

Run from the repository root. Keep the local API and Vite in separate PowerShell terminals.

```powershell
$env:RECEIPT_ENABLE_LIVE_RATES = '0'
Remove-Item Env:RUN_RECEIPT_FX_LIVE_SMOKE -ErrorAction SilentlyContinue
$env:EXPENSE_CSV_PATH = Join-Path '.pytest_cache' ('batch56-manual-' + [guid]::NewGuid().ToString('N') + '.csv')
Write-Output $env:EXPENSE_CSV_PATH
.\venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

```powershell
Set-Location 'C:\Users\Roshan\Desktop\ai-personal-finance-assistant\frontend'
$env:RECEIPT_API_TARGET = 'http://127.0.0.1:8000'
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open `http://127.0.0.1:5173`. Upload each of the seven images listed in the comparison below and click **Process Receipt**. The six heading cases should show **Consistent** with the original amount and the listed calculated amount. R22 still requires manual date review. R26 should show **Inconclusive**, original OCR currency INR, a competing-payable warning and a blank **Amount (INR)**. Try confirming it with a blank amount and then with `0.00`. Check that each is rejected and the isolated CSV is absent. For the isolated exercise, enter `525.00`. Confirm that an unchecked INR box prevents saving, then tick it and confirm that exactly one row is written with the manually entered amount.

Use the four images printed by `.\venv\Scripts\python.exe -m tests.receipt_financial_fixtures` for the consistent, mismatch, unknown tax treatment and CHF controls in section 17. Use a separate isolated CSV if repeating the save checks. Developer manual review remains pending.

### Financial scenario recheck

The numbering follows section 7. The structured tests exercise the original printed amounts, warnings and precision. Edge executes the edit and confirmation flows, and the image benchmark exercises the OCR entry point. All 25 scenarios met expectations.

| # | Scenario | Batch 5.6 result and evidence |
| ---: | --- | --- |
| 1 | Tax and discount | Consistent at INR 113.00 in Edge and INR 411.00 on R02. |
| 2 | Incorrect printed payable | R11 reported a mismatch with INR 242.00 calculated, INR 238.50 printed and a −3.50 difference. Edge saved the manually reviewed INR 112.50 for its mismatch fixture. |
| 3 | Tax-inclusive subtotal | Consistent at INR 1200.00 on R03 and EUR 79.90 on R04. |
| 4 | Tax-exclusive subtotal | Consistent at INR 354.00 on R01 and CHF 54.50 on R05. |
| 5 | Multiple GST components | R01 added CGST and SGST of INR 27.00 each. |
| 6 | Matching aggregate and breakdown | R09 calculated INR 236.00. Structured cases counted matching GST and total tax aggregates once. |
| 7 | Conflicting GST amounts | R10 stayed inconclusive with the GST breakdown warning and no calculated total. |
| 8 | Multiple discounts | R13 calculated INR 849.95. Structured cases also counted matching aggregate and itemized discounts once. |
| 9 | Percentage-only discount | R12 stayed inconclusive with a missing monetary discount warning and INR 93.00 payable. |
| 10 | Additional fees and service charges | R06, R07 and R19 were consistent at INR 615.01, USD 58.50 and INR 180.00. |
| 11 | Delivery fee | R08 was consistent at GBP 42.49 after delivery and coupon. |
| 12 | Signed rounding | R06 applied +0.01 and R13 applied −0.05. Structured parentheses and trailing minus cases passed. |
| 13 | Missing subtotal | R15 stayed inconclusive and retained INR 962.40. |
| 14 | Unknown tax treatment | R14 and the Edge fixture stayed inconclusive with the tax-treatment warning. |
| 15 | Contradictory tax inclusion | The structured exclusive subtotal with an inclusive price note stayed inconclusive. |
| 16 | Foreign currency | R05 and Edge verified CHF 54.50 in the original currency. |
| 17 | Converted currency equivalents | R05 and R28 verified CHF 54.50 with the separate EUR and inline INR equivalents excluded from payable selection. |
| 18 | Mixed or ambiguous currencies | R16 stayed inconclusive on the mixed-currency breakdown. R27 kept the ambiguous dollar notation and requested review. |
| 19 | Zero-decimal currency | JPY was consistent at a 1-unit difference and mismatched at 2, with tolerance 1. |
| 20 | Three-decimal currency | KWD was consistent at 0.001 and mismatched at 0.002. BHD used 0.001 tolerance against an integer payable. |
| 21 | Unknown currency precision | Structured unknown and unresolved currencies stayed inconclusive without a tolerance. |
| 22 | Edit original amount | Edge marked the CHF result as describing OCR after the change from 54.50 to 54.51. |
| 23 | Edit original currency | Edge marked the result as describing OCR after CHF changed to EUR. |
| 24 | Edit final INR amount | Edge changed INR 1823.35 to INR 1820.00 and the original CHF verification remained current. |
| 25 | Equivalent formatting | Edge kept verification current for `00113.0000` and `00054.5000`. A genuine original-amount change beyond JavaScript float precision triggered the edit notice. |

The verifier remains advisory. Structured tests compare its payable to the extracted payable, and Edge confirmed that a mismatch permits a valid reviewed INR save.

### Benchmark comparison

The original benchmark runner and scoring rules processed all 30 images with local RapidOCR. The new manifest and all image hashes match Batch 5.5 byte for byte. The original raw results remain in `.pytest_cache/batch55/benchmark`, and the new raw results are in `.pytest_cache/batch56/benchmark`. These scores describe the synthetic dataset.

| Metric | Batch 5.5 | Batch 5.6 |
| --- | ---: | ---: |
| Merchant | 29/29 (100.00%) | 29/29 (100.00%) |
| Date | 27/27 (100.00%) | 27/27 (100.00%) |
| Payable amount | 28/28 (100.00%) | 28/28 (100.00%) |
| Original currency | 27/28 (96.43%) | 28/28 (100.00%) |
| Category | 30/30 (100.00%) | 30/30 (100.00%) |
| Complete extraction | 23/23 (100.00%) | 23/23 (100.00%) |
| Appropriate abstention or review | 8/8 (100.00%) | 8/8 (100.00%) |
| Financial status | 24/30 (80.00%) | 30/30 (100.00%) |
| Incorrect populated field or unqualified guess | 0/150 (0.00%) | 0/150 (0.00%) |
| Missing field with known ground truth | 1/142 (0.70%) | 0/142 (0.00%) |

All six heading cases previously returned inconclusive with a null calculated amount and a spurious invalid-tax warning. Their OCR payable values matched the printed amounts in both batches. The corrected results have zero difference, 0.01 tolerance and no financial warnings. R10, R14, R21 and R25 remain appropriately inconclusive with the spurious warning removed.

The image paths below are relative to the repository root.

| Original image | Expected and reported OCR payable | Expected status | Batch 5.5 | Batch 5.6 |
| --- | ---: | --- | --- | --- |
| `.pytest_cache/batch55/benchmark/images/R02.png` | INR 411.00 | Consistent | Inconclusive | Consistent, calculated INR 411.00, tax-exclusive |
| `.pytest_cache/batch55/benchmark/images/R04.png` | EUR 79.90 | Consistent | Inconclusive | Consistent, calculated EUR 79.90, tax-inclusive |
| `.pytest_cache/batch55/benchmark/images/R07.png` | USD 58.50 | Consistent | Inconclusive | Consistent, calculated USD 58.50, tax-exclusive |
| `.pytest_cache/batch55/benchmark/images/R17.png` | USD 19.25 | Consistent | Inconclusive | Consistent, calculated USD 19.25, tax-exempt |
| `.pytest_cache/batch55/benchmark/images/R22.png` | INR 200.00 | Consistent | Inconclusive | Consistent, calculated INR 200.00, tax-inclusive |
| `.pytest_cache/batch55/benchmark/images/R29.png` | INR 117.80 | Consistent | Inconclusive | Consistent, calculated INR 117.80, tax-inclusive |
| `.pytest_cache/batch55/benchmark/images/R26.png` | Unresolved | Inconclusive | Inconclusive, currency unresolved | Inconclusive, INR recognized, manual amount required |

R26 prints INR 490.00 and INR 590.00. The original ground truth already scores INR as known and the amount as unavailable. The corrected output matches both expectations using the existing scoring rules.

### Automated checks and coverage

| Check | Batch 5.6 result |
| --- | --- |
| Complete Python with coverage | 465 passed, 0 failed, 1 skipped in 57.62 s. The skip was the opt-in live Frankfurter test. |
| Real OCR | Engine and API smoke tests passed. The service evaluation passed on all five original synthetic OCR fixtures. A separate real-image API run on R02 and R26 passed, including four rejected R26 confirmation attempts and one valid manual save to an isolated CSV. |
| Microsoft Edge Playwright | 16 passed, 0 failed, 0 skipped in 1.5 min. |
| Frontend production build | Vite passed in 2.50 s. |
| Dependency integrity | `pip check` reported no broken requirements. |
| Git whitespace | Checkpoint-to-HEAD, working tree and all three untracked files passed. |

The first sandboxed Edge and Vite commands stopped at `spawn EPERM`. Both passed through the authorized execution mechanism. Reference rates were simulated or mocked and reader tests exercised the data layer without external model calls. Python, browser and benchmark OCR runs executed sequentially. Results, coverage, timing and reader evidence are in `.pytest_cache/batch56`.

Coverage.py 7.18.0 used branch measurement with `--source=backend.receipts` on the full Python run. The changed paths were covered.

| Module | Batch 5.5 lines | Batch 5.6 lines | Batch 5.5 branches | Batch 5.6 branches |
| --- | ---: | ---: | ---: | ---: |
| Receipt module | 1285/1317 (97.57%) | 1290/1322 (97.58%) | 406/434 (93.55%) | 410/438 (93.61%) |
| `extractor.py` | 324/329 (98.48%) | 326/331 (98.49%) | 152/160 (95.00%) | 154/162 (95.06%) |
| `financial_verifier.py` | 186/190 (97.89%) | 189/193 (97.93%) | 83/86 (96.51%) | 85/88 (96.59%) |

Existing uncovered extractor paths include malformed geometry and numeric grouping. Existing verifier gaps include certain standalone subtotal qualifiers, a positive tax with exemption notification and negative calculated payable.

### Performance

The original runner measured three fresh child processes and 24 warm runs, with eight interleaved warm runs each on R02, R18 and R30. Timings are in seconds.

| Measurement | Samples per batch | Batch 5.5 median | Batch 5.6 median | Batch 5.5 P95 | Batch 5.6 P95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Cold first receipt, including initialization | 3 | 4.727 | 6.031 | — | — |
| Cold child process wall | 3 | 8.049 | 12.435 | — | — |
| Cold model initialization | 3 | 1.957 | 2.421 | — | — |
| Warm receipt processing | 24 | 1.435 | 1.786 | 2.287 | 3.043 |
| Warm OCR | 24 | 1.421 | 1.757 | 2.251 | 3.035 |
| Warm extraction and categorization | 24 | 0.000776 | 0.000955 | 0.001262 | 0.002644 |
| Warm financial verification | 24 | 0.000612 | 0.000604 | 0.001286 | 0.001540 |

The corrected run measured an increase of 0.351 s in median warm service time and 0.336 s in median OCR time. The cross-run measurements include local OCR and process-start variation.

A follow-up used the recovery copies of the two original production modules and alternated them with the corrected functions in the same warmed process. Twelve pairs used the exact same three images and stage timing method, with the order balanced across pairs. The baseline and corrected medians were 1.650 s and 1.644 s for total receipt time, 0.743 ms and 0.750 ms for extraction and categorization, and 0.644 ms and 0.606 ms for financial verification. Those paired samples show no meaningful slowdown attributable to the corrections. The sample is too small to establish a speedup. Raw pairs are in `.pytest_cache/batch56/paired-performance.json`.

### Automated reproduction

Run the OCR and browser commands in order from the repository root. Coverage uses the pre-existing isolated Batch 5.5 tool directory.

```powershell
$env:RUN_RECEIPT_OCR_SMOKE = '1'
$env:RECEIPT_ENABLE_LIVE_RATES = '0'
Remove-Item Env:RUN_RECEIPT_FX_LIVE_SMOKE -ErrorAction SilentlyContinue
$env:RECEIPT_BROWSER_CHANNEL = 'msedge'
$batch56 = Join-Path '.pytest_cache' ('batch56-repro-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $batch56 | Out-Null
$batch56PriorPythonPath = $env:PYTHONPATH
$env:PYTHONPATH = (Resolve-Path '.pytest_cache/batch55/coverage-tool').Path
$env:COVERAGE_FILE = Join-Path (Resolve-Path $batch56).Path 'receipt.coverage'
.\venv\Scripts\python.exe -m coverage run --branch --source=backend.receipts -m pytest -q -rs --basetemp (Join-Path $batch56 'python-tmp')
.\venv\Scripts\python.exe -m coverage report -m
.\venv\Scripts\python.exe -m coverage json --pretty-print -o (Join-Path $batch56 'coverage.json')
$env:PYTHONPATH = $batch56PriorPythonPath
Remove-Item Env:COVERAGE_FILE
Push-Location frontend
npm.cmd test -- --reporter=list
npm.cmd run build
Pop-Location
.\venv\Scripts\python.exe -m pip check
.\venv\Scripts\python.exe -m tests.receipt_batch55_benchmark --output (Join-Path $batch56 'benchmark')
git diff --check HEAD
git ls-files --others --exclude-standard | ForEach-Object {
    $findings = git -c core.autocrlf=false diff --no-index --check -- NUL $_
    if ($findings -or $LASTEXITCODE -gt 1) { throw "Whitespace check failed for $_" }
}
```
