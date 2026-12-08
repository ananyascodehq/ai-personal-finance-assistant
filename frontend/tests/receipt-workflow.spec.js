import { expect, test } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const grocery = fileURLToPath(new URL("../../data/test_receipts/grocery.png", import.meta.url));
const fuel = fileURLToPath(new URL("../../data/test_receipts/fuel.jpg", import.meta.url));
const processRoute = "**/api/receipts/process";
const confirmRoute = "**/api/receipts/confirm";
const extraction = {
  merchant: "Alder Kite Market",
  date: "2026-12-05",
  amount: "950.00",
  currency: "INR",
  suggested_category: "Food",
  warnings: [],
  review_token: "synthetic-review-token",
};

test("validates file selection, previews JPEG and PNG, and revokes replaced or cleared URLs", async ({ page }) => {
  await page.addInitScript(() => {
    const revoke = URL.revokeObjectURL;
    window.revokedReceiptUrls = [];
    URL.revokeObjectURL = (url) => {
      window.revokedReceiptUrls.push(url);
      revoke.call(URL, url);
    };
  });
  await page.goto("/");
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
  await page.goto("/");

  const input = page.getByLabel("Receipt image");
  await input.setInputFiles(grocery);
  await page.getByRole("button", { name: "Process Receipt" }).click();
  await expect(page.getByRole("button", { name: "Processing receipt…" })).toBeDisabled();
  await expect(page.getByRole("status")).toContainText("Reading the receipt image");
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
  await page.goto("/");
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
  await page.goto("/");
  await page.getByLabel("Receipt image").setInputFiles(grocery);
  await page.getByRole("button", { name: "Process Receipt" }).click();
  await expect(page.getByText("Merchant name is missing.")).toBeVisible();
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
  await page.locator("form").evaluate((form) => form.requestSubmit());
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
  await expect(page.getByRole("status")).toContainText("INR 950.0100");
  await expect(confirm).toHaveCount(0);
  await page.getByRole("button", { name: "Start a new receipt" }).click();
  await expect(page.getByLabel("Receipt image")).toBeEnabled();
  await expect(page.getByRole("button", { name: "Process Receipt" })).toBeDisabled();
});

test("uses the actual backend for isolated OCR reviews and saves exactly the reviewed row", async ({ page }, testInfo) => {
  const expenseCsvPath = testInfo.config.metadata.expenseCsvPath;
  const checkCsvAbsent = () => expect(readFile(expenseCsvPath)).rejects.toMatchObject({ code: "ENOENT" });
  const image = page.getByLabel("Receipt image");
  const process = page.getByRole("button", { name: "Process Receipt" });
  const merchant = page.getByLabel("Merchant name");
  const inr = page.getByLabel("I confirm the amount is in INR");
  const clear = page.getByRole("button", { name: "Clear image" });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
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
  await expect(page.getByLabel("Amount (INR)")).toHaveValue("950.00");
  await expect(page.getByLabel("Category")).toHaveValue("Food");
  await merchant.fill("Alder Kite Market Reviewed");
  await page.getByLabel("Category").fill("House Supplies");
  await inr.check();
  const response = page.waitForResponse((reply) => reply.url().endsWith("/api/receipts/confirm"));
  await page.getByRole("button", { name: "Confirm & Add Expense" }).click();
  expect((await response).status()).toBe(201);
  await expect(page.getByRole("heading", { name: "Expense added" })).toBeVisible();
  await expect(page.getByRole("status")).toContainText("INR 950.00 · House Supplies");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  const expectedCsv = "Date,Category,Amount,Description\r\n2026-12-05,House Supplies,950.00,Alder Kite Market Reviewed\r\n";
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
