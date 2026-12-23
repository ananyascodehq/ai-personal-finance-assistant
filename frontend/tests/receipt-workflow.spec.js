import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const grocery = fileURLToPath(new URL("../../data/test_receipts/grocery.png", import.meta.url));
const fuel = fileURLToPath(new URL("../../data/test_receipts/fuel.jpg", import.meta.url));
const processRoute = "**/api/receipts/process";
const confirmRoute = "**/api/receipts/confirm";
const convertRoute = "**/api/receipts/convert";
const extraction = {
  merchant: "Alder Kite Market",
  date: "2026-12-05",
  amount: "950.00",
  currency: "INR",
  suggested_category: "Food",
  warnings: [],
  review_token: "synthetic-review-token",
  supported_currencies: ["INR", "USD", "EUR", "CHF", "CAD"],
  conversion_enabled: false,
  date_needs_review: false,
};

async function openReceipt(page) {
  await page.goto("/");
  await page.getByRole("button", { name: "Receipts", exact: true }).click();
}

test("validates file selection, previews JPEG and PNG, and revokes replaced or cleared URLs", async ({ page }) => {
  await page.addInitScript(() => {
    const revoke = URL.revokeObjectURL;
    window.revokedReceiptUrls = [];
    URL.revokeObjectURL = (url) => {
      window.revokedReceiptUrls.push(url);
      revoke.call(URL, url);
    };
  });
  await openReceipt(page);
  const input = page.getByLabel("Receipt image");
  const process = page.getByRole("button", { name: "Process Receipt" });
  const preview = page.getByAltText("Selected receipt preview");
  await expect(process).toBeDisabled();

  await input.setInputFiles({ name: "synthetic.gif", mimeType: "image/gif", buffer: Buffer.from("gif") });
  await expect(page.getByRole("alert")).toHaveText("Choose a JPEG or PNG receipt image.");
  await input.setInputFiles({ name: "empty.png", mimeType: "image/png", buffer: Buffer.alloc(0) });
  await expect(page.getByRole("alert")).toContainText("empty");
  await input.setInputFiles({ name: "large.png", mimeType: "image/png", buffer: Buffer.alloc(10 * 1024 * 1024 + 1) });
  await expect(page.getByRole("alert")).toContainText("10 MiB");
  await expect(process).toBeDisabled();

  await input.setInputFiles(grocery);
  await expect(preview).toBeVisible();
  await expect.poll(() => preview.evaluate((img) => img.naturalWidth)).toBeGreaterThan(0);
  const firstUrl = await preview.getAttribute("src");
  await input.setInputFiles(fuel);
  await expect(preview).not.toHaveAttribute("src", firstUrl);
  await expect.poll(() => preview.evaluate((img) => img.naturalWidth)).toBeGreaterThan(0);
  const secondUrl = await preview.getAttribute("src");
  await expect(process).toBeEnabled();
  await page.getByRole("button", { name: "Clear image" }).click();
  await expect(preview).toHaveCount(0);
  await expect(process).toBeDisabled();
  await expect.poll(() => page.evaluate(() => window.revokedReceiptUrls)).toEqual([firstUrl, secondUrl]);
});

test("prevents repeated processing and ignores the response for a replaced receipt", async ({ page }) => {
  let releaseFirst;
  const firstResponse = new Promise((resolve) => { releaseFirst = resolve; });
  let requests = 0;
  await page.route(processRoute, async (route) => {
    requests++;
    if (requests === 1) {
      await firstResponse;
      await route.fulfill({ json: extraction }).catch(() => {});
    } else {
      await route.fulfill({ json: { ...extraction, merchant: "Juniper Arc Fuel" } });
    }
  });
  await openReceipt(page);

  const input = page.getByLabel("Receipt image");
  await input.setInputFiles(grocery);
  await page.getByRole("button", { name: "Process Receipt" }).click();
  await expect(page.getByRole("button", { name: "Processing receipt…" })).toBeDisabled();
  await expect(page.locator(".receipt-workflow").getByRole("status")).toContainText("Reading the receipt image");
  await expect.poll(() => requests).toBe(1);

  await input.setInputFiles(fuel);
  await page.getByRole("button", { name: "Process Receipt" }).click();
  await expect(page.getByLabel("Merchant name")).toHaveValue("Juniper Arc Fuel");
  releaseFirst();
  await expect(page.getByLabel("Merchant name")).toHaveValue("Juniper Arc Fuel");
  expect(requests).toBe(2);
});

