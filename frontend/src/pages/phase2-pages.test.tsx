/**
 * Render tests for the Phase 2 pages (Valuation Lab, Sectors, News & Filings) and the two new
 * Data Management jobs, against payloads captured from the real backend and trimmed (__fixtures__).
 * They check what is sent to the API (fractions, not percentages), that results and messages
 * render, that missing values show "—", and that links go where they say.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRootRoute, createRoute, createRouter, Outlet, RouterProvider } from "@tanstack/react-router";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import dataJobs from "./__fixtures__/data_jobs.json";
import dcf from "./__fixtures__/dcf_reliance.json";
import formulas from "./__fixtures__/formulas.json";
import pbRoe from "./__fixtures__/model_pb_roe_hdfcbank.json";
import fields from "./__fixtures__/screener_fields.json";
import sectorIt from "./__fixtures__/sector_it.json";
import sectorStages from "./__fixtures__/sector_stages.json";
import sectors from "./__fixtures__/sectors.json";
import timeline from "./__fixtures__/timeline.json";
import hdfcbank from "./__fixtures__/valuation_hdfcbank.json";
import reliance from "./__fixtures__/valuation_reliance.json";
import { DataManagement } from "./DataManagement";
import { NewsFilings } from "./NewsFilings";
import { Sectors } from "./Sectors";
import { ValuationLab } from "./ValuationLab";

const RELIANCE = "INE002A01018";
const NO_LIMIT = "The discount rate must be above the terminal growth rate, or the value has no limit.";

interface Call { url: string; path: string; method: string; body: any }
interface Reply { status?: number; body: unknown }

let calls: Call[] = [];
let saved: Record<string, unknown>[] = [];
let override: ((c: Call) => Reply | undefined) | null = null;

class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}

function respond(c: Call): Reply {
  const custom = override?.(c);
  if (custom) return custom;
  const { path, method, body } = c;
  if (path.endsWith("/api/formulas")) return { body: formulas };
  if (path.endsWith("/api/screener/fields")) return { body: fields };
  if (path.endsWith("/api/watchlists")) return { body: { watchlists: [{ id: 3, name: "Core holdings", color: null, position: 0, columns: null, items: 4 }] } };
  if (path.endsWith("/api/search")) {
    return { body: { securities: [{ isin: RELIANCE, symbol: "RELIANCE", name: "Reliance Industries Limited", exchange: "NSE", bse_code: null, industry: null, market_cap: null, price: null, status: "active", instrument: "equity", brand: null }], pages: [], screens: [] } };
  }
  // ---- valuation
  if (path.endsWith("/valuation/dcf")) {
    if (body.inputs.discount_rate <= body.inputs.terminal_growth) return { status: 422, body: { detail: NO_LIMIT } };
    return { body: { ...dcf, method: body.method, inputs: body.inputs } };
  }
  if (path.endsWith("/valuation/model")) {
    if (body.method === "pb_roe") return { body: { ...pbRoe, inputs: body.params } };
    return { body: { ...pbRoe, method: body.method, inputs: body.params, value_per_share: null, margin_of_safety: null, reason: "book value per share is missing" } };
  }
  if (path.endsWith("/api/valuation/snapshots")) {
    if (method === "POST") {
      saved = [{ id: saved.length + 1, ...body, created_at: "2026-12-15T10:30:00+05:30", symbol: "RELIANCE", company: "Reliance Industries Limited" }, ...saved];
      return { body: { id: saved.length } };
    }
    return { body: { snapshots: saved } };
  }
  if (/\/api\/valuation\/snapshots\/\d+$/.test(path) && method === "DELETE") {
    const id = Number(path.split("/").pop());
    saved = saved.filter((s) => s.id !== id);
    return { body: { deleted: true } };
  }
  if (path.endsWith("/api/company/NOFIN/valuation")) return { body: { available: false, reason: "No statements are loaded for this company yet, so nothing can be valued." } };
  if (path.endsWith("/api/company/HDFCBANK/valuation")) return { body: hdfcbank };
  if (/\/api\/company\/[^/]+\/valuation$/.test(path)) return { body: reliance };
  // ---- sectors
  if (path.endsWith("/api/sectors")) return { body: sectors };
  if (path.endsWith("/api/sector-stages")) return { body: sectorStages };
  if (path.endsWith("/api/sectors/Information%20Technology")) return { body: sectorIt };
  if (path.includes("/api/sectors/")) return { body: { available: false, reason: "No companies are classified under 'Nowhere'." } };
  // ---- news and filings
  if (path.endsWith("/api/timeline")) {
    const category = new URL(c.url, "http://x").searchParams.get("category");
    return { body: category ? { ...timeline, items: timeline.items.filter((i) => i.category === category) } : timeline };
  }
  if (path.endsWith("/api/news")) {
    return { body: {
      items: [{ title: "Test headline (fixture, not a real article)", link: "https://example.com/markets/test-headline", publisher: "Example Wire", feed: "Example markets", at: "2026-12-14T09:30:00Z" }],
      feeds: ["Example markets", "Example economy"], errors: ["Example economy: did not answer (FetchError)"], source: "Publisher RSS feeds (headlines and links only)",
    } };
  }
  // ---- data management
  if (path.endsWith("/api/data/jobs")) return { body: dataJobs };
  if (path.includes("/api/data/jobs/") && method === "POST") return { body: { name: path.split("/").pop(), status: "queued" } };
  if (path.endsWith("/api/data/overview")) return { body: { sources: [], providers: [], last_runs: {}, labels: {}, data_dir: "", schedule: "" } };
  if (path.endsWith("/api/data/quality")) return { body: { checks: [], checked_at: "2026-12-15T04:00:00Z" } };
  if (path.endsWith("/api/data/quarantine")) return { body: { rows: [], summary: [] } };
  if (path.endsWith("/api/data/runs")) return { body: { runs: [] } };
  return { body: {} };
}

let router: ReturnType<typeof createRouter>;

function mount(path: string) {
  const root = createRootRoute({ component: () => <Outlet /> });
  const text = (v: unknown) => (typeof v === "string" ? v : undefined);
  const int = (v: unknown) => (v !== undefined && Number.isFinite(Number(v)) ? Number(v) : undefined);
  const routes = [
    createRoute({ getParentRoute: () => root, path: "/valuation", component: ValuationLab, validateSearch: (s: Record<string, unknown>) => ({ id: text(s.id) }) }),
    createRoute({ getParentRoute: () => root, path: "/sectors", component: Sectors, validateSearch: (s: Record<string, unknown>) => ({ name: text(s.name), view: text(s.view) }) }),
    createRoute({ getParentRoute: () => root, path: "/news", component: NewsFilings, validateSearch: (s: Record<string, unknown>) => ({ list: int(s.list), category: text(s.category) }) }),
    createRoute({ getParentRoute: () => root, path: "/data", component: DataManagement }),
    createRoute({ getParentRoute: () => root, path: "/company/$id", component: () => <div>company page</div>, validateSearch: (s: Record<string, unknown>) => ({ tab: text(s.tab) }) }),
    createRoute({ getParentRoute: () => root, path: "/", component: () => null }),
  ];
  router = createRouter({ routeTree: root.addChildren(routes), history: createMemoryHistory({ initialEntries: [path] }) });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        {/* eslint-disable-next-line @typescript-eslint/no-explicit-any */}
        <RouterProvider router={router as any} />
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

