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

async function analyze(page, file) {
  await page.getByLabel("Choose file").setInputFiles(file);
  await page.getByRole("button", { name: "Analyze", exact: true }).click();
}

async function upload(page, content, name = "expenses.csv") {
  await analyze(page, csvFile(content, name));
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
  await expect(page.getByRole("heading", { name: "Spending insights" })).toBeVisible();
  expect((await page.request.get("/health")).ok()).toBeTruthy();
  await upload(page, seed);
  await page.getByRole("button", { name: "Ask assistant" }).click();
  await page.getByRole("button", { name: "How much did I spend in total?" }).click();
  await expect(page.locator(".message.assistant strong")).toHaveText("Total spent: ₹100");
  await page.getByRole("button", { name: "Minimize chat" }).click();

  await analyze(page, csvFile("wrong,columns\n1,2\n", "invalid.csv"));
  await expect(page.getByRole("alert")).toContainText("Missing columns");
  await expect(page.locator(".message.assistant strong")).toHaveText("Total spent: ₹100");
  await page.getByRole("button", { name: "Receipts", exact: true }).click();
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
  await page.getByRole("button", { name: "Back to chat" }).click();
  await expect(page.locator(".message.assistant")).toHaveCount(0);
  await page.getByRole("button", { name: "How much did I spend in total?" }).click();
  await expect(page.locator(".message.assistant strong")).toHaveText("Total spent: ₹1,050");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});

test("replacement clears a local review and rejects an externally replaced dataset's stale review", async ({ page }, testInfo) => {
  await page.goto("/");
  await upload(page, seed);
  await page.getByRole("button", { name: "Receipts", exact: true }).click();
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

test("dashboard shows the active data, updates after a receipt and keeps a minimized review", async ({ page }) => {
  await page.goto("/");
  await upload(page, header + "2026-11-02,Food,100.00,Lunch\r\n2026-12-01,Travel,300.00,Train\r\n");
  const dashboard = page.getByRole("main");
  const total = dashboard.locator(".figure").first();
  await expect(total).toContainText("₹400");
  await expect(total).toContainText("2 transactions");
  await expect(dashboard.locator(".breakdown li").first()).toContainText("Travel₹30075.0%");
  await expect(dashboard.locator("tbody tr").last()).toContainText("+200%");
  const stats = dashboard.locator(".stats .figure");
  await expect(stats.nth(0)).toContainText("₹200");
  await expect(stats.nth(1)).toContainText("₹13.33");
  await expect(stats.nth(2)).toContainText("2");
  await expect(stats.nth(3)).toContainText("1 Dec 2026");
  const section = (name) => dashboard.locator("section", { has: page.getByRole("heading", { name, exact: true }) });
  await expect(section("Category details").locator("tbody tr").first()).toHaveText("Travel₹3001₹30075%");
  await expect(section("Top 5 expenses").locator("tbody tr").first()).toHaveText("2026-12-01TravelTrain₹300");
  await expect(section("Spending by weekday").locator(".top-category").nth(1)).toHaveText("Tue₹300");
  // 2 Nov to 1 Dec, with the days without spending filled in.
  await expect(dashboard.locator(".daily-day")).toHaveCount(30);
  await expect(dashboard.getByText("Highest: ₹300 on 1 Dec 2026")).toBeVisible();

  await page.getByRole("button", { name: "Receipts", exact: true }).click();
  await reviewGrocery(page);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toBeHidden();
  await page.getByRole("button", { name: "Ask assistant, 1 receipt waiting for review" }).click();
  await expect(page.getByLabel("I confirm the amount is in INR")).toBeChecked();
  await page.getByRole("button", { name: "Confirm & Add Expense" }).click();
  await expect(page.getByRole("heading", { name: "Expense added" })).toBeVisible();
  await expect(total).toContainText("₹1,350");

  await page.route("**/api/expenses/analysis", (route) => route.fulfill({ status: 503, json: { detail: "Try again." } }));
  await page.getByRole("button", { name: "Refresh" }).click();
  await expect(page.getByRole("alert")).toHaveText("Try again.");
  await expect(total).toHaveCount(0);
});

async function drop(page, target, name, type, content) {
  const data = await page.evaluateHandle(([name, type, content]) => {
    const transfer = new DataTransfer();
    transfer.items.add(new File([content], name, { type }));
    return transfer;
  }, [name, type, content]);
  await target.dispatchEvent("dragover", { dataTransfer: data });
  await expect(target).toHaveClass(/over/);
  await target.dispatchEvent("drop", { dataTransfer: data });
  await expect(target).not.toHaveClass(/over/);
}

test("prompts for a CSV when there is no data and accepts dropped files", async ({ page }) => {
  await page.route("**/api/expenses/analysis", (route) => route.fulfill({ json: { transactions: 0, warnings: [] } }));
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Upload your expenses to get started" })).toBeVisible();
  await page.unroute("**/api/expenses/analysis");
  const box = page.getByRole("main").locator(".drop-zone");
  const analyzeButton = page.getByRole("button", { name: "Analyze", exact: true });
  await drop(page, box, "photo.png", "image/png", "x");
  await expect(page.getByRole("alert")).toContainText("photo.png is not a CSV file");
  await expect(analyzeButton).toBeDisabled();
  await drop(page, box, "dropped.csv", "text/csv", seed);
  await expect(page.getByRole("alert")).toHaveCount(0);
  await analyzeButton.click();
  await expect(page.locator(".app-notice")).toContainText("Now using dropped.csv.");
  await expect(page.locator(".figure").first()).toContainText("₹100");
  await expect(page.getByRole("heading", { name: "Upload your expenses to get started" })).toHaveCount(0);

  await page.getByRole("button", { name: "Receipts", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Upload your receipt" })).toBeVisible();
  const receiptBox = page.locator(".receipt-workflow .drop-zone");
  await drop(page, receiptBox, "notes.txt", "text/plain", "x");
  await expect(page.getByRole("alert")).toContainText("Choose a JPEG or PNG");
  await drop(page, receiptBox, "receipt.png", "image/png", "x");
  await expect(page.locator(".receipt-preview")).toContainText("receipt.png");
  await expect(page.getByRole("button", { name: "Process Receipt" })).toBeEnabled();
});