test("shows friendly upload and network errors and can retry processing", async ({ page }) => {
  const cases = [
    [400, "invalid_image", "readable, non-empty JPEG or PNG"],
    [413, "upload_too_large", "10 MiB or smaller"],
    [413, "image_too_large", "pixel limit"],
    [503, "ocr_failed", "text recognition failed"],
    [null, null, "Could not reach the receipt service"],
  ];
  let attempt = 0;
  await page.route(processRoute, async (route) => {
    const next = cases[attempt++];
    if (!next) return route.fulfill({ json: extraction });
    const [status, code] = next;
    if (!status) return route.abort("failed");
    return route.fulfill({ status, json: { detail: { code, message: "Internal private trace" } } });
  });
  await openReceipt(page);
  await page.getByLabel("Receipt image").setInputFiles(grocery);
  for (const [, , message] of cases) {
    await page.getByRole("button", { name: "Process Receipt" }).click();
    await expect(page.getByRole("alert")).toContainText(message);
    await expect(page.getByText("Internal private trace")).toHaveCount(0);
  }
  await page.getByRole("button", { name: "Process Receipt" }).click();
  await expect(page.getByRole("heading", { name: "Review receipt" })).toBeVisible();
});

test("reviews missing and foreign-currency fields, handles a storage failure, and locks a successful save", async ({ page }) => {
  await page.route(processRoute, (route) => route.fulfill({
    json: {
      ...extraction, merchant: null, date: null, amount: "54.50", currency: "CHF",
      warnings: ["Merchant name is missing.", "The receipt shows another currency or equivalent."],
    },
  }));
  const submitted = [];
  let releaseSecond;
  const secondResponse = new Promise((resolve) => { releaseSecond = resolve; });
  await page.route(confirmRoute, async (route) => {
    const body = route.request().postDataJSON();
    submitted.push(body);
    if (submitted.length === 1) {
      await route.fulfill({ status: 503, json: { detail: { code: "storage_failed", message: "Private path" } } });
    } else {
      await secondResponse;
      await route.fulfill({ status: 201, json: body });
    }
  });
  await openReceipt(page);
  await page.getByLabel("Receipt image").setInputFiles(grocery);
  await page.getByRole("button", { name: "Process Receipt" }).click();
  await expect(page.getByText("Merchant name is missing.")).toBeVisible();
  await expect(page.getByLabel("Merchant name")).toBeVisible();
  await expect(page.getByText(/The receipt shows CHF 54.50/)).toBeVisible();
  await expect(page.getByText(/original amount cannot be saved as INR/)).toBeVisible();
  await expect(page.getByLabel("Amount (INR)")).toHaveValue("");
  const inr = page.getByLabel("I confirm the amount is in INR");
  await expect(inr).not.toBeChecked();
  const confirm = page.getByRole("button", { name: "Confirm & Add Expense" });
  await confirm.click();
  await expect(page.getByRole("alert")).toContainText("valid transaction date");
  await page.getByLabel("Merchant name").fill('Café "Alder", 東京');
  await page.getByLabel("Transaction date").fill("2026-12-05");
  await page.getByLabel("Category").fill("House Supplies");
  await page.getByLabel("Amount (INR)").fill("0.00");
  await confirm.click();
  await expect(page.getByRole("alert")).toContainText("positive amount");
  await page.getByLabel("Amount (INR)").fill("950.0100");
  await confirm.click();
  await expect(page.getByRole("alert")).toContainText("Confirm that the reviewed amount is in INR");
  expect(submitted).toHaveLength(0);

  for (const [label, value] of [
    ["Merchant name", 'Café "Alder", 東京'],
    ["Transaction date", "2026-12-06"],
    ["Category", "Travel"],
    ["Amount (INR)", "950.0200"],
  ]) {
    await inr.check();
    const field = page.getByLabel(label);
    const prior = await field.inputValue();
    await field.fill(label === "Merchant name" ? "Alder" : value);
    await expect(inr).not.toBeChecked();
    await field.fill(prior);
  }
  await inr.check();
  await confirm.click();
  await expect(page.getByRole("alert")).toContainText("could not be saved");
  await expect(page.getByRole("heading", { name: "Expense added" })).toHaveCount(0);
  await expect(page.getByLabel("Amount (INR)")).toHaveValue("950.0100");
  await confirm.click();
  await expect(page.getByRole("button", { name: "Saving expense…" })).toBeDisabled();
  await expect(page.getByLabel("Receipt image")).toBeDisabled();
  await page.locator(".receipt-workflow form").evaluate((form) => form.requestSubmit());
  await expect.poll(() => submitted.length).toBe(2);
  expect(submitted[1]).toEqual({
    merchant: 'Café "Alder", 東京',
    date: "2026-12-05",
    category: "House Supplies",
    amount: "950.0100",
    currency: "INR",
    inr_confirmed: true,
    amount_source: "manual",
    review_token: extraction.review_token,
  });
  releaseSecond();
  await expect(page.getByRole("heading", { name: "Expense added" })).toBeVisible();
  await expect(page.locator(".receipt-workflow").getByRole("status")).toContainText("INR 950.0100");
  await expect(confirm).toHaveCount(0);
  await page.getByRole("button", { name: "Start a new receipt" }).click();
  await expect(page.getByLabel("Receipt image")).toBeEnabled();
  await expect(page.getByRole("button", { name: "Process Receipt" })).toBeDisabled();
});

