import { expect, type Page, test } from "@playwright/test";

/**
 * Phase 3 smoke test: PEAD research and backtests, against the running app with real data.
 * It needs TCS loaded from NSE filings and the PEAD events built (Data Management →
 * "Rebuild PEAD result events", or the end-of-day update).
 */
const token = process.env.ML_E2E_TOKEN ?? "devtoken";

async function open(page: Page, path: string) {
  const sep = path.includes("#") ? "&" : "#";
  await page.goto(`${path}${sep}token=${token}`);
}

async function clean(page: Page) {
  await expect(page.locator("body")).not.toContainText(/\bNaN\b|\bInfinity\b|undefined/);
}

test("the PEAD scanner lists recent results with timing, Day 0, SUE and stage", async ({ page }) => {
  await open(page, "/pead");
  await expect(page.getByRole("heading", { name: "PEAD Research" })).toBeVisible();
  await expect(page.getByText(/result events/).first()).toBeVisible();
  await expect(page.getByText("Consensus surprise hidden", { exact: false }).first()).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: "TCS" }).first()).toBeVisible();
  await clean(page);
});

test("a result filed after the close is assigned to the next session", async ({ page }) => {
  // TCS announced its September 2026 quarter at 15:40 IST on 8 Oct 2026 (after the 15:30 close).
  await open(page, "/pead?tab=events&event=INE467B01029:2026-09-30");
  await expect(page.getByText("When it became public")).toBeVisible();
  await expect(page.getByText("Post-market").first()).toBeVisible();
  await expect(page.getByText("9 Oct 2026").first()).toBeVisible();
  await expect(page.getByText("Reported figures (S and C kept apart)")).toBeVisible();
  await clean(page);
});

test("the event study draws CAR curves with bands and window t-statistics", async ({ page }) => {
  await open(page, "/pead?tab=study");
  await expect(page.getByText("Cumulative abnormal return around results")).toBeVisible();
  await expect(page.getByText("Average CAR by window")).toBeVisible();
  await expect(page.getByText(/Positive surprise/).first()).toBeVisible();
  await expect(page.getByText(/Read this before trusting the curve/)).toBeVisible();
  await clean(page);
});

test("a PEAD backtest reports costs, out-of-sample results and data-gap warnings", async ({ page }) => {
  await open(page, "/backtests");
  await page.getByRole("button", { name: /Run backtest/ }).click();
  await expect(page.getByText("Results: whole period, in-sample and out-of-sample")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("columnheader", { name: /Out-of-sample/ })).toBeVisible();
  await expect(page.getByText("Costs paid (charges + slippage)")).toBeVisible();
  await expect(page.getByText(/Warnings: read before trusting these numbers/)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Data gaps" })).toBeVisible();
  await clean(page);
});
