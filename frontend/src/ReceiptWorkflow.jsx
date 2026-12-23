import { useEffect, useId, useRef, useState } from "react";
import { DropZone } from "./DropZone.jsx";
import { FinancialVerification } from "./FinancialVerification.jsx";
import { Icon } from "./Icon.jsx";
import { Reply } from "./Reply.jsx";
import { confirmExpense, convertReceipt, processImage } from "./receiptApi.js";
import "./receipt.css";

const MAX_FILE_BYTES = 10 * 1024 * 1024;
const ACCEPTED_TYPES = ["image/jpeg", "image/png"];
const CATEGORIES = ["Food", "Travel", "Shopping", "Bills", "Entertainment", "Health", "Uncategorized"];
const AMBIGUOUS_CURRENCIES = ["$", "¥", "RS"];

function isPositiveDecimal(value) {
  return /^[0-9]+(?:\.[0-9]+)?$/.test(value) && /[1-9]/.test(value);
}

function amountForComparison(amount) {
  const text = amount.trim();
  if (!/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(text)) return text;
  const [integer, fraction = ""] = text.split(".");
  const whole = integer.replace(/^0+/, "") || "0";
  const decimals = fraction.replace(/0+$/, "");
  return decimals ? `${whole}.${decimals}` : whole;
}