test("uses real OCR and retries a lost confirmation response without saving twice", async ({ page }, testInfo) => {
  const expenseCsvPath = testInfo.config.metadata.expenseCsvPath;
  const checkCsvAbsent = () => expect(readFile(expenseCsvPath)).rejects.toMatchObject({ code: "ENOENT" });
  const image = page.getByLabel("Receipt image");
  const process = page.getByRole("button", { name: "Process Receipt" });
  const merchant = page.getByLabel("Merchant name");
  const inr = page.getByLabel("I confirm the amount is in INR");
  const clear = page.getByRole("button", { name: "Clear image" });
  await page.setViewportSize({ width: 390, height: 844 });
  await openReceipt(page);
  await image.setInputFiles(fuel);
  await checkCsvAbsent();
  await process.click();
  await expect(merchant).toHaveValue(/Juniper Arc Fuel/i);
  await inr.check();
  await checkCsvAbsent();
  await clear.click();
  await expect(merchant).toHaveCount(0);
  await checkCsvAbsent();

  await image.setInputFiles(grocery);
  await expect(page.getByAltText("Selected receipt preview")).toBeVisible();
  await process.click();
  await expect(merchant).toHaveValue(/Alder Kite Market/i);
  await expect(inr).not.toBeChecked();
  await expect(page.getByText(/OCR did not establish the payable currency/)).toBeVisible();
  await expect(page.getByLabel("Transaction date")).toHaveValue("2026-12-05");
  await expect(page.getByLabel("Original currency")).toHaveValue("");
  await expect(page.getByLabel("Original receipt amount")).toHaveValue("950.00");
  const amount = page.getByLabel("Amount (INR)");
  await expect(amount).toHaveValue("");
  await inr.check();
  await page.getByRole("button", { name: "Confirm & Add Expense" }).click();
  await expect(page.getByRole("alert")).toContainText("Enter a positive amount");
  await checkCsvAbsent();
  await page.getByLabel("Original currency").selectOption("INR");
  await expect(amount).toHaveValue("950.00");
  await expect(inr).not.toBeChecked();
  await expect(page.getByLabel("Category")).toHaveValue("Food");
  await merchant.fill("Alder Kite Market Reviewed");
  await page.getByLabel("Category").fill("House Supplies");
  await inr.check();
  const expectedCsv = "Date,Category,Amount,Description\r\n2026-12-05,House Supplies,950.00,Alder Kite Market Reviewed\r\n";
  const attempts = [];
  const statuses = [];
  await page.route(confirmRoute, async (route) => {
    attempts.push(route.request().postDataJSON());
    const response = await route.fetch();
    statuses.push(response.status());
    if (attempts.length === 1) await route.abort();
    else await route.fulfill({ response });
  });
  const confirm = page.getByRole("button", { name: "Confirm & Add Expense" });
  await confirm.click();
  await expect(page.getByRole("alert")).toContainText("Could not reach the receipt service");
  expect(await readFile(expenseCsvPath, "utf8")).toBe(expectedCsv);
  await confirm.click();
  await expect(page.getByRole("heading", { name: "Expense added" })).toBeVisible();
  expect(statuses).toEqual([201, 201]);
  expect(attempts).toHaveLength(2);
  expect(attempts[1]).toEqual(attempts[0]);
  await expect(page.locator(".receipt-workflow").getByRole("status")).toContainText("INR 950.00 · House Supplies");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  expect(await readFile(expenseCsvPath, "utf8")).toBe(expectedCsv);

  await page.getByRole("button", { name: "Start a new receipt" }).click();
  await image.setInputFiles(fuel);
  await process.click();
  await expect(merchant).toHaveValue(/Juniper Arc Fuel/i);
  await inr.check();
  await image.setInputFiles(grocery);
  await expect(merchant).toHaveCount(0);
  await process.click();
  await expect(merchant).toHaveValue(/Alder Kite Market/i);
  await expect(inr).not.toBeChecked();
  expect(await readFile(expenseCsvPath, "utf8")).toBe(expectedCsv);
});

