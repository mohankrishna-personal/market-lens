import { expect, type Page, test } from "@playwright/test";

/**
 * Phase 4 smoke test: Market Pulse, Alerts and Trackers against the running app with real data.
 * It needs the Market Pulse reports fetched at least once (Market Pulse → Refresh data, or the evening update).
 */
const token = process.env.ML_E2E_TOKEN ?? "devtoken";

async function open(page: Page, path: string) {
  const sep = path.includes("#") ? "&" : "#";
  await page.goto(`${path}${sep}token=${token}`);
}

async function clean(page: Page) {
  await expect(page.locator("body")).not.toContainText(/\bNaN\b|\bInfinity\b|undefined|could not be shown/);
}

test("Market Pulse shows the mood gauge with its readings, flows and surveillance lists", async ({ page }) => {
  await open(page, "/pulse");
  await expect(page.getByRole("heading", { name: "Market Pulse" })).toBeVisible();
  await expect(page.getByRole("img", { name: /Market Mood \d+ of 100/ })).toBeVisible();
  for (const name of ["India VIX (inverted)", "Nifty 30-day vs 90-day EMA spread", "Nifty put-call ratio (open interest)"]) {
    await expect(page.getByText(name).first()).toBeVisible();
  }
  await expect(page.getByText("Foreign institutions (FII/FPI)")).toBeVisible();
  await expect(page.getByText(/Long-term ASM/).first()).toBeVisible();
  await clean(page);
});

test("an alert can be created, appears in the rules and can be deleted", async ({ page }) => {
  await open(page, "/alerts");
  await page.getByRole("button", { name: /New alert/ }).click();
  await expect(page.getByRole("option", { name: "Price crosses a level" })).toBeAttached();
  await page.getByLabel("Stock").fill("RELIANCE");
  await page.getByLabel("Level").fill("100000");
  await page.getByLabel("Alert name").fill("E2E test alert");
  await page.getByRole("button", { name: "Create alert" }).click();
  await page.getByRole("radio", { name: "Rules" }).click();
  await expect(page.getByText("E2E test alert")).toBeVisible();
  await page.getByRole("button", { name: "Delete E2E test alert" }).click();
  await page.getByRole("button", { name: "Delete alert" }).click();
  await expect(page.getByText("E2E test alert")).toHaveCount(0);
  await clean(page);
});

test("Trackers list official and market series with linked stocks", async ({ page }) => {
  await open(page, "/sectors?view=trackers&series=brent");
  await expect(page.getByRole("heading", { name: "Trackers" })).toBeVisible();
  await expect(page.getByText("Index of Industrial Production").first()).toBeVisible();
  await expect(page.getByText("Linked stocks")).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: "ASIANPAINT" }).first()).toBeVisible();
  await clean(page);
});
