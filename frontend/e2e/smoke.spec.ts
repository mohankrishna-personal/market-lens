import { expect, type Page, test } from "@playwright/test";

const token = process.env.ML_E2E_TOKEN ?? "devtoken";

async function open(page: Page, path = "/") {
  await page.goto(`${path}#token=${token}`);
}

test("dashboard shows real index values and an as-of date", async ({ page }) => {
  await open(page);
  await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();
  await expect(page.getByText("Nifty 50", { exact: true }).first()).toBeVisible();
  await expect(page.getByRole("link", { name: /EOD \d{1,2} \w{3} \d{4}/ })).toBeVisible();
  await expect(page.getByText("For education and research only. Not investment advice.")).toBeVisible();
  await expect(page.locator("body")).not.toContainText(/NaN|Infinity|undefined/);
});

test("command palette finds a company by brand and opens it", async ({ page }) => {
  await open(page);
  await page.keyboard.press("Meta+k");
  await page.getByPlaceholder(/Search by company/).fill("dove");
  await expect(page.getByText("HINDUNILVR").first()).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/company\//);
  await expect(page.getByText("Hindustan Unilever").first()).toBeVisible();
});

test("company page: header, chart, financials, ratios and peers", async ({ page }) => {
  await open(page, "/company/RELIANCE");
  await expect(page.getByText("Reliance Industries").first()).toBeVisible();
  await expect(page.getByText(/End of day/).first()).toBeVisible();
  for (const tab of ["Chart", "Financials", "Ratios", "Peers"]) {
    await page.getByRole("tab", { name: tab }).click();
    await expect(page.locator("main")).not.toContainText(/NaN|Infinity/);
  }
});

test("screener runs the acceptance query across the market in under a second", async ({ page }) => {
  await open(page, "/screener?q=ROCE%20%3E%2020%20AND%20Debt%20to%20equity%20%3C%200.5");
  await expect(page.locator("main")).toContainText(/\d+ matches of [\d,]+ securities/, { timeout: 15_000 });
  await expect(page.locator("main")).toContainText(/[\d.]+\s*ms/);
  const footer = await page.locator("main").innerText();
  const ms = /([\d.]+)\s*ms/.exec(footer);
  expect(ms).not.toBeNull();
  expect(Number(ms![1])).toBeLessThan(1000);
});

test("a hostile query is rejected with a readable message", async ({ page }) => {
  await open(page, "/screener?q=ROCE%20%3E%2020%3B%20DROP%20TABLE%20securities");
  await expect(page.getByText(/Unexpected text/).first()).toBeVisible({ timeout: 15_000 });
});

test("theme switches instantly", async ({ page }) => {
  await open(page);
  const html = page.locator("html");
  const before = await html.evaluate((el) => el.classList.contains("dark"));
  await page.getByRole("button", { name: "Change theme" }).click();
  await page.waitForTimeout(150);
  const after = await html.evaluate((el) => el.classList.contains("dark"));
  const again = await (async () => {
    await page.getByRole("button", { name: "Change theme" }).click();
    await page.waitForTimeout(150);
    return html.evaluate((el) => el.classList.contains("dark"));
  })();
  expect(new Set([before, after, again]).size).toBeGreaterThan(1);
});

test("data management lists sources, jobs and quality checks", async ({ page }) => {
  await open(page, "/data");
  await expect(page.getByText("NSE daily prices (bhavcopy)")).toBeVisible();
  await expect(page.getByText("End-of-day update (catch up missed days)")).toBeVisible();
  await expect(page.getByText("Data quality")).toBeVisible();
});

test("no page is left as a placeholder for a later phase", async ({ page }) => {
  for (const path of ["/documents", "/guidance", "/technicals", "/company/RELIANCE?tab=notes"]) {
    await open(page, path);
    await expect(page.locator("main")).toBeVisible();
    await expect(page.locator("body")).not.toContainText(/arrives in Phase/);
  }
});

test("company page: the price graph can be hidden and shown, and Refresh is offered", async ({ page }) => {
  await open(page, "/company/TCS?tab=ratios");
  await expect(page.getByRole("button", { name: "Refresh ratios" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Refresh", exact: true })).toBeVisible();
  const toggle = page.getByRole("button", { name: /Hide graph|Show graph/ }).first();
  if ((await toggle.innerText()).includes("Show")) await toggle.click();
  await expect(page.getByText("Price, last 12 months")).toBeVisible();
  await page.getByRole("button", { name: "Hide graph", exact: true }).first().click();
  await expect(page.getByText("Price, last 12 months")).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("button", { name: "Show graph" })).toBeVisible();          // the choice is remembered
  await page.getByRole("button", { name: "Show graph" }).click();
  await expect(page.getByText("Price, last 12 months")).toBeVisible();
});

test("sectors: the heatmap prints signed returns and nothing unformatted", async ({ page }) => {
  await open(page, "/sectors");
  await expect(page.getByRole("heading", { name: "Sectors" })).toBeVisible();
  const heat = page.getByRole("table", { name: /Sector return by period/ });
  await expect(heat).toBeVisible({ timeout: 15_000 });
  await expect(heat).toContainText(/[+−]\d+\.\d\d%/);
  await expect(page.locator("main")).not.toContainText(/NaN|Infinity|undefined/);
});

test("valuation lab: a company opens with an estimate, the data date and the disclaimer", async ({ page }) => {
  await open(page, "/valuation?id=RELIANCE");
  await expect(page.getByRole("heading", { name: "Valuation Lab" })).toBeVisible();
  await expect(page.getByText("Reliance Industries").first()).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/An estimate from the assumptions shown/).first()).toBeVisible();
  await expect(page.getByText("Estimated value per share").first()).toBeVisible({ timeout: 15_000 });
  await expect(page.locator("main")).not.toContainText(/NaN|Infinity|undefined/);
});

test("news & filings: the exchange timeline opens with its filters", async ({ page }) => {
  await open(page, "/news");
  await expect(page.getByRole("heading", { name: "News & Filings" })).toBeVisible();
  await expect(page.getByRole("radio", { name: "Exchange filings" })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Companies" })).toBeVisible();
  await expect(page.locator("main")).not.toContainText(/NaN|Infinity|undefined/);
});