test("shows only allowed field guidance from failed confirmation replies", async ({ page }) => {
  await page.route(processRoute, (route) => route.fulfill({ json: extraction }));
  let attempts = 0;
  await page.route(confirmRoute, (route) => route.fulfill({
    status: 422,
    json: { detail: {
      code: "invalid_confirmation",
      message: ++attempts === 1 ? "Enter a non-empty merchant name using plain text." : "Internal private detail",
    } },
  }));
  await openReceipt(page);
  await page.getByLabel("Receipt image").setInputFiles(grocery);
  await page.getByRole("button", { name: "Process Receipt" }).click();
  await page.getByLabel("I confirm the amount is in INR").check();
  const confirm = page.getByRole("button", { name: "Confirm & Add Expense" });
  await confirm.click();
  await expect(page.getByRole("alert")).toContainText("Enter a non-empty merchant name using plain text.");
  await expect(page.locator(".app-notice")).toHaveCount(0);
  await confirm.click();
  await expect(page.getByRole("alert")).toContainText("Check the reviewed fields");
  await expect(page.getByText("Internal private detail")).toHaveCount(0);
});

test("keeps an explicit INR receipt simple even when reference rates are available", async ({ page }) => {
  const requests = [];
  page.on("request", (request) => {
    if (request.url().endsWith("/api/receipts/convert")) requests.push(request.url());
  });
  await page.route(processRoute, (route) => route.fulfill({ json: { ...extraction, conversion_enabled: true } }));
  await openReceipt(page);
  await page.getByLabel("Receipt image").setInputFiles(grocery);
  await page.getByRole("button", { name: "Process Receipt" }).click();
  await expect(page.getByLabel("Amount (INR)")).toHaveValue("950.00");
  await expect(page.getByRole("heading", { name: "Currency conversion" })).toHaveCount(0);
  await expect(page.locator(".receipt-workflow form")).toHaveAttribute("aria-busy", "false");
  await page.getByLabel("I confirm the amount is in INR").check();
  expect(requests).toEqual([]);
});

for (const currency of ["INR", "CHF"]) {
  test(`requires manual amount review when ${currency} is known and the payable is unresolved`, async ({ page }) => {
    const warning = "Final payable amount is ambiguous. Review competing values, separators, or currencies.";
    await page.route(processRoute, (route) => route.fulfill({
      json: {
        ...extraction, amount: null, currency, foreign_only: currency === "CHF",
        conversion_enabled: true, warnings: [warning],
      },
    }));
    const submissions = [];
    await page.route(confirmRoute, (route) => {
      const body = route.request().postDataJSON();
      submissions.push(body);
      return route.fulfill({ status: 201, json: body });
    });

    await openReceipt(page);
    await page.getByLabel("Receipt image").setInputFiles(grocery);
    await page.getByRole("button", { name: "Process Receipt" }).click();
    await expect(page.getByText(warning)).toBeVisible();
    if (currency === "INR") {
      await expect(page.getByRole("heading", { name: "Currency conversion" })).toHaveCount(0);
      await page.getByRole("button", { name: "Change receipt currency" }).click();
    } else {
      await expect(page.getByText(/The receipt shows CHF/)).toBeVisible();
      await expect(page.getByRole("button", { name: "Get reference rate" })).toBeDisabled();
    }
    await expect(page.getByLabel("Original currency")).toHaveValue(currency);
    await expect(page.getByLabel("Original receipt amount")).toHaveValue("");
    const amount = page.getByLabel("Amount (INR)");
    const inr = page.getByLabel("I confirm the amount is in INR");
    const confirm = page.getByRole("button", { name: "Confirm & Add Expense" });
    await expect(amount).toHaveValue("");
    for (const invalid of ["", "0.00"]) {
      await amount.fill(invalid);
      await inr.check();
      await confirm.click();
      await expect(page.getByRole("alert")).toContainText("Enter a positive amount");
    }
    await amount.fill("525.00");
    await confirm.click();
    await expect(page.getByRole("alert")).toContainText("Confirm that the reviewed amount is in INR");
    expect(submissions).toEqual([]);

    await inr.check();
    await confirm.click();
    await expect(page.getByRole("heading", { name: "Expense added" })).toBeVisible();
    expect(submissions).toEqual([expect.objectContaining({ amount: "525.00", amount_source: "manual" })]);
  });
}

