import { expect, type Page, test } from "@playwright/test";

/**
 * Phase 2 smoke test: fundamentals depth, against the running app with real data.
 * It needs RELIANCE and HDFCBANK loaded from NSE filings (press Refresh on each once,
 * or run "Load results, shareholding and pledge from NSE filings").
 */
const token = process.env.ML_E2E_TOKEN ?? "devtoken";

async function open(page: Page, path: string) {
  const sep = path.includes("#") ? "&" : "#";
  await page.goto(`${path}${sep}token=${token}`);
}

async function clean(page: Page) {
  await expect(page.locator("body")).not.toContainText(/\bNaN\b|\bInfinity\b|undefined/);
}

test("segments come from the company's own filings", async ({ page }) => {
  await open(page, "/company/RELIANCE?tab=segments");
  await expect(page.getByText("Oil to Chemicals (O2C)").first()).toBeVisible();
  await expect(page.getByText("Retail", { exact: true }).first()).toBeVisible();
  await expect(page.getByText(/NSE results filings/i).first()).toBeVisible();
  await clean(page);
});

test("shareholding shows promoter holding, pledge and named holders", async ({ page }) => {
  await open(page, "/company/RELIANCE?tab=shareholding");
  await expect(page.getByText("Promoters and promoter group").first()).toBeVisible();
  await expect(page.getByText(/Foreign institutions/).first()).toBeVisible();
  await expect(page.getByText(/pledge/i).first()).toBeVisible();
  await expect(page.getByText(/Life Insurance Corporation/i).first()).toBeVisible();
  await clean(page);
});

test("scorecard lists pillars, models and what could not be checked", async ({ page }) => {
  await open(page, "/company/RELIANCE?tab=scorecard");
  for (const pillar of ["Performance", "Growth", "Profitability", "Valuation", "Financial health", "Entry point"]) {
    await expect(page.getByText(pillar, { exact: true }).first()).toBeVisible();
  }
  await expect(page.getByText(/Piotroski/).first()).toBeVisible();
  await expect(page.getByText(/Altman/).first()).toBeVisible();
  await expect(page.getByText(/Beneish/).first()).toBeVisible();
  // The ASM/GSM check runs since Phase 4; checks that still cannot be run are listed, not hidden.
  await expect(page.getByText(/exchange surveillance list/i).first()).toBeVisible();
  await expect(page.getByText(/related-party/i).first()).toBeVisible();
  await clean(page);
});

test("a bank shows bank metrics and gets no cash-flow DCF", async ({ page }) => {
  await open(page, "/company/HDFCBANK?tab=ratios");
  await expect(page.getByText(/Gross NPA/).first()).toBeVisible();
  await expect(page.getByText(/Net interest margin/).first()).toBeVisible();
  await open(page, "/company/HDFCBANK?tab=valuation");
  await expect(page.getByText(/No free-cash-flow DCF is offered for banks/i).first()).toBeVisible();
  await expect(page.getByText(/not a target price/i).first()).toBeVisible();
  await clean(page);
});

test("valuation tab shows bands and the estimate disclaimer", async ({ page }) => {
  await open(page, "/company/RELIANCE?tab=valuation");
  await expect(page.getByText("P/E", { exact: true }).first()).toBeVisible();
  await expect(page.getByText(/not a target price/i).first()).toBeVisible();
  await expect(page.getByText(/Graham number/i).first()).toBeVisible();
  await clean(page);
});

test("filings link to the exchange's originals", async ({ page }) => {
  await open(page, "/company/RELIANCE?tab=filings");
  await expect(page.getByText(/IST/).first()).toBeVisible();
  await expect(page.getByText(/Open original/i).first()).toBeVisible();
  await clean(page);
});

test("valuation lab recalculates a DCF from editable inputs", async ({ page }) => {
  await open(page, "/valuation?id=RELIANCE");
  await expect(page.getByRole("heading", { name: /Valuation Lab/ })).toBeVisible();
  await expect(page.getByText(/Reliance Industries/i).first()).toBeVisible();
  await expect(page.getByText(/not a target price/i).first()).toBeVisible();
  await expect(page.getByText(/Terminal growth/i).first()).toBeVisible();
  await expect(page.getByText(/Sensitivity/i).first()).toBeVisible();
  await clean(page);
});

test("sectors overview and one sector", async ({ page }) => {
  await open(page, "/sectors");
  await expect(page.getByRole("heading", { name: "Sectors" })).toBeVisible();
  await expect(page.getByText("Financial Services").first()).toBeVisible();
  await expect(page.getByText("Information Technology").first()).toBeVisible();
  await clean(page);
  await open(page, "/sectors?name=Information%20Technology");
  await expect(page.getByText("TCS").first()).toBeVisible();
  await clean(page);
});

test("news and filings timeline", async ({ page }) => {
  await open(page, "/news");
  await expect(page.getByRole("heading", { name: /News & Filings/ })).toBeVisible();
  await expect(page.getByText(/Exchange filings/i).first()).toBeVisible();
  await clean(page);
});

test("screener understands the new ownership and score fields", async ({ page }) => {
  await open(page, `/screener?q=${encodeURIComponent("Promoter holding > 50 AND Pledged percentage < 1")}`);
  await expect(page.getByText(/match/i).first()).toBeVisible();
  await clean(page);
});

test("compare puts companies side by side and warns when they are unlike", async ({ page }) => {
  await open(page, "/compare?ids=RELIANCE,TCS,HDFCBANK");
  await expect(page.getByText("Reliance Industries", { exact: false }).first()).toBeVisible();
  await expect(page.getByText("HDFC Bank", { exact: false }).first()).toBeVisible();
  await expect(page.getByText(/mixes lenders with other businesses/i).first()).toBeVisible();
  await expect(page.getByText("Promoter holding").first()).toBeVisible();
  await clean(page);
});
