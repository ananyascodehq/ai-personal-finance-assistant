const ERROR_MESSAGES = {
  invalid_upload: "Choose one receipt image and try again.",
  invalid_image: "Choose a readable, non-empty JPEG or PNG image.",
  upload_too_large: "Choose a receipt image that is 10 MiB or smaller.",
  image_too_large: "The image exceeds the pixel limit. Resize it and try again.",
  upload_failed: "The upload could not be read. Try again.",
  receipt_processing_busy: "Receipt processing is busy. Try again shortly.",
  ocr_failed: "Receipt text recognition failed. Try again or choose another image.",
  processing_failed: "The receipt could not be processed. Try again.",
  invalid_confirmation: "Check the reviewed fields and make sure the amount is in INR and uses a supported decimal value.",
  invalid_review: "Choose the image again and process the receipt before confirming.",
  dataset_changed: "The active expense dataset changed. Process the receipt again before saving.",
  review_expired: "This receipt review expired. Check whether the expense was saved before processing it again.",
  confirmation_conflict: "This receipt review was already saved with different details.",
  confirmation_busy: "Receipt confirmation is at capacity. Try again later.",
  receipt_request_too_large: "The reviewed receipt request is too large.",
  manual_inr_required: "Enter a verified INR amount manually. A foreign amount cannot be saved directly as INR.",
  original_currency_required: "Select INR only if the original payable amount was in INR. Otherwise enter a verified INR equivalent.",
  receipt_amount_mismatch: "Review the amount again before confirming.",
  invalid_conversion: "Check the original currency, amount, transaction date and any manual rate.",
  invalid_conversion_evidence: "Refresh the conversion or enter the INR amount manually.",
  conversion_expired: "The conversion expired. Refresh the rate or enter the INR amount manually.",
  unsupported_currency: "Choose a supported original currency.",
  invalid_conversion_date: "Choose a transaction date today or earlier.",
  converted_amount_out_of_range: "The converted INR amount is outside the supported expense range.",
  rate_provider_disabled: "Automatic reference rates are disabled. Enter a verified rate or INR amount manually.",
  rate_provider_busy: "Too many rate requests are in progress. Try again.",
  rate_not_found: "No reference rate is available for that currency and date.",
  rate_not_supported: "The provider could not supply a rate for that currency and date.",
  rate_unavailable: "The exchange rate provider is unavailable. Enter a manual rate or try again.",
  rate_timeout: "The exchange rate request timed out.",
  rate_limited: "The exchange rate provider is rate limiting requests. Try again later.",
  invalid_rate_response: "The exchange rate provider returned an invalid response.",
  invalid_expense_csv: "The configured expense file has an incompatible format.",
  storage_failed: "The expense could not be saved. Try again.",
};

const FIELD_GUIDANCE = new Set([
  "Enter a non-empty merchant name using plain text.",
  "Enter a valid transaction date in YYYY-MM-DD format.",
  "Enter a positive supported INR amount as a plain decimal string.",
  "Enter a non-empty category using plain text.",
  "Confirm the amount is in INR. Other currencies are unsupported.",
  "Explicitly confirm that the reviewed amount is in INR.",
  "Choose a supported three-letter currency code.",
  "Enter a positive original amount as a plain decimal string.",
  "Enter a positive exchange rate as a plain decimal string.",
]);

async function post(baseUrl, endpoint, options, successStatus, fallback) {
  let response;
  try {
    response = await fetch(`${baseUrl.replace(/\/$/, "")}/api/receipts/${endpoint}`, {
      method: "POST",
      ...options,
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error("Could not reach the receipt service. Check your connection and try again.");
  }

  const body = await response.json().catch(() => null);
  if (response.status !== successStatus || !body) {
    const { code, message } = body?.detail ?? {};
    if (response.status === 422 && (code === "invalid_confirmation" || code === "invalid_conversion")
      && FIELD_GUIDANCE.has(message)) {
      const error = new Error(message);
      error.code = code;
      throw error;
    }
    const error = new Error(Object.hasOwn(ERROR_MESSAGES, code) ? ERROR_MESSAGES[code] : fallback);
    error.code = code;
    throw error;
  }
  return body;
}

export function processImage(baseUrl, file, signal) {
  const body = new FormData();
  body.append("image", file);
  return post(baseUrl, "process", { body, signal }, 200, "The receipt could not be processed. Try again.");
}

export function convertReceipt(baseUrl, original, signal) {
  return post(
    baseUrl,
    "convert",
    { headers: { "Content-Type": "application/json" }, body: JSON.stringify(original), signal },
    200,
    "The receipt amount could not be converted.",
  );
}

export function confirmExpense(baseUrl, reviewed) {
  return post(
    baseUrl,
    "confirm",
    {
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(reviewed),
    },
    201,
    "The receipt service could not confirm the save.",
  );
}