test("automatically converts reviewed foreign fields and discards stale rate responses", async ({ page }) => {
  await page.route(processRoute, (route) => route.fulfill({
    json: {
      ...extraction, currency: "CHF", amount: "54.50", date: "2007-07-29",
      conversion_enabled: true, date_needs_review: true,
    },
  }));
  const requests = [];
  let releaseFirst;
  let firstSettled;
  const firstResponse = new Promise((resolve) => { releaseFirst = resolve; });
  const firstDone = new Promise((resolve) => { firstSettled = resolve; });
  let releaseReplacement;
  let replacementSettled;
  const replacementResponse = new Promise((resolve) => { releaseReplacement = resolve; });
  const replacementDone = new Promise((resolve) => { replacementSettled = resolve; });
  await page.route(convertRoute, async (route) => {
    const body = route.request().postDataJSON();
    requests.push(body);
    const first = requests.length === 1;
    const replacing = body.original_amount === "99.00";
    if (first) await firstResponse;
    if (replacing) await replacementResponse;
    await route.fulfill({ json: {
      original_currency: body.original_currency,
      original_amount: body.original_amount,
      exchange_rate: first ? "31.00" : "55.50",
      provider: "Simulated Frankfurter v2",
      rate_source: "reference",
      effective_date: "2007-07-27",
      converted_amount: first ? "1689.50" : "555.00",
      warnings: ["Reference rates may differ from your bank or card settlement rate."],
      conversion_token: first ? "old-proof" : "current-proof",
    } }).catch((error) => {
      if (!first && !replacing) throw error;
    });
    if (first) firstSettled();
    if (replacing) replacementSettled();
  });
  await openReceipt(page);
  await page.getByLabel("Receipt image").setInputFiles(grocery);
  await page.getByRole("button", { name: "Process Receipt" }).click();
  const reference = page.getByRole("button", { name: "Get reference rate" });
  const acceptDate = page.getByRole("button", { name: "Use this transaction date" });
  await expect(acceptDate).toBeVisible();
  await expect(reference).toBeDisabled();
  await expect(page.getByLabel("Original currency")).toHaveValue("CHF");
  await expect(page.getByLabel("Original receipt amount")).toHaveValue("54.50");
  expect(requests).toHaveLength(0);
  await acceptDate.click();
  await expect.poll(() => requests.length).toBe(1);
  await expect(page.getByRole("button", { name: "Confirm & Add Expense" })).toBeDisabled();

  await page.getByLabel("Original currency").selectOption("EUR");
  await page.getByLabel("Original receipt amount").fill("10.00");
  await page.getByLabel("Transaction date").fill("2007-07-30");
  await expect(page.getByLabel("Amount (INR)")).toHaveValue("555.00");
  expect(requests.at(-1)).toEqual({
    original_currency: "EUR", original_amount: "10.00",
    transaction_date: "2007-07-30", review_token: extraction.review_token,
  });
  await expect(page.getByText("Simulated Frankfurter v2", { exact: true })).toBeVisible();
  await expect(page.getByText("2007-07-27", { exact: true })).toBeVisible();
  await expect(page.getByText("1 EUR = 55.50 INR")).toBeVisible();
  releaseFirst();
  await firstDone;
  await expect(page.getByLabel("Amount (INR)")).toHaveValue("555.00");

  const confirmation = page.getByLabel(/I confirm the amount is in INR/);
  await expect(confirmation).toHaveAccessibleName(/reviewed the effective rate date/);
  await confirmation.check();
  await page.getByLabel("Amount (INR)").fill("552.00");
  await expect(confirmation).not.toBeChecked();
  await expect(page.getByText("Simulated Frankfurter v2", { exact: true })).toHaveCount(0);
  await page.getByLabel("Original receipt amount").fill("99.00");
  await reference.click();
  await expect.poll(() => requests.at(-1)?.original_amount).toBe("99.00");
  await page.getByLabel("Receipt image").setInputFiles(fuel);
  await expect(page.getByRole("heading", { name: "Currency conversion" })).toHaveCount(0);
  releaseReplacement();
  await replacementDone;
  await expect(page.getByLabel("Amount (INR)")).toHaveCount(0);
});