function fileSize(bytes) {
  return bytes < 1024 * 1024 ? `${Math.ceil(bytes / 1024)} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

const inrFormat = new Intl.NumberFormat("en-IN", {
  style: "currency", currency: "INR", minimumFractionDigits: 2, maximumFractionDigits: 20,
});

function validateImage(file) {
  if (!file.size) return "The selected file is empty. Choose another image.";
  if (file.size > MAX_FILE_BYTES) return "Choose a receipt image that is 10 MiB or smaller.";
  if (file.type ? !ACCEPTED_TYPES.includes(file.type) : !/\.(jpe?g|png)$/i.test(file.name)) {
    return "Choose a JPEG or PNG receipt image.";
  }
  return "";
}

function ReceiptPreview({ file }) {
  const [preview, setPreview] = useState(null);
  const [large, setLarge] = useState(false);

  useEffect(() => {
    const url = URL.createObjectURL(file);
    setPreview({ file, url });
    return () => URL.revokeObjectURL(url);
  }, [file]);

  return preview?.file === file && (
    <figure className={`receipt-preview ${large ? "large" : ""}`}>
      <button type="button" aria-label={large ? "Shrink receipt" : "Enlarge receipt"} onClick={() => setLarge(!large)}>
        <img src={preview.url} alt="Selected receipt preview" />
      </button>
      <figcaption><strong>{file.name}</strong><span>{fileSize(file.size)}</span></figcaption>
    </figure>
  );
}

function ReceiptReview({ extracted, saving, disabled, error, onConfirm, apiBaseUrl }) {
  const heading = useRef(null);
  const categoriesId = useId();
  const conversionHeading = useId();
  const pendingConversion = useRef(null);
  const currencies = extracted.supported_currencies ?? [];
  const ambiguousCurrency = AMBIGUOUS_CURRENCIES.includes(extracted.currency);
  const unresolvedCurrency = !extracted.currency || ambiguousCurrency;
  const extractedOriginalCurrency = unresolvedCurrency ? "" : extracted.currency;
  const canReuseOriginalAsInr = !extracted.foreign_only
    && (!extracted.currency || ["INR", "RS"].includes(extracted.currency));
  const foreignCurrency = !unresolvedCurrency && extracted.currency !== "INR";
  const unsupportedCurrency = foreignCurrency && !currencies.includes(extracted.currency);
  const [draft, setDraft] = useState({
    merchant: extracted.merchant ?? "",
    date: extracted.date ?? "",
    amount: extracted.currency === "INR" ? extracted.amount ?? "" : "",
    category: extracted.suggested_category ?? "",
  });
  const [inRupees, setInRupees] = useState(false);
  const [amountEdited, setAmountEdited] = useState(false);
  const [validation, setValidation] = useState("");
  const [showConversion, setShowConversion] = useState(extracted.currency !== "INR");
  const [originalCurrency, setOriginalCurrency] = useState(extractedOriginalCurrency);
  const [originalAmount, setOriginalAmount] = useState(extracted.amount ?? "");
  const [dateReviewed, setDateReviewed] = useState(!extracted.date_needs_review);
  const [manualRate, setManualRate] = useState("");
  const [requestedManualRate, setRequestedManualRate] = useState(null);
  const [referenceMode, setReferenceMode] = useState(true);
  const [retry, setRetry] = useState(0);
  const [conversion, setConversion] = useState(null);
  const [conversionError, setConversionError] = useState("");
  const [converting, setConverting] = useState(false);
  const sourceAmount = originalAmount.trim();
  const sourceAmountValid = sourceAmount.length <= 64 && isPositiveDecimal(sourceAmount);
  const hasConvertibleCurrency = currencies.includes(originalCurrency) && originalCurrency !== "INR";
  const canConvert = Boolean(hasConvertibleCurrency && dateReviewed
    && /^\d{4}-\d{2}-\d{2}$/.test(draft.date) && sourceAmountValid);
  const amount = conversion?.converted_amount ?? draft.amount;
  const earlierRate = conversion?.effective_date && conversion.effective_date !== draft.date;
  const originalNumericAmount = amountForComparison(extracted.amount ?? "");
  const originalEdited = amountEdited && (
    originalCurrency !== extractedOriginalCurrency
    || amountForComparison(sourceAmount) !== originalNumericAmount
    || (extractedOriginalCurrency === "INR" && amountForComparison(draft.amount) !== originalNumericAmount)
  );

  const verification = extracted.financial_verification;
  const [detailsOpen, setDetailsOpen] = useState(
    !draft.merchant || !draft.date || !draft.amount || !draft.category
    || extracted.currency !== "INR" || extracted.warnings.length > 0 || Boolean(extracted.date_needs_review)
    || Boolean(verification && verification.status !== "consistent"),
  );
  // The scanned lines and the totals check stop applying once the original amount is edited.
  const scanned = verification && !originalEdited ? verification : null;

  useEffect(() => heading.current.focus(), []);

  useEffect(() => {
    if (error) setDetailsOpen(true);
  }, [error]);

  useEffect(() => {
    if (!canConvert || (!requestedManualRate && !(extracted.conversion_enabled && referenceMode))) return;
    const controller = new AbortController();
    pendingConversion.current = controller;
    setConverting(true);
    setInRupees(false);
    const timer = setTimeout(async () => {
      try {
        const result = await convertReceipt(apiBaseUrl, {
          original_currency: originalCurrency,
          original_amount: originalAmount.trim(),
          transaction_date: draft.date,
          review_token: extracted.review_token,
          ...(requestedManualRate && { manual_rate: requestedManualRate }),
        }, controller.signal);
        if (pendingConversion.current === controller) {
          setConversion(result);
          setInRupees(false);
        }
      } catch (failure) {
        if (pendingConversion.current === controller && failure.name !== "AbortError") {
          setConversionError(failure.message);
        }
      } finally {
        if (pendingConversion.current === controller) {
          pendingConversion.current = null;
          setConverting(false);
        }
      }
    }, requestedManualRate ? 0 : 300);
    return () => {
      clearTimeout(timer);
      controller.abort();
      if (pendingConversion.current === controller) pendingConversion.current = null;
    };
  }, [apiBaseUrl, canConvert, draft.date, extracted.conversion_enabled, extracted.review_token,
    originalAmount, originalCurrency, referenceMode, requestedManualRate, retry]);

  function clearConversion() {
    pendingConversion.current?.abort();
    pendingConversion.current = null;
    setConverting(false);
    setConversion(null);
    setConversionError("");
    setRequestedManualRate(null);
    setInRupees(false);
  }

  function edit(event) {
    const { name, value } = event.target;
    setDraft({ ...draft, [name]: value });
    setValidation("");
    setInRupees(false);
    if (name === "date") {
      clearConversion();
      setDateReviewed(true);
    }
    if (name === "amount") {
      clearConversion();
      setReferenceMode(false);
      setAmountEdited(true);
    }
  }

  function editOriginal(currency, value) {
    clearConversion();
    setOriginalCurrency(currency);
    setOriginalAmount(value);
    setDraft({ ...draft, amount: currency === "INR" && canReuseOriginalAsInr ? value : "" });
    setAmountEdited(true);
    setValidation("");
  }

  function requestRate(rate = null) {
    clearConversion();
    setDraft({ ...draft, amount: "" });
    setValidation("");
    setReferenceMode(rate === null);
    setRequestedManualRate(rate);
    setRetry(retry + 1);
  }

  function submit(event) {
    event.preventDefault();
    if (disabled || converting || pendingConversion.current) return;
    const { merchant, date, category } = draft;
    const value = amount.trim();
    if (!merchant.trim() || !category.trim() || !date || !event.currentTarget.elements.date.validity.valid) {
      setValidation("Enter a merchant, a valid transaction date, and a category.");
      setDetailsOpen(true);
    } else if (!isPositiveDecimal(value)) {
      setValidation("Enter a positive amount using digits and a decimal point if needed.");
      setDetailsOpen(true);
    } else if (!inRupees) {
      setValidation("Confirm that the reviewed amount is in INR.");
    } else {
      setValidation("");
      const reviewed = {
        merchant: merchant.trim(),
        date,
        amount: value,
        category: category.trim(),
        currency: "INR",
        inr_confirmed: inRupees,
        amount_source: amountEdited ? "manual" : "ocr",
        review_token: extracted.review_token,
      };
      if (conversion?.conversion_token) {
        reviewed.amount_source = conversion.rate_source === "manual" ? "manual_rate" : "conversion";
        reviewed.conversion = {
          original_currency: originalCurrency,
          original_amount: sourceAmount,
          conversion_token: conversion.conversion_token,
        };
      } else if (unresolvedCurrency && canReuseOriginalAsInr && originalCurrency === "INR") {
        reviewed.verified_original_currency = "INR";
      }
      onConfirm(reviewed);
    }
  }

  return (
    <>
      <Reply>
        <h2 ref={heading} tabIndex={-1}>Review receipt</h2>
        <p>I read this receipt. Please check it before I add it.</p>
      </Reply>
      {(extracted.currency !== "INR" || extracted.warnings.length > 0) && (
        <ul className="receipt-warnings">
          {foreignCurrency && (
            <li>
              The receipt shows {extracted.currency}{extracted.amount ? ` ${extracted.amount}` : ""}.
              The original amount cannot be saved as INR. Review the converted amount or enter a verified INR equivalent.
            </li>
          )}
          {ambiguousCurrency && (
            <li>Verify and select the original currency before requesting a rate.</li>
          )}
          {extracted.currency === null && (
            <li>OCR did not establish the payable currency. Check the receipt and select its original currency.</li>
          )}
          {extracted.warnings.map((warning, index) => <li key={index}>{warning}</li>)}
        </ul>
      )}
      <form className="receipt-card" onSubmit={submit} noValidate aria-busy={saving || converting}>
        <fieldset disabled={saving || disabled}>
          <div className="receipt-total">
            <div>
              <strong>{draft.merchant.trim() || "Merchant needed"}</strong>
              <span>{draft.date || "Date needed"}</span>
            </div>
            <strong>{isPositiveDecimal(amount.trim()) ? inrFormat.format(amount.trim()) : "Amount needed"}</strong>
          </div>
          {scanned?.components.length > 0 && (
            <dl className="receipt-lines">
              {scanned.components.map(({ label, amount: value, currency }) => (
                <div key={label}><dt>{label}</dt><dd>{currency ? `${currency} ` : ""}{value}</dd></div>
              ))}
            </dl>
          )}
          <div className="receipt-tags">
            {scanned?.status === "consistent" && <span className="good"><Icon name="check" size={12} />Totals match</span>}
            {scanned?.status === "mismatch" && <span className="check">Check totals</span>}
            <span>{draft.category.trim() || "Category needed"}</span>
          </div>
          <details className="receipt-details" open={detailsOpen} onToggle={(event) => setDetailsOpen(event.currentTarget.open)}>
          <summary>Edit details</summary>
          <div className="receipt-fields">
            <label>
              Merchant name
              <input name="merchant" value={draft.merchant} onChange={edit} required />
            </label>
            <label>
              Transaction date
              <input name="date" type="date" max="9999-12-31" value={draft.date} onChange={edit} required />
            </label>
            <label>
              Category
              <input name="category" list={categoriesId} value={draft.category} onChange={edit} required />
            </label>
            <datalist id={categoriesId}>
              {CATEGORIES.map((category) => <option key={category} value={category} />)}
            </datalist>
          </div>
          {!showConversion && (
            <button type="button" className="receipt-secondary receipt-conversion-toggle" onClick={() => setShowConversion(true)}>
              Change receipt currency
            </button>
          )}
          {showConversion && (
            <section className="receipt-conversion" aria-labelledby={conversionHeading}>
              <h3 id={conversionHeading}>Currency conversion</h3>
              <div className="receipt-fields">
                <label>
                  Original currency
                  <select value={originalCurrency} onChange={(event) => editOriginal(event.target.value, originalAmount)}>
                    <option value="">Select currency</option>
                    {unsupportedCurrency && <option value={extracted.currency}>{extracted.currency} (conversion unavailable)</option>}
                    {currencies.map((currency) => <option key={currency} value={currency}>{currency}</option>)}
                  </select>
                </label>
                <label>
                  Original receipt amount
                  <input inputMode="decimal" value={originalAmount} onChange={(event) => editOriginal(originalCurrency, event.target.value)} />
                </label>
              </div>
              {unsupportedCurrency && originalCurrency === extracted.currency && (
                <p>Reference conversion for {extracted.currency} is unavailable. You can enter a verified INR amount.</p>
              )}
              {unresolvedCurrency && originalCurrency === "INR" && !canReuseOriginalAsInr && (
                <p>Select the original foreign currency to convert it, or enter a verified INR equivalent.</p>
              )}
              {hasConvertibleCurrency && (
                <>
                  {!sourceAmountValid && <p>Enter a positive original amount using digits and an optional decimal point.</p>}
                  {!draft.date && <p>Enter the transaction date to request a rate.</p>}
                  {draft.date && !dateReviewed && (
                    <div className="receipt-actions">
                      <button type="button" className="receipt-secondary" onClick={() => setDateReviewed(true)}>
                        Use this transaction date
                      </button>
                    </div>
                  )}
                  {extracted.conversion_enabled ? (
                    <div className="receipt-actions">
                      <button type="button" className="receipt-secondary" disabled={!canConvert || converting} onClick={() => requestRate()}>
                        {conversionError ? "Retry reference rate" : "Get reference rate"}
                      </button>
                    </div>
                  ) : <p>Automatic reference rates are disabled.</p>}
                  {converting && <p role="status">Converting to INR…</p>}
                  {conversionError && <p role="alert" className="receipt-error">{conversionError}</p>}
                  {conversion && (
                    <dl className="receipt-rate" aria-live="polite">
                      <dt>Exchange rate</dt>
                      <dd>1 {conversion.original_currency} = {conversion.exchange_rate} INR</dd>
                      <dt>Source</dt>
                      <dd>{conversion.provider}</dd>
                      {conversion.effective_date && <><dt>Effective date</dt><dd>{conversion.effective_date}</dd></>}
                    </dl>
                  )}
                  {conversion?.warnings.length > 0 && (
                    <ul className="receipt-warnings">
                      {conversion.warnings.map((warning) => <li key={warning}>{warning}</li>)}
                    </ul>
                  )}
                  <details className="receipt-manual-rate">
                    <summary>Enter a manual exchange rate</summary>
                    <label>
                      Manual rate (INR per unit)
                      <input inputMode="decimal" value={manualRate} onChange={(event) => {
                        clearConversion();
                        setReferenceMode(false);
                        setManualRate(event.target.value);
                      }} />
                    </label>
                    <button type="button" className="receipt-secondary"
                      disabled={!canConvert || converting || manualRate.trim().length > 64 || !isPositiveDecimal(manualRate.trim())}
                      onClick={() => requestRate(manualRate.trim())}>Apply manual rate</button>
                  </details>
                </>
              )}
            </section>
          )}
          <label className="receipt-final-amount">
            Amount (INR)
            <input name="amount" inputMode="decimal" value={amount} onChange={edit} placeholder="0.00" required />
          </label>
          <FinancialVerification result={verification} originalEdited={originalEdited} />
          </details>
          <label className="receipt-checkbox">
            <input type="checkbox" required checked={inRupees} onChange={(event) => {
              setInRupees(event.target.checked);
              setValidation("");
            }} />
            I confirm the amount is in INR
            {earlierRate ? " and I reviewed the effective rate date" : ""}
          </label>
          {(validation || error) && <p className="receipt-error" role="alert">{validation || error}</p>}
          <button type="submit" disabled={converting}>{saving ? "Saving expense…" : "Confirm & Add Expense"}</button>
        </fieldset>
      </form>
    </>
  );
}

function SavedReceipt({ expense, onStartOver }) {
  const heading = useRef(null);
  useEffect(() => heading.current.focus(), []);

  return (
    <section className="receipt-card receipt-success">
      <h2 ref={heading} tabIndex={-1}>Expense added</h2>
      <p role="status">{expense.merchant} · INR {expense.amount} · {expense.category}</p>
      <button type="button" onClick={onStartOver}>Start a new receipt</button>
    </section>
  );
}

export function ReceiptWorkflow({ apiBaseUrl = "", disabled = false, onSavingChange, onReviewChange, onSaved, onSaveUncertain }) {
  const input = useRef(null);
  const uploadHelp = useId();
  const pendingProcess = useRef(null);
  const saveLocked = useRef(false);
  const [file, setFile] = useState(null);
  const [extracted, setExtracted] = useState(null);
  const [expense, setExpense] = useState(null);
  const [step, setStep] = useState("upload");
  const [error, setError] = useState("");
  const processing = step === "processing";
  const saving = step === "saving";

  useEffect(() => () => pendingProcess.current?.abort(), []);
  useEffect(() => onReviewChange?.(Boolean(extracted)), [extracted, onReviewChange]);

  function selectImage(nextFile) {
    pendingProcess.current?.abort();
    pendingProcess.current = null;
    saveLocked.current = false;
    const validation = nextFile ? validateImage(nextFile) : "";
    if (!nextFile || validation) input.current.value = "";
    setFile(validation ? null : nextFile);
    setExtracted(null);
    setExpense(null);
    setError(validation);
    setStep("upload");
  }

  async function process() {
    if (disabled || !file || pendingProcess.current || extracted || expense) return;
    const request = new AbortController();
    pendingProcess.current = request;
    setError("");
    setStep("processing");
    try {
      const result = await processImage(apiBaseUrl, file, request.signal);
      if (pendingProcess.current !== request) return;
      setExtracted(result);
      setStep("review");
    } catch (failure) {
      if (pendingProcess.current !== request) return;
      setError(failure.message);
      setStep("upload");
    } finally {
      if (pendingProcess.current === request) pendingProcess.current = null;
    }
  }

  async function save(reviewed) {
    if (disabled || saveLocked.current) return;
    saveLocked.current = true;
    setError("");
    setStep("saving");
    onSavingChange?.(true);
    let saved;
    try {
      saved = await confirmExpense(apiBaseUrl, reviewed);
    } catch (failure) {
      saveLocked.current = false;
      setError(failure.message);
      if (!failure.code || failure.code === "dataset_changed") onSaveUncertain?.(failure.code);
      if (failure.code === "dataset_changed") {
        setExtracted(null);
        setStep("upload");
      } else {
        setStep("review");
      }
      return;
    } finally {
      onSavingChange?.(false);
    }
    setExpense(saved);
    setExtracted(null);
    setFile(null);
    input.current.value = "";
    setStep("saved");
    onSaved?.(saved);
  }

  return (
    <div className="receipt-workflow">
      <Reply>
        <p id={uploadHelp}>Add a photo of your receipt (JPEG or PNG, up to 10 MiB). You check the details before anything is saved.</p>
      </Reply>
      {file && <ReceiptPreview file={file} />}
      <DropZone className={file ? "receipt-actions" : "prompt"} hidden={Boolean(expense)}
        disabled={disabled || saving || Boolean(file)} onFile={selectImage}>
        {!file && (
          <>
            <span className="badge"><Icon name="upload" size={20} /></span>
            <h2>Upload your receipt</h2>
            <p>Drag a photo here or choose one.</p>
          </>
        )}
        <label className={`receipt-file ${file ? "" : "primary"}`}>
          {file ? <span>Replace<span className="visually-hidden"> receipt image</span></span> : "Choose receipt image"}
          <input
            ref={input}
            type="file"
            accept="image/jpeg,image/png,.jpg,.jpeg,.png"
            aria-describedby={uploadHelp}
            disabled={disabled || saving || Boolean(expense)}
            onChange={(event) => selectImage(event.currentTarget.files[0] ?? null)}
          />
        </label>
        {!extracted && (
          <button type="button" disabled={disabled || !file || processing} onClick={process}>
            {processing ? "Processing receipt…" : "Process Receipt"}
          </button>
        )}
        {file && (
          <button type="button" className="receipt-secondary" disabled={disabled || saving} onClick={() => selectImage(null)}>
            Clear image
          </button>
        )}
      </DropZone>
      {processing && <Reply><p role="status">Reading the receipt image…</p></Reply>}
      {!extracted && error && <p className="receipt-error" role="alert">{error}</p>}
      {extracted && <ReceiptReview extracted={extracted} saving={saving} disabled={disabled} error={error} onConfirm={save} apiBaseUrl={apiBaseUrl} />}
      {expense && <SavedReceipt expense={expense} onStartOver={() => {
        selectImage(null);
        requestAnimationFrame(() => input.current?.focus());
      }} />}
    </div>
  );
}
