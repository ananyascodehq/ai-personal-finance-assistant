import { expect, test } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const grocery = fileURLToPath(new URL("../../data/test_receipts/grocery.png", import.meta.url));
const header = "Date,Category,Amount,Description\r\n";
const seed = header + "2026-12-01,Food,100.00,Synthetic seed\r\n";
const replacement = header + "2026-12-02,Travel,50.00,Synthetic replacement\r\n";

function csvFile(content, name = "expenses.csv") {
  return { name, mimeType: "text/csv", buffer: Buffer.from(content) };
}

async function upload(page, content, name = "expenses.csv") {
  await page.getByLabel("Upload CSV").setInputFiles(csvFile(content, name));
  await expect(page.locator(".app-notice")).toContainText(`Now using ${name}.`);
}

async function expenseAnalysis(page) {
  const response = await page.request.get("/api/expenses/analysis");
  expect(response.ok()).toBeTruthy();
  return response.json();
}

async function reviewGrocery(page, selectImage = true) {
  if (selectImage) await page.getByLabel("Receipt image").setInputFiles(grocery);
  await page.getByRole("button", { name: "Process Receipt" }).click();
  await expect(page.getByLabel("Merchant name")).toHaveValue(/Alder Kite Market/i);
  await page.getByLabel("Original currency").selectOption("INR");
  await expect(page.getByLabel("Amount (INR)")).toHaveValue("950.00");
  await page.getByLabel("I confirm the amount is in INR").check();
}

test("shared app uploads, chats, processes a real receipt and refreshes expenses after a lost save response", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Finance Assistant" })).toBeVisible();
  expect((await page.request.get("/health")).ok()).toBeTruthy();
  await upload(page, seed);
  await page.getByRole("button", { name: "How much did I spend in total?" }).click();
  await expect(page.locator(".message.assistant strong")).toHaveText("Total spent: ₹100");

  await page.getByLabel("Upload CSV").setInputFiles(csvFile("wrong,columns\n1,2\n", "invalid.csv"));
  await expect(page.getByRole("alert")).toContainText("Missing columns");
  await expect(page.locator(".message.assistant strong")).toHaveText("Total spent: ₹100");
  await page.getByRole("button", { name: "Receipt processing" }).click();
  await reviewGrocery(page);
  expect(await expenseAnalysis(page)).toMatchObject({ transactions: 1, total: 100 });
  await page.getByLabel("Merchant name").fill("Integrated Market");
  await page.getByLabel("I confirm the amount is in INR").check();

  let attempts = 0;
  await page.route("**/api/receipts/confirm", async (route) => {
    const response = await route.fetch();
    expect(response.status()).toBe(201);
    attempts++;
    if (attempts === 1) await route.abort();
    else await route.fulfill({ response });
  });
  const save = page.getByRole("button", { name: "Confirm & Add Expense" });
  await save.click();
  await expect(page.locator(".receipt-workflow").getByRole("alert")).toContainText("Could not reach the receipt service");
  await expect(page.locator(".app-notice")).toContainText("Receipt save status uncertain");
  expect(await expenseAnalysis(page)).toMatchObject({ transactions: 2, total: 1050 });
  await save.click();
  await expect(page.getByRole("heading", { name: "Expense added" })).toBeVisible();
  expect(attempts).toBe(2);
  expect(await readFile(testInfo.config.metadata.expenseCsvPath, "utf8")).toBe(
    seed + "2026-12-05,Food,950.00,Integrated Market\r\n",
  );
  expect(await expenseAnalysis(page)).toMatchObject({ transactions: 2, total: 1050 });
  await page.getByRole("button", { name: "Chatbot" }).click();
  await expect(page.locator(".message.assistant")).toHaveCount(0);
  await page.getByRole("button", { name: "How much did I spend in total?" }).click();
  await expect(page.locator(".message.assistant strong")).toHaveText("Total spent: ₹1,050");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});

test("replacement clears a local review and rejects an externally replaced dataset's stale review", async ({ page }, testInfo) => {
  await page.goto("/");
  await upload(page, seed);
  await page.getByRole("button", { name: "Receipt processing" }).click();
  await reviewGrocery(page);
  await upload(page, replacement, "replacement.csv");
  await expect(page.getByRole("heading", { name: "Review receipt" })).toHaveCount(0);
  await expect(page.getByAltText("Selected receipt preview")).toHaveCount(0);
  expect(await expenseAnalysis(page)).toMatchObject({ transactions: 1, total: 50 });

  await reviewGrocery(page);
  const replaced = await page.request.post("/api/upload", { multipart: { file: csvFile(seed) } });
  expect(replaced.ok()).toBeTruthy();
  await page.getByRole("button", { name: "Confirm & Add Expense" }).click();
  await expect(page.locator(".receipt-workflow").getByRole("alert")).toContainText("The active expense dataset changed");
  await expect(page.getByRole("heading", { name: "Review receipt" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Process Receipt" })).toBeEnabled();
  expect(await readFile(testInfo.config.metadata.expenseCsvPath, "utf8")).toBe(seed);

  await reviewGrocery(page, false);
  await page.getByRole("button", { name: "Confirm & Add Expense" }).click();
  await expect(page.getByRole("heading", { name: "Expense added" })).toBeVisible();
  expect(await expenseAnalysis(page)).toMatchObject({ transactions: 2, total: 1050 });
});