test("requires a currency choice for an ambiguous symbol and applies a manual rate after a failure", async ({ page }) => {
  await page.route(processRoute, (route) => route.fulfill({
    json: { ...extraction, currency: "$", amount: "10.00", date: "2007-07-30", conversion_enabled: true },
  }));
  const requests = [];
  await page.route(convertRoute, (route) => {
    const body = route.request().postDataJSON();
    requests.push(body);
    if (!body.manual_rate) return route.fulfill({ status: 504, json: { detail: { code: "rate_timeout" } } });
    return route.fulfill({ json: {
      original_currency: body.original_currency, original_amount: body.original_amount,
      converted_amount: "825.00", exchange_rate: body.manual_rate, provider: "Simulated manual entry", rate_source: "manual",
      effective_date: null, conversion_token: "manual-proof", warnings: [],
    } });
  });
  let saved;
  await page.route(confirmRoute, (route) => {
    saved = route.request().postDataJSON();
    return route.fulfill({ status: 201, json: saved });
  });
  await openReceipt(page);
  await page.getByLabel("Receipt image").setInputFiles(grocery);
  await page.getByRole("button", { name: "Process Receipt" }).click();
  const selector = page.getByLabel("Original currency");
  await expect(selector).toHaveValue("");
  await expect(page.getByLabel("Original receipt amount")).toHaveValue("10.00");
  await expect(page.getByLabel("Amount (INR)")).toHaveValue("");
  expect(requests).toHaveLength(0);
  await selector.selectOption("INR");
  await expect(page.getByLabel("Amount (INR)")).toHaveValue("");
  await selector.selectOption("USD");
  await expect(page.getByRole("alert")).toContainText("timed out");
  await expect(page.getByRole("button", { name: "Retry reference rate" })).toBeEnabled();
  await page.getByText("Enter a manual exchange rate", { exact: true }).click();
  await page.getByLabel("Manual rate (INR per unit)").fill("82.50");
  await page.getByRole("button", { name: "Apply manual rate" }).click();
  await expect(page.getByLabel("Amount (INR)")).toHaveValue("825.00");
  await expect(page.getByText("Simulated manual entry", { exact: true })).toBeVisible();
  const confirmation = page.getByLabel("I confirm the amount is in INR");
  await expect(confirmation).not.toBeChecked();
  await confirmation.check();
  await page.getByRole("button", { name: "Confirm & Add Expense" }).click();
  await expect(page.getByRole("heading", { name: "Expense added" })).toBeVisible();
  expect(saved.amount_source).toBe("manual_rate");
  expect(saved.amount).toBe("825.00");
  expect(saved.conversion).toEqual({ original_currency: "USD", original_amount: "10.00", conversion_token: "manual-proof" });
  expect(requests.map((body) => body.manual_rate)).toEqual([undefined, "82.50"]);
});

