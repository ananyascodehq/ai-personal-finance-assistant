const ERROR_MESSAGES = {
  invalid_upload: "Choose one receipt image and try again.",
  invalid_image: "Choose a readable, non-empty JPEG or PNG image.",
  upload_too_large: "Choose a receipt image that is 10 MiB or smaller.",
  image_too_large: "The image exceeds the pixel limit. Resize it and try again.",
  upload_failed: "The upload could not be read. Try again.",
  ocr_failed: "Receipt text recognition failed. Try again or choose another image.",
  processing_failed: "The receipt could not be processed. Try again.",
  invalid_confirmation: "Check the reviewed fields and make sure the amount is in INR and uses a supported decimal value.",
  invalid_review: "Choose the image again and process the receipt before confirming.",
  manual_inr_required: "Enter a verified INR amount manually. A foreign amount cannot be saved directly as INR.",
  receipt_amount_mismatch: "Review the amount again before confirming.",
  invalid_expense_csv: "The configured expense file has an incompatible format.",
  storage_failed: "The expense could not be saved. Try again.",
};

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
    const code = body?.detail?.code;
    throw new Error(Object.hasOwn(ERROR_MESSAGES, code) ? ERROR_MESSAGES[code] : fallback);
  }
  return body;
}

export function processImage(baseUrl, file, signal) {
  const body = new FormData();
  body.append("image", file);
  return post(baseUrl, "process", { body, signal }, 200, "The receipt could not be processed. Try again.");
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