const callsTo = (suffix: string, method = "POST") => calls.filter((c) => c.path.endsWith(suffix) && c.method === method);
const last = <T,>(list: T[]): T => list[list.length - 1];
const field = (label: string) => screen.getByLabelText(label) as HTMLInputElement;
const SLOW = { timeout: 4000 };

const sizes: Record<string, PropertyDescriptor | undefined> = {};
beforeAll(() => {
  // jsdom lays nothing out; give elements a size so the virtualised tables render their rows.
  for (const [key, value] of [["clientHeight", 900], ["clientWidth", 1400], ["offsetHeight", 900], ["offsetWidth", 1400]] as const) {
    sizes[key] = Object.getOwnPropertyDescriptor(HTMLElement.prototype, key);
    Object.defineProperty(HTMLElement.prototype, key, { configurable: true, get: () => value });
  }
});
afterAll(() => {
  for (const [key, d] of Object.entries(sizes)) {
    if (d) Object.defineProperty(HTMLElement.prototype, key, d);
    else delete (HTMLElement.prototype as unknown as Record<string, unknown>)[key];
  }
});
beforeEach(() => {
  calls = [];
  saved = [];
  override = null;
  vi.stubGlobal("ResizeObserver", RO);
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const call: Call = { url, path: url.split("?")[0], method: init?.method ?? "GET", body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined };
    calls.push(call);
    const reply = respond(call);
    return new Response(JSON.stringify(reply.body), { status: reply.status ?? 200, headers: { "Content-Type": "application/json" } });
  }));
  localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Valuation Lab", () => {
  it("pre-fills the DCF form from the summary and posts edited inputs as fractions", async () => {
    mount("/valuation?id=RELIANCE");
    expect(await screen.findByRole("heading", { name: "Reliance Industries Limited" })).toBeInTheDocument();
    expect(screen.getByText(reliance.disclaimer)).toBeInTheDocument();                 // always visible
    expect(screen.getByText("14 Dec 2026")).toBeInTheDocument();                       // data date
    expect(screen.getByText("Consolidated")).toBeInTheDocument();
    expect(screen.getByText("nse_results, nse_xbrl, yahoo")).toBeInTheDocument();

    // Fractions from the API are shown as percentages; the share count in crore.
    expect(field("EBITDA margin (%)")).toHaveValue("18.77");
    expect(field("Tax rate (%)")).toHaveValue("24.66");
    expect(field("Capital expenditure, % of sales (%)")).toHaveValue("14.14");
    expect(field("WACC (discount rate) (%)")).toHaveValue("12");
    expect(field("Terminal growth (%)")).toHaveValue("5");
    expect(field("Stage 1 (years)")).toHaveValue("5");
    expect(screen.getAllByLabelText("Sales growth a year (%)").map((e) => (e as HTMLInputElement).value)).toEqual(["6.4", "5.7"]);
    expect(field("Net debt (Rs crore)")).toHaveValue("203229");
    expect(field("Shares outstanding (crore)")).toHaveValue("1353.2538722");
    expect(screen.queryByLabelText("Interest a year (Rs crore)")).toBeNull();          // FCFE only
    expect(screen.getByText(/12% WACC and 13% cost of equity are starting points/)).toBeInTheDocument();
    expect(screen.getByText("3 year average for margins and investment")).toBeInTheDocument();

    // The first calculation uses the history-based inputs exactly as the API sent them.
    await waitFor(() => expect(callsTo("/valuation/dcf").length).toBe(1), SLOW);
    expect(callsTo("/valuation/dcf")[0].url).toBe(`/api/company/${RELIANCE}/valuation/dcf`);
    expect(callsTo("/valuation/dcf")[0].body).toEqual({ method: "fcff", inputs: reliance.prefill.inputs });

    // Editing a percentage posts a fraction after the debounce; everything else is untouched.
    fireEvent.change(field("Capital expenditure, % of sales (%)"), { target: { value: "9" } });
    await waitFor(() => expect(callsTo("/valuation/dcf").length).toBe(2), SLOW);
    expect(last(callsTo("/valuation/dcf")).body).toEqual({ method: "fcff", inputs: { ...reliance.prefill.inputs, capex_pct: 0.09 } });

    // Add a stage, then switch to FCFE: the method changes and the equity-only inputs appear.
    fireEvent.click(screen.getByRole("button", { name: /Add a stage/ }));
    fireEvent.change(field("Stage 3 (years)"), { target: { value: "3" } });
    fireEvent.change(last(screen.getAllByLabelText("Sales growth a year (%)")), { target: { value: "5.25" } });
    fireEvent.click(screen.getByRole("radio", { name: "DCF (FCFE)" }));
    expect(field("Cost of equity (discount rate) (%)")).toHaveValue("12");
    expect(field("Interest a year (Rs crore)")).toHaveValue("30016");
    expect(field("Net debt (Rs crore)")).toBeDisabled();
    fireEvent.change(field("Reinvestment funded by debt (%)"), { target: { value: "25" } });
    await waitFor(() => expect(last(callsTo("/valuation/dcf")).body.method).toBe("fcfe"), SLOW);
    await waitFor(() => expect(last(callsTo("/valuation/dcf")).body.inputs.debt_funding).toBe(0.25), SLOW);
    expect(last(callsTo("/valuation/dcf")).body.inputs.stages).toEqual([[5, 0.064], [5, 0.057], [3, 0.0525]]);

    // Reset puts the history-based inputs back.
    fireEvent.click(screen.getByRole("button", { name: /Reset to history-based inputs/ }));
    expect(field("Capital expenditure, % of sales (%)")).toHaveValue("14.14");
    expect(screen.queryByLabelText("Stage 3 (years)")).toBeNull();
  });

  it("renders the result: value per share, bridge, scenarios, sensitivity centre and the reverse DCF sentence", async () => {
    mount("/valuation?id=RELIANCE");
    const centre = await screen.findByRole("cell", { name: /₹655\.25.*your inputs/ }, SLOW);
    expect(centre.className).toContain("outline-accent");                              // highlighted, and labelled for screen readers
    expect(screen.getAllByText("₹655.25").length).toBeGreaterThanOrEqual(3);            // headline, bridge, base case
    expect(screen.getAllByText("₹1,283.70").length).toBeGreaterThan(0);                 // against the last close
    expect(screen.getByText(/−95\.9%/)).toBeInTheDocument();                           // margin of safety: signed, with an arrow
    expect(screen.getByText(/−95\.9%/).textContent).toContain("▼");
    expect(screen.getByText("today's price is above this estimate")).toBeInTheDocument();

    const bridge = screen.getByRole("table", { name: "From cash flows to value per share" });
    expect(within(bridge).getByRole("row", { name: /Enterprise value/ }).textContent).toContain("₹12.78 L Cr");
    expect(within(bridge).getByRole("row", { name: /Net debt/ }).textContent).toContain("₹2.03 L Cr");
    expect(within(bridge).getByRole("row", { name: /Equity value/ }).textContent).toContain("₹8.87 L Cr");
    expect(screen.getByText("53%")).toBeInTheDocument();                               // share of value from the terminal value
    expect(screen.queryByText(/More than three quarters of this estimate/)).toBeNull();

    expect(screen.getByText("Today's price assumes sales growth of 19.1% a year for the first 5 years.")).toBeInTheDocument();
    expect(screen.getByText("₹224.38")).toBeInTheDocument();                           // bear
    expect(screen.getByText("₹1,416.42")).toBeInTheDocument();                         // bull
    expect(screen.getByText("−3.0 pts a year")).toBeInTheDocument();

    const grid = screen.getByRole("table", { name: /each discount rate \(rows\) and terminal growth \(columns\)/ });
    expect(within(grid).getAllByRole("columnheader").map((h) => h.textContent)).toEqual([expect.stringContaining("WACC"), "4.0%", "4.5%", "5.0%", "5.5%", "6.0%"]);
    expect(within(grid).getAllByRole("rowheader").map((h) => h.textContent)).toEqual(["10.0%", "11.0%", "12.0%", "13.0%", "14.0%"]);
    expect(within(grid).getAllByRole("cell")).toHaveLength(25);

    const years = screen.getByRole("table", { name: /Year-by-year forecast/ });
    expect(within(years).getByRole("row", { name: /^1 / }).textContent).toContain("12,90,449");   // sales, Rs crore, Indian grouping
    expect(document.body.textContent).not.toMatch(/NaN|Infinity|undefined/);
  });

  it("shows “—” for sensitivity cells with no value, warns in words about a heavy terminal value, and shows the API's warning", async () => {
    const values = dcf.sensitivity.values.map((row) => [...row]) as (number | null)[][];
    values[0][4] = null;
    override = (c) => (c.path.endsWith("/valuation/dcf")
      ? { body: { ...dcf, terminal_share: 0.82, sensitivity: { ...dcf.sensitivity, values }, warning: "With these assumptions the forecast cash flows are worth less than the company's debt.", reverse: { implied_growth: null, reason: "no growth rate between -50% and +100% a year explains this price with these assumptions" } } }
      : undefined);
    mount("/valuation?id=RELIANCE");
    const grid = await screen.findByRole("table", { name: /each discount rate/ }, SLOW);
    const cells = within(grid).getAllByRole("cell");
    expect(cells[4].textContent).toBe("—");
    expect(within(cells[4]).getByTitle(/discount rate must be above the terminal growth/)).toBeInTheDocument();
    expect(screen.getByText(/More than three quarters of this estimate rests on the terminal value/)).toBeInTheDocument();
    expect(screen.getByText(/worth less than the company's debt/)).toBeInTheDocument();
    expect(screen.getByText(/No single growth rate explains today's price: no growth rate between -50% and \+100%/)).toBeInTheDocument();
  });

  it("shows the API's 422 message beside the form and keeps the last good result, dimmed", async () => {
    mount("/valuation?id=RELIANCE");
    await screen.findByRole("cell", { name: /your inputs/ }, SLOW);
    expect(document.querySelector("[data-stale]")).toBeNull();
    fireEvent.change(field("WACC (discount rate) (%)"), { target: { value: "4" } });
    const alert = await screen.findByRole("alert", {}, SLOW);
    expect(alert.textContent).toContain(NO_LIMIT);
    expect(last(callsTo("/valuation/dcf")).body.inputs.discount_rate).toBe(0.04);
    expect(screen.getAllByText("₹655.25").length).toBeGreaterThan(0);                   // last good figures stay on screen
    expect(document.querySelector("[data-stale]")).not.toBeNull();
    expect(screen.getByRole("button", { name: /Save/ })).toBeDisabled();               // nothing current to save

    // A field that is not a number is caught before anything is sent.
    const sent = callsTo("/valuation/dcf").length;
    fireEvent.change(field("WACC (discount rate) (%)"), { target: { value: "" } });
    expect((await screen.findByRole("alert")).textContent).toContain("Enter a number for the discount rate");
    await new Promise((r) => setTimeout(r, 450));
    expect(callsTo("/valuation/dcf").length).toBe(sent);

    // Back to a workable rate: the message goes and the result is current again.
    fireEvent.change(field("WACC (discount rate) (%)"), { target: { value: "12" } });
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull(), SLOW);
    await waitFor(() => expect(document.querySelector("[data-stale]")).toBeNull(), SLOW);
  });

  it("offers a lender only its own methods, shows the DCF note, and posts model params as fractions", async () => {
    mount("/valuation?id=HDFCBANK");
    expect(await screen.findByRole("heading", { name: "HDFC Bank Limited" })).toBeInTheDocument();
    expect(screen.getByText(hdfcbank.dcf_note)).toBeInTheDocument();
    expect(screen.getAllByRole("radio").map((r) => r.textContent)).toEqual(["Residual income", "P/B justified by ROE", "Dividend discount"]);
    expect(screen.queryByRole("radio", { name: /DCF/ })).toBeNull();
    expect(screen.queryByLabelText("EBITDA margin (%)")).toBeNull();                    // no DCF form
    expect(screen.queryByRole("button", { name: /Reset to history-based inputs/ })).toBeNull();
    expect(callsTo("/valuation/dcf")).toHaveLength(0);

    // Residual income starts from the bank's own ROE; percentages are sent as fractions, years as integers.
    expect(field("Return on equity (%)")).toHaveValue("14.02");
    await waitFor(() => expect(callsTo("/valuation/model").length).toBe(1), SLOW);
    expect(callsTo("/valuation/model")[0].body).toEqual({ method: "residual_income", params: { roe: 0.1402, discount_rate: 0.13, years: 10, payout: 0.2, terminal_growth: 0 } });
    expect(await screen.findByText(/No value can be worked out: book value per share is missing/)).toBeInTheDocument();   // null stays "—" with its reason

    fireEvent.click(screen.getByRole("radio", { name: "P/B justified by ROE" }));
    expect((await screen.findAllByText("₹441.39", {}, SLOW)).length).toBeGreaterThan(0);
    expect(last(callsTo("/valuation/model")).body).toEqual({ method: "pb_roe", params: { roe: 0.1402, discount_rate: 0.13, growth: 0.05 } });
    expect(screen.getByText(/−98\.2%/)).toBeInTheDocument();
    expect(screen.getByText("₹391.44")).toBeInTheDocument();                           // book value per share the model used

    // A blank field is left out, so the model's own default applies.
    fireEvent.change(field("Long-run growth (%)"), { target: { value: "" } });
    await waitFor(() => expect(last(callsTo("/valuation/model")).body).toEqual({ method: "pb_roe", params: { roe: 0.1402, discount_rate: 0.13 } }), SLOW);

    // History and peers come from the summary.
    expect(screen.getByText(/19\.6%|20th percentile of its own history/)).toBeInTheDocument();
    const peers = screen.getByRole("table", { name: /implied by the peer median/ });
    expect(within(peers).getByRole("row", { name: /^P\/B/ }).textContent).toContain("₹435.80");
    expect(screen.getByRole("link", { name: /Band charts on the company page/ })).toHaveAttribute("href", "/company/INE040A01034?tab=valuation");
  });

  it("saves the estimate with the right body, then loads it back and deletes it", async () => {
    mount("/valuation?id=RELIANCE");
    await screen.findByRole("cell", { name: /your inputs/ }, SLOW);
    expect(await screen.findByText("Nothing saved for this company yet.")).toBeInTheDocument();
    expect(callsTo("/api/valuation/snapshots", "GET")[0].url).toBe(`/api/valuation/snapshots?isin=${RELIANCE}`);

    fireEvent.change(screen.getByLabelText("Name for this valuation"), { target: { value: "Cautious case" } });
    const save = screen.getByRole("button", { name: /Save/ });
    await waitFor(() => expect(save).toBeEnabled(), SLOW);
    fireEvent.click(save);
    await waitFor(() => expect(callsTo("/api/valuation/snapshots")).toHaveLength(1), SLOW);
    expect(callsTo("/api/valuation/snapshots")[0].body).toEqual({
      isin: RELIANCE, method: "fcff", name: "Cautious case", inputs: reliance.prefill.inputs,
      result: {
        value_per_share: dcf.value_per_share, equity_value: dcf.equity_value, enterprise_value: dcf.enterprise_value,
        margin_of_safety: dcf.margin_of_safety, terminal_share: dcf.terminal_share,
      },
      price: 1283.7, data_as_of: "2026-12-14",
    });

    // The saved row appears; change the form, then load the saved inputs back.
    const row = (await screen.findByText("Cautious case", {}, SLOW)).closest("tr") as HTMLElement;
    expect(row.textContent).toContain("₹655.25");
    expect(row.textContent).toContain("₹1,283.70");
    fireEvent.change(field("EBITDA margin (%)"), { target: { value: "30" } });
    fireEvent.click(within(row).getByRole("button", { name: /Load Cautious case/ }));
    expect(field("EBITDA margin (%)")).toHaveValue("18.77");

    fireEvent.click(within(row).getByRole("button", { name: /Delete Cautious case/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
    await waitFor(() => expect(callsTo("/api/valuation/snapshots/1", "DELETE")).toHaveLength(1), SLOW);
    expect(await screen.findByText("Nothing saved for this company yet.", {}, SLOW)).toBeInTheDocument();
  });

  it("without a company: a picker that searches by name and the list of all saved valuations", async () => {
    saved = [{ id: 7, isin: RELIANCE, method: "fcff", name: "Base view", inputs: reliance.prefill.inputs, result: { value_per_share: dcf.value_per_share, margin_of_safety: dcf.margin_of_safety }, price: 1283.7, data_as_of: "2026-12-14", created_at: "2026-12-15T10:30:00+05:30", symbol: "RELIANCE", company: "Reliance Industries Limited" }];
    mount("/valuation");
    const row = (await screen.findByText("Base view")).closest("tr") as HTMLElement;
    expect(callsTo("/api/valuation/snapshots", "GET")[0].url).toBe("/api/valuation/snapshots");
    expect(row.textContent).toContain("DCF (FCFF)");
    expect(row.textContent).toContain("₹655.25");
    expect(row.textContent).toContain("₹1,283.70");
    expect(row.textContent).toContain("15 Dec 2026");
    expect(within(row).getByRole("link", { name: /RELIANCE/ })).toHaveAttribute("href", `/valuation?id=${RELIANCE}`);

    fireEvent.change(screen.getByRole("combobox", { name: "Choose a company to value" }), { target: { value: "reli" } });
    const option = await screen.findByRole("option", { name: /RELIANCE/ }, SLOW);
    expect(callsTo("/api/search", "GET")[0].url).toBe("/api/search?q=reli");
    fireEvent.mouseDown(option);
    expect(await screen.findByRole("heading", { name: "Reliance Industries Limited" })).toBeInTheDocument();
    expect(router.state.location.search).toEqual({ id: RELIANCE });
  });

  it("says why when a company cannot be valued", async () => {
    mount("/valuation?id=NOFIN");
    expect(await screen.findByText("No statements are loaded for this company yet, so nothing can be valued.")).toBeInTheDocument();
    expect(callsTo("/valuation/dcf")).toHaveLength(0);
  });

  it("never uses the words buy, sell or target in its own wording", async () => {
    mount("/valuation?id=RELIANCE");
    await screen.findByRole("cell", { name: /your inputs/ }, SLOW);
    // The disclaimer is the API's own sentence ("... not a target price"); everything else is ours.
    const ours = (document.body.textContent ?? "").split(reliance.disclaimer).join(" ");
    expect(ours).not.toMatch(/\b(buy|sell|target)\b/i);
  });
});

describe("Sectors", () => {
  it("prints a signed number in every heatmap cell, switches to returns versus the market, and opens a sector", async () => {
    mount("/sectors");
    const heat = await screen.findByRole("table", { name: /^Sector return by period/ });
    expect(screen.getByText("14 Dec 2026")).toBeInTheDocument();
    const fin = within(heat).getByRole("row", { name: /^Financial Services/ });
    expect(within(fin).getAllByRole("cell").map((c) => c.textContent)).toEqual(["−0.07%", "+0.48%", "+1.59%", "+8.94%", "+10.49%", "+6.24%"]);
    const market = within(heat).getByRole("row", { name: /^All classified companies/ });
    expect(within(market).getAllByRole("cell").map((c) => c.textContent)).toEqual(["−0.07%", "−0.16%", "+1.07%", "+4.86%", "+9.48%", "+10.27%"]);
    const nifty = within(heat).getByRole("row", { name: /^Nifty 500 index/ });
    expect(within(nifty).getAllByRole("cell")[0].textContent).toBe("—");               // no one-day figure published: dash, not 0
    expect(screen.getByText(sectors.note)).toBeInTheDocument();
    expect(screen.getByText(`Source: ${sectors.source}.`)).toBeInTheDocument();

    // The sortable table: a sector with too few companies shows "—" for its medians.
    const grid = screen.getByRole("grid");
    expect(within(grid).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(
      ["Sector", "Companies", "Market cap", "Median P/E", "Sector P/E", "Median P/B", "ROE", "ROCE", "Sales growth", "Profit growth", "Debt to equity", "Above 200-day avg", "Score"]);
    const forest = within(grid).getByRole("link", { name: "Forest Materials" }).closest("[role=row]") as HTMLElement;
    expect(within(forest).getAllByRole("gridcell").slice(3).every((c) => c.textContent === "—")).toBe(true);
    const finRow = within(grid).getByRole("link", { name: "Financial Services" }).closest("[role=row]") as HTMLElement;
    expect(within(finRow).getAllByRole("gridcell").map((c) => c.textContent).slice(1, 5)).toEqual(["118", "₹119.14 L Cr", "16.98", "15.77"]);

    // Versus the market doubles as the rotation view, ranked for the chosen period.
    fireEvent.click(screen.getByRole("radio", { name: "Versus the market" }));
    const rel = screen.getByRole("table", { name: /^Sector return minus the market's return/ });
    expect(within(within(rel).getByRole("row", { name: /^Financial Services/ })).getAllByRole("cell").map((c) => c.textContent)[3]).toBe("+4.09%");
    expect(within(within(rel).getByRole("row", { name: /^Capital Goods/ })).getAllByRole("cell").map((c) => c.textContent)[3]).toBe("−9.38%");
    fireEvent.click(within(rel).getByRole("button", { name: "1Y" }));
    expect(screen.getByText("Sector rotation: 1 year return versus the market")).toBeInTheDocument();
    const ranked = within(screen.getByRole("list")).getAllByRole("listitem").map((li) => li.textContent);
    expect(ranked[0]).toMatch(/^Capital Goods.*▲ \+17\.54%$/);                          // best first, arrow and sign printed
    expect(last(ranked)).toMatch(/^Information Technology.*▼ −22\.98%$/);
    expect(document.body.textContent).not.toMatch(/NaN|Infinity|undefined/);

    fireEvent.click(within(rel).getByRole("link", { name: "Information Technology" }));
    expect(await screen.findByRole("heading", { name: "Information Technology" })).toBeInTheDocument();
    expect(router.state.location.search).toEqual({ name: "Information Technology" });
    expect(calls.some((c) => c.url === "/api/sectors/Information%20Technology")).toBe(true);
  });

  it("shows each sector's stage and chart, filters by stage, finds a stock and lists a group's companies", async () => {
    mount("/sectors?view=stages");
    expect(await screen.findByRole("heading", { name: "Sector stages" })).toBeInTheDocument();
    await screen.findByRole("region", { name: "Healthcare" });
    const names = () => screen.getAllByRole("region").map((r) => r.getAttribute("aria-label"));
    expect(names()).toEqual(["Healthcare", "Capital Goods", "Metals & Mining", "Information Technology", "Too new (test row)"]);
    const health = screen.getByRole("region", { name: "Healthcare" });
    const h = sectorStages.groups[0];
    expect(health.textContent).toContain(`2 · Advancing ${h.weeks}w`);
    expect(health.textContent).toContain(`+${(h.return_pct as number).toFixed(2)}%`);
    expect(within(health).getByRole("img", { name: /^Healthcare .* Nifty 500 .* both 100 on/ })).toBeInTheDocument();
    const fresh = screen.getByRole("region", { name: "Too new (test row)" });
    expect(fresh.textContent).toContain("No stage");
    expect(within(fresh).getByTitle(/Fewer than three of its companies/).textContent).toBe("—");       // missing, not zero

    const filter = screen.getByRole("group", { name: "Filter by stage" });
    fireEvent.click(within(filter).getByRole("button", { name: /^4 · Declining 1$/ }));
    expect(names()).toEqual(["Metals & Mining"]);
    fireEvent.click(within(filter).getByRole("button", { name: "Clear" }));
    fireEvent.change(screen.getByLabelText("Find a group or stock"), { target: { value: sectorStages.groups[1].members[0].symbol } });
    expect(names()).toEqual(["Capital Goods"]);
    fireEvent.click(screen.getByRole("button", { name: /companies$/ }));
    const dialog = await screen.findByRole("dialog", { name: "Capital Goods" });
    expect(within(dialog).getAllByRole("link")).toHaveLength(3);
    fireEvent.click(within(dialog).getByRole("button", { name: "Close" }));

    fireEvent.click(screen.getByRole("radio", { name: "Industries" }));
    await waitFor(() => expect(calls.some((c) => c.url.includes("level=industry&weight=equal&period=1y"))).toBe(true));
    fireEvent.click(screen.getByRole("radio", { name: "Table" }));
    expect(await screen.findByRole("grid")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/NaN|Infinity|undefined/);
  });

  it("shows a sector's figures, sub-industries and a company table that links to each company", async () => {
    mount("/sectors?name=Information%20Technology");
    expect(await screen.findByRole("heading", { name: "Information Technology" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /All sectors/ })).toHaveAttribute("href", "/sectors");
    expect(await screen.findByText("Nifty IT against Nifty 500")).toBeInTheDocument();
    expect(screen.getByText(/Both lines are rebased to 100 on 9 Dec 2025/)).toBeInTheDocument();
    expect(screen.getByText("₹30.91 L Cr")).toBeInTheDocument();                       // sector market cap
    expect(screen.getByText("Software - Infrastructure")).toBeInTheDocument();

    const returns = screen.getByRole("table", { name: /Returns of the sector/ });
    expect(within(within(returns).getByRole("row", { name: /^This sector/ })).getAllByRole("cell").map((c) => c.textContent)).toEqual(
      ["−0.84%", "−1.51%", "+5.14%", "+15.52%", "+19.57%", "−12.71%"]);
    expect(within(within(returns).getByRole("row", { name: /^Nifty IT/ })).getAllByRole("cell")[0].textContent).toBe("—");

    const grid = await screen.findByRole("grid");
    // Column names come from the screener's field catalogue.
    expect(within(grid).getAllByRole("columnheader").map((h) => h.textContent).slice(0, 6)).toEqual(["Symbol", "Name", "Sub-industry", "Current Price", "Market Cap", "P/E"]);
    expect(within(grid).getByRole("link", { name: "TCS" })).toHaveAttribute("href", "/company/INE467B01029");
    expect(within(grid).getByRole("link", { name: "Tata Consultancy Services Limited" })).toHaveAttribute("href", "/company/INE467B01029");
    const infy = within(grid).getByRole("link", { name: "INFY" }).closest("[role=row]") as HTMLElement;
    const cells = within(infy).getAllByRole("gridcell").map((c) => c.textContent);
    expect(cells[3]).toBe("₹1,189.20");
    expect(cells[5]).toBe("—");                                                        // P/E not available: dash, never 0
    expect(cells).not.toContain("0");
    expect(screen.getByText(sectorIt.note)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/NaN|Infinity|undefined/);
  });

  it("explains an unknown sector instead of showing an empty page", async () => {
    mount("/sectors?name=Nowhere");
    expect(await screen.findByText("No companies are classified under 'Nowhere'.")).toBeInTheDocument();
  });
});

describe("News & Filings", () => {
  it("groups announcements by day with the subject, IST time, company link and the original document", async () => {
    mount("/news");
    const day = await screen.findByRole("heading", { name: /Mon, 14 Dec 2026/ });
    expect(day.textContent).toContain("4 announcements");
    expect(screen.getByRole("heading", { name: /Fri, 11 Dec 2026/ })).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 4 })).toHaveLength(2);                // one heading per day
    expect(callsTo("/api/timeline", "GET")[0].url).toBe("/api/timeline?days=30");
    expect(screen.getAllByText("Exchange broadcast time, IST.")).toHaveLength(1);         // said once
    expect(screen.getByText(/Source: NSE corporate announcements\./)).toBeInTheDocument();
    expect(screen.getByText(/Most recent announcement loaded: 14 Dec 2026, 20:06 IST/)).toBeInTheDocument();

    const item = screen.getByText("Change in Management").closest("li") as HTMLElement;
    expect(within(item).getByText("20:06")).toBeInTheDocument();
    expect(within(item).getByText("HDFC Bank Limited has informed the Exchange about change in Management")).toBeInTheDocument();   // the exchange's own words
    expect(within(item).getByText("Management change")).toBeInTheDocument();
    expect(within(item).getByRole("link", { name: /HDFCBANK/ })).toHaveAttribute("href", "/company/INE040A01034?tab=filings");
    expect(within(item).getByRole("link", { name: /Open original/ })).toHaveAttribute("href", timeline.items[0].link);

    // Long text is clamped until asked for.
    const long = screen.getByText("Press Release").closest("li") as HTMLElement;
    const more = within(long).getByRole("button", { name: "Show the full text" });
    expect(more).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(more);
    expect(within(long).getByRole("button", { name: "Show less" })).toHaveAttribute("aria-expanded", "true");
    expect(calls.some((c) => c.path.endsWith("/api/news"))).toBe(false);               // market news is not fetched until opened
  });

  it("keeps the category and watchlist in the URL and asks the API again when they change", async () => {
    mount("/news");
    const chip = await screen.findByRole("button", { name: /^Management change\s*5$/ });
    expect(screen.getByRole("button", { name: /^Other\s*39$/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^All kinds\s*57$/ })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(chip);
    await waitFor(() => expect(last(callsTo("/api/timeline", "GET")).url).toBe("/api/timeline?category=management&days=30"));
    await waitFor(() => expect(router.state.location.search).toEqual({ category: "management" }));
    await waitFor(() => expect(screen.getByRole("button", { name: /^Management change/ })).toHaveAttribute("aria-pressed", "true"));
    await waitFor(() => expect(screen.queryByText("General Updates")).toBeNull());
    expect(screen.getByText("Change in Management")).toBeInTheDocument();

    fireEvent.change(await screen.findByRole("combobox", { name: "Companies" }), { target: { value: "3" } });
    await waitFor(() => expect(last(callsTo("/api/timeline", "GET")).url).toBe("/api/timeline?watchlist=3&category=management&days=30"));
    expect(router.state.location.search).toEqual({ list: 3, category: "management" });

    fireEvent.click(screen.getByRole("radio", { name: "7 days" }));
    await waitFor(() => expect(last(callsTo("/api/timeline", "GET")).url).toBe("/api/timeline?watchlist=3&category=management&days=7"));
  });

  it("reads the filters from the URL and shows the API's note when nothing is loaded", async () => {
    override = (c) => (c.path.endsWith("/api/timeline")
      ? { body: { scope: "All companies", days: 30, items: [], categories: [], latest: null, source: "NSE corporate announcements", times: "Exchange broadcast time, IST.", note: "No announcements in this period. Run 'Fetch exchange announcements' from Data Management, or press Refresh on a company page." } }
      : undefined);
    mount("/news?list=3&category=results");
    expect(await screen.findByText(/Run 'Fetch exchange announcements' from Data Management/)).toBeInTheDocument();
    expect(callsTo("/api/timeline", "GET")[0].url).toBe("/api/timeline?watchlist=3&category=results&days=30");
    expect(screen.getByRole("link", { name: "Open Data Management" })).toHaveAttribute("href", "/data");
  });

  it("fetches market news only when that view is opened, with publisher, time, feeds and feed errors", async () => {
    mount("/news");
    await screen.findByRole("heading", { name: /Mon, 14 Dec 2026/ });
    fireEvent.click(screen.getByRole("radio", { name: "Market news" }));
    const headline = await screen.findByRole("link", { name: /Test headline/ });
    expect(headline).toHaveAttribute("href", "https://example.com/markets/test-headline");
    expect(callsTo("/api/news", "GET")).toHaveLength(1);
    expect(screen.getByText("Example Wire")).toBeInTheDocument();
    expect(screen.getByText("14 Dec 2026, 15:00 IST")).toBeInTheDocument();             // 09:30 UTC shown in IST
    expect(screen.getByText("Feeds: Example markets, Example economy.")).toBeInTheDocument();
    expect(screen.getByText("Example economy: did not answer (FetchError)")).toBeInTheDocument();
    expect(screen.getByText(/Source: Publisher RSS feeds \(headlines and links only\)\./)).toBeInTheDocument();
  });
});

describe("Data Management: Phase 2 jobs", () => {
  it("lists the NSE filings and announcements jobs with their notes and sends their parameters", async () => {
    mount("/data");
    expect(await screen.findByText("Load results, shareholding and pledge from NSE filings (XBRL)")).toBeInTheDocument();
    expect(screen.getByText("Fetch exchange announcements and credit ratings")).toBeInTheDocument();
    expect(screen.getByText(/about 30 requests per company at one a second, so roughly 25 minutes for 50 companies and several hours for 500/)).toBeInTheDocument();
    expect(screen.getByText(/can be stopped and resumed, and filings that are already loaded are never downloaded again/)).toBeInTheDocument();

    const universe = screen.getByLabelText("Companies to load filings for") as HTMLSelectElement;
    expect([...universe.options].map((o) => o.value)).toEqual(["Nifty 50", "Nifty 100", "Nifty 200", "Nifty 500", "Nifty Total Market"]);
    fireEvent.change(universe, { target: { value: "Nifty 200" } });
    fireEvent.click(screen.getByRole("button", { name: "Run: Load results, shareholding and pledge from NSE filings (XBRL)" }));
    await waitFor(() => expect(callsTo("/api/data/jobs/nse_filings")).toHaveLength(1));
    expect(callsTo("/api/data/jobs/nse_filings")[0].body).toEqual({ params: { universe: "Nifty 200" } });

    expect(screen.getByLabelText("Days of announcements to fetch")).toHaveValue("7");
    await waitFor(() => expect(screen.getByRole("button", { name: "Run: Fetch exchange announcements and credit ratings" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "Run: Fetch exchange announcements and credit ratings" }));
    await waitFor(() => expect(callsTo("/api/data/jobs/announcements")).toHaveLength(1));
    expect(callsTo("/api/data/jobs/announcements")[0].body).toEqual({ params: { days: 7 } });
  });
});