test("uses the original OCR amount after currency selection and saves exactly one simulated conversion", async ({ page }, testInfo) => {
  const path = testInfo.config.metadata.expenseCsvPath;
  const readExisting = () => readFile(path, "utf8").catch((error) => {
    if (error.code === "ENOENT") return "";
    throw error;
  });
  const before = await readExisting();
  await openReceipt(page);
  await page.getByLabel("Receipt image").setInputFiles(grocery);
  await page.getByRole("button", { name: "Process Receipt" }).click();
  await expect(page.getByLabel("Merchant name")).toHaveValue(/Alder Kite Market/i);
  await page.getByLabel("Merchant name").fill("Synthetic Converted Expense");
  await page.getByLabel("Transaction date").fill("2007-07-30");
  await expect(page.getByLabel("Original receipt amount")).toHaveValue("950.00");
  await expect(page.getByLabel("Amount (INR)")).toHaveValue("");
  const conversion = page.waitForRequest((request) => request.url().endsWith("/api/receipts/convert"));
  await page.getByLabel("Original currency").selectOption("CHF");
  expect((await conversion).postDataJSON()).toMatchObject({ original_currency: "CHF", original_amount: "950.00" });
  await expect(page.getByLabel("Amount (INR)")).toHaveValue("31783.20");
  await expect(page.getByText("Simulated Frankfurter v2", { exact: true })).toBeVisible();
  expect(await readExisting()).toBe(before);
  const confirmation = page.getByLabel("I confirm the amount is in INR");
  await expect(confirmation).not.toBeChecked();
  await confirmation.check();
  const saved = page.waitForResponse((response) => response.url().endsWith("/api/receipts/confirm"));
  await page.getByRole("button", { name: "Confirm & Add Expense" }).click();
  expect((await saved).status()).toBe(201);
  await expect(page.getByRole("heading", { name: "Expense added" })).toBeVisible();
  const expected = (before || "Date,Category,Amount,Description\r\n")
    + "2007-07-30,Food,31783.20,Synthetic Converted Expense\r\n";
  expect(await readExisting()).toBe(expected);
});

test("keeps an unsupported OCR currency and original amount visible for manual review", async ({ page }) => {
  const requests = [];
  page.on("request", (request) => {
    if (request.url().endsWith("/api/receipts/convert")) requests.push(request.url());
  });
  await page.route(processRoute, (route) => route.fulfill({
    json: { ...extraction, currency: "SEK", amount: "54.50", conversion_enabled: true },
  }));
  await openReceipt(page);
  await page.getByLabel("Receipt image").setInputFiles(grocery);
  await page.getByRole("button", { name: "Process Receipt" }).click();
  await expect(page.getByLabel("Original currency")).toHaveValue("SEK");
  await expect(page.getByLabel("Original receipt amount")).toHaveValue("54.50");
  await expect(page.getByLabel("Amount (INR)")).toHaveValue("");
  await expect(page.getByText(/Reference conversion for SEK is unavailable/)).toBeVisible();
  expect(requests).toEqual([]);
});

