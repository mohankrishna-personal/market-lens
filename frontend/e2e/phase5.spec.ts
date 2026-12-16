import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, type Page, test } from "@playwright/test";

/**
 * Phase 5 smoke test: a portfolio from an imported tradebook (the made-up sample in fixtures/portfolio), its holdings
 * at real end-of-day prices, capital gains and diagnostics; a journal entry; the Master Tracker; backup in Settings.
 * It creates and then deletes its own portfolio and journal entry. Run it against a copy of the data
 * (see the memory note on the check server), not the installed app's database.
 */
const token = process.env.ML_E2E_TOKEN ?? "devtoken";
const here = path.dirname(fileURLToPath(import.meta.url));
const tradebook = path.resolve(here, "../../fixtures/portfolio/zerodha_tradebook_sample.csv");

async function open(page: Page, p: string) {
  const sep = p.includes("#") ? "&" : "#";
  await page.goto(`${p}${sep}token=${token}`);
}

async function clean(page: Page) {
  await expect(page.locator("body")).not.toContainText(/\bNaN\b|\bInfinity\b|undefined|could not be shown/);
}

test("a portfolio from an imported tradebook: holdings, capital gains, diagnostics", async ({ page }) => {
  const name = `E2E ${Date.now()}`;
  await open(page, "/portfolio");
  await page.getByLabel("New portfolio name").fill(name);
  await page.getByRole("button", { name: "Create portfolio" }).click();
  await expect(page.getByRole("heading", { name })).toBeVisible();
  await page.getByRole("button", { name: /Import/ }).first().click();
  await page.getByLabel("File").setInputFiles(tradebook);
  await page.getByRole("button", { name: /Read file/ }).click();
  await expect(page.getByText("Zerodha tradebook")).toBeVisible();
  await expect(page.getByText("2 refused")).toBeVisible();
  await page.getByRole("button", { name: "Import 4 rows" }).click();
  await expect(page.getByText(/Imported 4 rows/)).toBeVisible();
  await page.getByRole("button", { name: "Done" }).click();
  await expect(page.getByText("Value", { exact: true }).first()).toBeVisible();
  await expect(page.getByRole("gridcell").filter({ hasText: "RELIANCE" }).first()).toBeVisible();
  await expect(page.getByRole("gridcell").filter({ hasText: "TCS" }).first()).toBeVisible();
  await expect(page.getByText(/BONUS 1:1/).first()).toBeVisible();          // RELIANCE's Oct 2024 bonus from NSE's records
  await clean(page);

  await page.getByRole("tab", { name: "Capital gains" }).click();
  await expect(page.getByRole("radio", { name: "FY2024-25" })).toBeVisible();
  await expect(page.getByText("Estimated tax")).toBeVisible();
  await clean(page);

  await page.getByRole("tab", { name: "Diagnostics" }).click();
  await expect(page.getByText(/\d+ \/ 100/)).toBeVisible({ timeout: 20_000 });   // a heavy page: the whole market's style box
  await expect(page.getByText("Style box")).toBeVisible();
  await clean(page);

  await page.getByRole("tab", { name: "Imports" }).click();
  await page.getByRole("button", { name: /Show 2 refused/ }).click();
  await expect(page.getByText(/futures or options|Segment/).first()).toBeVisible();

  await page.getByRole("button", { name: "Delete portfolio" }).click();
  await page.getByRole("button", { name: "Delete portfolio" }).last().click();
  await expect(page.getByRole("heading", { name })).toHaveCount(0);
});

test("a journal entry: risk, close, R-multiple, delete", async ({ page }) => {
  await open(page, "/journal");
  await page.getByRole("button", { name: /New entry/ }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Security").fill("TCS");
  await dialog.getByRole("option", { name: /^TCS Tata/ }).click();
  await dialog.getByLabel("Setup").fill("E2E setup");
  await dialog.getByLabel("Entry price").fill("100");
  await dialog.getByLabel("Stop").fill("95");
  await dialog.getByLabel("Quantity").fill("10");
  await expect(dialog.getByText(/risk ₹50/)).toBeVisible();
  await dialog.getByRole("radio", { name: "Closed" }).click();
  await dialog.getByLabel("Exit price").fill("110");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("gridcell").filter({ hasText: "+2.00R" }).first()).toBeVisible();
  await page.getByRole("button", { name: "Delete entry" }).first().click();
  await page.getByRole("button", { name: "Delete" }).last().click();
  await clean(page);
});

test("Master Tracker and backup are in place", async ({ page }) => {
  await open(page, "/watchlists");
  await expect(page.getByText("Master Tracker").first()).toBeVisible();
  await open(page, "/settings");
  await expect(page.getByText("Backup and restore", { exact: true })).toBeVisible();
  await expect(page.getByText("Capital-gains rates")).toBeVisible();
  await clean(page);
});
