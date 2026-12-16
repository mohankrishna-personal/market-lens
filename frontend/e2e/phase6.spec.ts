import { expect, type Page, test } from "@playwright/test";

/**
 * Phase 6 smoke test: the document library and full-text search, the Technicals page, plain-English screening (shown,
 * never run), the company Documents and Notes tabs, and the AI and template settings. It adds and then deletes its own
 * PDF and note. Run it against a copy of the data (the check server), not the installed app's database.
 * The AI's answers are not exercised here (a local model takes minutes); the backend tests cover the grounding rules.
 */
const token = process.env.ML_E2E_TOKEN ?? "devtoken";

async function open(page: Page, p: string) {
  const sep = p.includes("#") ? "&" : "#";
  await page.goto(`${p}${sep}token=${token}`);
}

async function clean(page: Page) {
  await expect(page.locator("body")).not.toContainText(/\bNaN\b|\bInfinity\b|undefined|arrives in Phase/);
}

/** A one-page PDF with selectable text (Helvetica, uncompressed), built by hand so the test needs no file. */
function pdfWith(lines: string[]): Buffer {
  const text = lines.map((l, i) => `BT /F1 12 Tf 72 ${720 - i * 18} Td (${l.replace(/[()\\]/g, "")}) Tj ET`).join("\n");
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    `<< /Length ${Buffer.byteLength(text)} >>\nstream\n${text}\nendstream`,
  ];
  let body = "%PDF-1.4\n";
  const offsets: number[] = [];
  objects.forEach((o, i) => {
    offsets.push(Buffer.byteLength(body));
    body += `${i + 1} 0 obj\n${o}\nendobj\n`;
  });
  const xref = Buffer.byteLength(body);
  body += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n${offsets.map((o) => `${String(o).padStart(10, "0")} 00000 n \n`).join("")}`;
  body += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return Buffer.from(body, "latin1");
}

test("documents: add a PDF, find it with full-text search, open its page, delete it", async ({ page }) => {
  // Letters only: the full-text index treats digits as word breaks, so "word123" and "word456" would be the same word.
  const word = `zephyrite${[...String(Date.now() % 1_000_000)].map((d) => "abcdefghij"[Number(d)]).join("")}`;
  await open(page, "/documents");
  await expect(page.getByRole("heading", { name: "Documents & AI" })).toBeVisible();
  await page.locator('input[type="file"]').setInputFiles({
    name: `e2e-notes-${word}.pdf`, mimeType: "application/pdf",
    // More than 200 characters: a page with less selectable text than that is treated as a scan.
    buffer: pdfWith([`Management expects ${word} demand to grow next year.`, "Capex will stay at Rs 400 crore.", "Margins were steady this quarter.",
      "The order book stood at a record level and execution remained on schedule.", "Working capital days improved over the year.",
      "No change to the dividend policy was announced on the call."]),
  });
  await expect(page.getByText(/→ .* · 1 pages/)).toBeVisible({ timeout: 30_000 });
  await page.getByRole("tab", { name: "Search" }).click();
  await page.getByLabel("Search documents").fill(word);
  await expect(page.getByText(/1 passage, best match first/)).toBeVisible({ timeout: 15_000 });
  await expect(page.locator("mark").filter({ hasText: word }).first()).toBeVisible();
  await page.getByText(/page 1/).first().locator("xpath=preceding-sibling::button[1]").click();
  await expect(page.getByText("Page 1 of 1")).toBeVisible();
  await expect(page.getByText(/Capex will stay at Rs 400 crore/)).toBeVisible();
  await clean(page);
  await page.getByRole("tab", { name: "Library" }).click();
  const row = page.getByRole("row").filter({ hasText: `e2e-notes-${word}.pdf` });
  await row.getByRole("button", { name: /Remove from the library/ }).click();
  await row.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(page.getByRole("row").filter({ hasText: `e2e-notes-${word}.pdf` })).toHaveCount(0);
});

test("technicals: a stock's levels, gaps and breakouts, and the market scan", async ({ page }) => {
  await open(page, "/technicals?id=RELIANCE&tab=stock");
  await expect(page.getByText("Support and resistance").first()).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText("Opening gaps").first()).toBeVisible();
  await expect(page.getByText("Moving-average crossovers").first()).toBeVisible();
  await clean(page);
  await page.getByRole("tab", { name: "Market scan" }).click();
  await expect(page.getByText("RSI extremes").first()).toBeVisible({ timeout: 20_000 });
  await clean(page);
});

test("screener: a draft from the assistant fills the box and is not run", async ({ page }) => {
  await open(page, "/screener?draft=ROCE%20%3E%2025%20AND%20Debt%20to%20equity%20%3C%200.3");
  await expect(page.getByLabel("Describe the screen in plain English")).toBeVisible();
  await expect(page.locator("main")).toContainText("ROCE > 25 AND Debt to equity < 0.3");
  await page.waitForTimeout(1500);
  await expect(page.locator("main")).not.toContainText(/\d+ match(es)? of [\d,]+ securities/);
});

test("company: Documents and Notes tabs work; a note is added and deleted", async ({ page }) => {
  await open(page, "/company/RELIANCE?tab=documents");
  await expect(page.getByText("Filings on the exchange")).toBeVisible();
  await expect(page.getByText(/Ask about Reliance/)).toBeVisible();
  await page.getByRole("tab", { name: "Notes" }).click();
  await page.getByRole("button", { name: "New note" }).click();
  const text = `E2E thesis ${Date.now()}`;
  await page.getByRole("textbox", { name: "Note" }).fill(text);
  await page.getByRole("button", { name: "Save note" }).click();
  await expect(page.getByText(text)).toBeVisible();
  const card = page.locator("section").filter({ hasText: text });
  await card.getByRole("button", { name: "Delete note" }).click();
  await card.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(page.getByText(text)).toHaveCount(0);
  await clean(page);
});

test("settings: the local AI engine and Excel templates", async ({ page }) => {
  await open(page, "/settings");
  await expect(page.getByText("AI assistant", { exact: true })).toBeVisible();
  await expect(page.getByText(/runs on this Mac|Ollama/).first()).toBeVisible();
  await expect(page.getByText("Excel templates", { exact: true })).toBeVisible();
  await clean(page);
});

test("banks: annual results go back before XBRL (from the exchange's results viewer)", async ({ page }) => {
  await open(page, "/company/SBIN?tab=financials");
  await expect(page.getByText(/bank \/ NBFC layout/)).toBeVisible({ timeout: 20_000 });
  await expect(page.locator("main")).toContainText(/MAR 2012|Mar 2012/);           // XBRL starts in FY2019
  await expect(page.getByText("Interest earned").first()).toBeVisible();
  await clean(page);
});

test("screener: a screen as of a past date uses that day's market and says how much data it had", async ({ page }) => {
  await open(page, "/screener?q=Market%20Cap%20%3E%2050000%20AND%20PE%20%3C%2030");
  await expect(page.locator("main")).toContainText(/\d+ matches? of [\d,]+ securities/, { timeout: 15_000 });
  await page.getByLabel("Screen as of a past date").fill("2022-03-31");
  await expect(page.getByText("Point in time: the market as of 31 Mar 2022")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText(/Companies with a value on that date/)).toBeVisible();
  await expect(page.locator("main")).toContainText(/end-of-day data, 31 Mar 2022/);
  await page.getByRole("button", { name: "Back to today" }).click();
  await expect(page.getByText(/Point in time/)).toHaveCount(0);
  await clean(page);
});