test.describe("financial consistency verification", () => {
  const root = fileURLToPath(new URL("../../", import.meta.url));
  let fixtures;

  test.beforeAll(() => {
    const python = process.env.RECEIPT_PYTHON || resolve(root, process.platform === "win32" ? "venv/Scripts/python.exe" : "venv/bin/python");
    fixtures = execFileSync(python, ["-m", "tests.receipt_financial_fixtures"], { cwd: root, encoding: "utf8" }).trim();
  });

  async function reviewFixture(page, name) {
    await openReceipt(page);
    await page.getByLabel("Receipt image").setInputFiles(resolve(root, fixtures, `${name}.png`));
    await page.getByRole("button", { name: "Process Receipt" }).click();
    return page.getByRole("region", { name: "Financial consistency verification" });
  }

  test("shows the consistent breakdown and calculated amount for an INR receipt", async ({ page }) => {
    const verification = await reviewFixture(page, "consistent");
    await expect(page.getByText("Totals match")).toBeVisible();
    await expect(page.locator(".receipt-total")).toContainText("₹113.00");
    await expect(page.getByLabel("Amount (INR)")).toBeHidden();
    await page.getByText("Edit details", { exact: true }).click();
    await expect(verification.getByText("Consistent", { exact: true })).toBeVisible();
    await expect(verification.getByText("Subtotal", { exact: true })).toBeVisible();
    await expect(verification.getByText("GST", { exact: true })).toBeVisible();
    await expect(verification.getByText("Total discount", { exact: true })).toBeVisible();
    await expect(verification.getByText("Calculated payable amount", { exact: true })).toBeVisible();
    await expect(verification.getByText("INR 113.00", { exact: true })).toHaveCount(2);
    const amount = page.getByLabel("Amount (INR)");
    const edited = verification.getByText(/original amount or currency edited/i);
    await expect(amount).toHaveValue("113.00");
    await expect(edited).toHaveCount(0);
    await amount.fill("00113.0000");
    await expect(edited).toHaveCount(0);
    await amount.fill("113.000000000000000001");
    await expect(edited).toBeVisible();
    await expect(page.getByText("Totals match")).toHaveCount(0);
    await amount.fill("113.0");
    await expect(edited).toHaveCount(0);
  });

  test("shows a mismatch and permits saving a reviewed INR amount", async ({ page }, testInfo) => {
    const csvPath = testInfo.config.metadata.expenseCsvPath;
    const prior = await readFile(csvPath, "utf8").catch((error) => {
      if (error.code === "ENOENT") return "";
      throw error;
    });
    const verification = await reviewFixture(page, "mismatch");
    await expect(verification.getByText("Mismatch", { exact: true })).toBeVisible();
    await expect(page.getByText("Check totals")).toBeVisible();
    await expect(page.getByText("Totals match")).toHaveCount(0);
    await expect(verification.getByText("INR -3.00", { exact: true })).toBeVisible();
    await expect(verification).toContainText("Review the receipt before saving");
    await expect(page.getByLabel("Amount (INR)")).toHaveValue("110.00");
    await page.getByLabel("Merchant name").fill("Cedar Market Reviewed");
    await page.getByLabel("Category").fill("Food");
    const inr = page.getByLabel("I confirm the amount is in INR");
    await inr.check();
    await page.getByLabel("Amount (INR)").fill("112.50");
    await expect(inr).not.toBeChecked();
    await expect(verification).toContainText("This result describes the original OCR extraction");
    await expect(verification.getByText("INR -3.00", { exact: true })).toBeVisible();
    await inr.check();
    await page.getByRole("button", { name: "Confirm & Add Expense" }).click();
    await expect(page.getByRole("heading", { name: "Expense added" })).toBeVisible();
    expect(await readFile(csvPath, "utf8")).toBe(
      (prior || "Date,Category,Amount,Description\r\n") + "2026-12-05,Food,112.50,Cedar Market Reviewed\r\n",
    );
  });

  test("shows the reason for an inconclusive check without inventing totals", async ({ page }) => {
    const verification = await reviewFixture(page, "inconclusive");
    await expect(verification.getByText("Inconclusive", { exact: true })).toBeVisible();
    await expect(page.getByText("Totals match")).toHaveCount(0);
    await expect(verification).toContainText("whether the subtotal includes tax");
    await expect(verification.getByText("Calculated payable amount", { exact: true })).toHaveCount(0);
    await expect(verification.getByText("Tolerance", { exact: true })).toHaveCount(0);
    await expect(verification.getByText("INR 113.00", { exact: true })).toBeVisible();
  });

  test("keeps CHF verification separate from INR conversion and marks edits to original values", async ({ page }) => {
    const verification = await reviewFixture(page, "foreign");
    await expect(verification.getByText("Consistent", { exact: true })).toBeVisible();
    await expect(verification).toContainText("Original OCR currency CHF");
    await expect(verification.getByText("CHF 54.50", { exact: true })).toHaveCount(2);
    await expect(page.getByText("Simulated Frankfurter v2", { exact: true })).toBeVisible();
    const inrAmount = page.getByLabel("Amount (INR)");
    await expect(inrAmount).toHaveValue("1823.35");
    await expect(verification.getByText(/original amount or currency edited/i)).toHaveCount(0);
    await inrAmount.fill("1820.00");
    await expect(verification.getByText(/original amount or currency edited/i)).toHaveCount(0);

    const original = page.getByLabel("Original receipt amount");
    await original.fill("00054.5000");
    await expect(verification.getByText(/original amount or currency edited/i)).toHaveCount(0);
    await original.fill("54.51");
    await expect(verification).toContainText("This result describes the original OCR extraction");
    await original.fill("54.50");
    await expect(verification.getByText(/original amount or currency edited/i)).toHaveCount(0);
    await page.getByLabel("Original currency").selectOption("EUR");
    await expect(verification).toContainText("This result describes the original OCR extraction");
    await expect(verification.getByText("CHF 54.50", { exact: true })).toHaveCount(2);
  });
});
