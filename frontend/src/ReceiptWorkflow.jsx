import { useEffect, useId, useRef, useState } from "react";
import { confirmExpense, processImage } from "./receiptApi.js";
import "./receipt.css";

const MAX_FILE_BYTES = 10 * 1024 * 1024;
const ACCEPTED_TYPES = ["image/jpeg", "image/png"];
const CATEGORIES = ["Food", "Travel", "Shopping", "Bills", "Entertainment", "Health", "Uncategorized"];
const AMBIGUOUS_CURRENCIES = ["$", "¥", "RS"];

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

  useEffect(() => {
    const url = URL.createObjectURL(file);
    setPreview({ file, url });
    return () => URL.revokeObjectURL(url);
  }, [file]);

  return preview?.file === file && (
    <figure className="receipt-preview">
      <img src={preview.url} alt="Selected receipt preview" />
      <figcaption>{file.name}</figcaption>
    </figure>
  );
}

function ReceiptReview({ extracted, saving, error, onConfirm }) {
  const heading = useRef(null);
  const categoriesId = useId();
  const ambiguousCurrency = AMBIGUOUS_CURRENCIES.includes(extracted.currency);
  const foreignCurrency = extracted.currency && extracted.currency !== "INR" && !ambiguousCurrency;
  const manualAmount = !extracted.amount || foreignCurrency || ambiguousCurrency;
  const [draft, setDraft] = useState({
    merchant: extracted.merchant ?? "",
    date: extracted.date ?? "",
    amount: manualAmount ? "" : extracted.amount,
    category: extracted.suggested_category ?? "",
  });
  const [inRupees, setInRupees] = useState(false);
  const [amountEdited, setAmountEdited] = useState(false);
  const [validation, setValidation] = useState("");

  useEffect(() => heading.current.focus(), []);

  function edit(event) {
    const { name, value } = event.target;
    setDraft({ ...draft, [name]: value });
    setValidation("");
    setInRupees(false);
    if (name === "amount") setAmountEdited(true);
  }

  function submit(event) {
    event.preventDefault();
    const { merchant, date, amount, category } = draft;
    const value = amount.trim();
    if (!merchant.trim() || !category.trim() || !date || !event.currentTarget.elements.date.validity.valid) {
      setValidation("Enter a merchant, a valid transaction date, and a category.");
    } else if (!/^[0-9]+(?:\.[0-9]+)?$/.test(value) || !/[1-9]/.test(value)) {
      setValidation("Enter a positive amount using digits and a decimal point if needed.");
    } else if (!inRupees) {
      setValidation("Confirm that the reviewed amount is in INR.");
    } else {
      setValidation("");
      onConfirm({
        merchant: merchant.trim(),
        date,
        amount: value,
        category: category.trim(),
        currency: "INR",
        inr_confirmed: inRupees,
        amount_source: amountEdited ? "manual" : "ocr",
        review_token: extracted.review_token,
      });
    }
  }

  return (
    <section className="receipt-card">
      <h2 ref={heading} tabIndex={-1}>Review receipt</h2>
      <p>Check the extracted details and fill in any missing fields before saving.</p>
      {(extracted.currency !== "INR" || extracted.warnings.length > 0) && (
        <ul className="receipt-warnings">
          {foreignCurrency && (
            <li>
              The receipt shows {extracted.currency}{extracted.amount ? ` ${extracted.amount}` : ""}.
              The original amount cannot be saved as INR. Manually enter an INR equivalent if you can verify it.
            </li>
          )}
          {ambiguousCurrency && (
            <li>Verify the original currency and manually enter the amount in INR.</li>
          )}
          {extracted.currency === null && (
            <li>OCR did not establish the payable currency. Verify the amount in INR before confirming.</li>
          )}
          {extracted.warnings.map((warning, index) => <li key={index}>{warning}</li>)}
        </ul>
      )}
      <form onSubmit={submit} noValidate aria-busy={saving}>
        <fieldset disabled={saving}>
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
              Amount (INR)
              <input name="amount" inputMode="decimal" value={draft.amount} onChange={edit} placeholder="0.00" required />
            </label>
            <label>
              Category
              <input name="category" list={categoriesId} value={draft.category} onChange={edit} required />
            </label>
            <datalist id={categoriesId}>
              {CATEGORIES.map((category) => <option key={category} value={category} />)}
            </datalist>
          </div>
          <label className="receipt-checkbox">
            <input type="checkbox" required checked={inRupees} onChange={(event) => {
              setInRupees(event.target.checked);
              setValidation("");
            }} />
            I confirm the amount is in INR
          </label>
          {(validation || error) && <p className="receipt-error" role="alert">{validation || error}</p>}
          <button type="submit">{saving ? "Saving expense…" : "Confirm & Add Expense"}</button>
        </fieldset>
      </form>
    </section>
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

export function ReceiptWorkflow({ apiBaseUrl = "" }) {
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
    if (!file || pendingProcess.current || extracted || expense) return;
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
    if (saveLocked.current) return;
    saveLocked.current = true;
    setError("");
    setStep("saving");
    try {
      const saved = await confirmExpense(apiBaseUrl, reviewed);
      setExpense(saved);
      setExtracted(null);
      setFile(null);
      input.current.value = "";
      setStep("saved");
    } catch (failure) {
      saveLocked.current = false;
      setError(failure.message);
      setStep("review");
    }
  }

  return (
    <div className="receipt-workflow">
      <section className="receipt-card">
        <h2>Upload receipt</h2>
        <p id={uploadHelp}>Choose a JPEG or PNG image up to 10 MiB.</p>
        <label>
          Receipt image
          <input
            ref={input}
            type="file"
            accept="image/jpeg,image/png,.jpg,.jpeg,.png"
            aria-describedby={uploadHelp}
            disabled={saving || Boolean(expense)}
            onChange={(event) => selectImage(event.currentTarget.files[0] ?? null)}
          />
        </label>
        {file && <ReceiptPreview file={file} />}
        <div className="receipt-actions">
          <button type="button" disabled={!file || processing || Boolean(extracted)} onClick={process}>
            {processing ? "Processing receipt…" : "Process Receipt"}
          </button>
          {file && (
            <button type="button" className="receipt-secondary" disabled={saving} onClick={() => selectImage(null)}>
              Clear image
            </button>
          )}
        </div>
        {processing && <p role="status">Reading the receipt image…</p>}
        {!extracted && error && <p className="receipt-error" role="alert">{error}</p>}
      </section>
      {extracted && <ReceiptReview extracted={extracted} saving={saving} error={error} onConfirm={save} />}
      {expense && <SavedReceipt expense={expense} onStartOver={() => {
        selectImage(null);
        requestAnimationFrame(() => input.current?.focus());
      }} />}
    </div>
  );
}
