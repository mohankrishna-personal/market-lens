/**
 * Render tests for the Compare page against payloads captured from the real backend
 * (__fixtures__/compare_one|two|three.json: Reliance, then with TCS, then with HDFC Bank).
 * They check the address is the state (adding and removing rewrite `ids`), that values are
 * formatted by unit with "—" and a reason for missing ones, that the better figure is marked
 * with text and not colour alone, and that every note from the API is shown.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRootRoute, createRoute, createRouter, Outlet, RouterProvider } from "@tanstack/react-router";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { ComparePayload } from "@/lib/types";
import one from "./__fixtures__/compare_one.json";
import three from "./__fixtures__/compare_three.json";
import two from "./__fixtures__/compare_two.json";
import formulas from "./__fixtures__/formulas.json";
import { Compare } from "./Compare";
import { directionUnreliable, missingReason, parseIds } from "./compare/shared";

const RELIANCE = "INE002A01018";
const TCS = "INE467B01029";
const HDFCBANK = "INE040A01034";
const SYMBOL: Record<string, string> = { [RELIANCE]: "RELIANCE", [TCS]: "TCS", [HDFCBANK]: "HDFCBANK" };
const BY_SYMBOLS: Record<string, unknown> = { RELIANCE: one, "RELIANCE,TCS": two, "RELIANCE,TCS,HDFCBANK": three };
const THREE = three as unknown as ComparePayload;
const TWO = two as unknown as ComparePayload;
const MARKER_NOTE = "The marked figure in a row is the better one by that measure alone; it is not a recommendation.";
const LENDER_NOTE = /^This comparison mixes lenders with other businesses\./;
const INDUSTRY_NOTE = "These companies are in different industries, so what counts as a good margin or multiple differs between them.";
const TCS_HIT = { isin: TCS, symbol: "TCS", name: "Tata Consultancy Services Limited", exchange: "NSE", bse_code: "532540", industry: "Information Technology Services", market_cap: 945948.9815811, price: 2614.5, status: "active", instrument: "equity", brand: null };
const RELIANCE_HIT = { ...TCS_HIT, isin: RELIANCE, symbol: "RELIANCE", name: "Reliance Industries Limited", bse_code: "500325", industry: "Oil & Gas Refining & Marketing", market_cap: 1737171.99574314, price: 1283.7 };

interface Reply { status?: number; body: unknown }

let compareCalls: string[] = [];       // the `ids` value of every /api/compare request, in order
let override: ((ids: string) => Reply | undefined) | null = null;
let gate: Promise<void> | null = null;  // when set, /api/compare waits for it before answering
let router: ReturnType<typeof createRouter>;

class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}

function respond(url: string): Reply {
  const u = new URL(url, "http://x");
  if (u.pathname === "/api/formulas") return { body: formulas };
  if (u.pathname === "/api/search") return { body: { securities: [RELIANCE_HIT, TCS_HIT], pages: [], screens: [] } };
  if (u.pathname === "/api/compare") {
    const ids = u.searchParams.get("ids") ?? "";
    compareCalls.push(ids);
    const custom = override?.(ids);
    if (custom) return custom;
    const symbols = ids.split(",").map((id) => SYMBOL[id] ?? id);
    const unknown = symbols.find((s) => !Object.values(SYMBOL).includes(s));
    if (unknown) return { status: 404, body: { detail: `No security matches '${unknown}'.` } };
    const body = BY_SYMBOLS[symbols.join(",")];
    if (!body) throw new Error(`no fixture for ${ids}`);
    return { body };
  }
  return { body: {} };
}

function mount(path: string) {
  const root = createRootRoute({ component: () => <Outlet /> });
  const routes = [
    createRoute({
      getParentRoute: () => root, path: "/compare", component: Compare,
      validateSearch: (s: Record<string, unknown>) => ({ ids: typeof s.ids === "string" ? s.ids : undefined }),
    }),
    createRoute({ getParentRoute: () => root, path: "/company/$id", component: () => <div>company page</div> }),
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

const idsInAddress = () => (router.state.location.search as { ids?: string }).ids;
/** The cells of one measure, by its row header: [RELIANCE, TCS, HDFCBANK]. */
const cells = (name: string | RegExp) => within(screen.getByRole("rowheader", { name }).closest("tr") as HTMLElement).getAllByRole("cell");
const columns = () => screen.getAllByRole("columnheader").slice(1);

const sizes: Record<string, PropertyDescriptor | undefined> = {};
beforeAll(() => {
  // jsdom lays nothing out; give elements a size so the chart draws its lines.
  for (const [key, value] of [["clientHeight", 400], ["clientWidth", 900], ["offsetHeight", 400], ["offsetWidth", 900]] as const) {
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
  compareCalls = [];
  override = null;
  gate = null;
  vi.stubGlobal("ResizeObserver", RO);
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    if (gate && String(input).startsWith("/api/compare")) await gate;
    const reply = respond(String(input));
    return new Response(JSON.stringify(reply.body), { status: reply.status ?? 200, headers: { "Content-Type": "application/json" } });
  }));
  localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Compare page", () => {
  it("shows one column per company with its identity and the data behind it", async () => {
    let open = () => {};
    gate = new Promise<void>((resolve) => { open = resolve; });
    mount("/compare?ids=RELIANCE,TCS,HDFCBANK");
    expect(await screen.findByRole("status", { name: "Loading" })).toBeInTheDocument();     // a skeleton while the API works
    expect(screen.queryByRole("table")).toBeNull();
    open();
    expect(await screen.findByRole("table", { name: "Side-by-side figures for RELIANCE, TCS, HDFCBANK" })).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading" })).toBeNull();
    expect(compareCalls).toEqual(["RELIANCE,TCS,HDFCBANK"]);

    const [reliance, tcs, bank] = columns();
    expect(columns()).toHaveLength(3);
    expect(within(reliance).getByRole("link", { name: "RELIANCE" })).toHaveAttribute("href", `/company/${RELIANCE}`);
    expect(within(reliance).getByRole("link", { name: "Reliance Industries Limited" })).toHaveAttribute("href", `/company/${RELIANCE}`);
    expect(within(tcs).getByRole("link", { name: "TCS" })).toHaveAttribute("href", `/company/${TCS}`);
    expect(within(bank).getByText("Bank")).toBeInTheDocument();                             // lenders are labelled
    expect(within(reliance).queryByText("Bank")).toBeNull();
    for (const [col, symbol] of [[reliance, "RELIANCE"], [tcs, "TCS"], [bank, "HDFCBANK"]] as const) {
      expect(within(col).getByRole("button", { name: `Remove ${symbol} from the comparison` })).toBeEnabled();
    }

    expect(cells("Industry").map((c) => c.textContent)).toEqual(["Oil & Gas Refining & Marketing", "Information Technology Services", "Banks - Regional"]);
    expect(cells("Statements").map((c) => c.textContent)).toEqual(["CConsolidated", "CConsolidated", "CConsolidated"]);   // the C badge, then the word
    expect(cells("Period").map((c) => c.textContent)).toEqual(["TTM to Sep 2026", "TTM to Sep 2026", "TTM to Sep 2026"]);
    expect(cells("Statement source").map((c) => c.textContent)).toEqual(["nse_results, nse_xbrl · reported", "nse_results, nse_xbrl, yahoo · reported", "nse_xbrl · reported"]);
    expect(cells("Prices as of").map((c) => c.textContent)).toEqual(["14 Dec 2026", "14 Dec 2026", "14 Dec 2026"]);

    // Measures are grouped as the API groups them, in its order.
    const groups = screen.getAllByRole("rowheader").filter((h) => h.getAttribute("scope") === "rowgroup").map((h) => h.textContent);
    expect(groups).toEqual(["Company and data used", ...THREE.groups.map((g) => g.title)]);
    expect(groups).toContain("Banks and NBFCs");
    expect(screen.getByText("3 of 4 companies")).toBeInTheDocument();
  });

  it("formats each value by its unit and shows a dash with a reason for a missing one, never zero", async () => {
    mount("/compare?ids=RELIANCE,TCS,HDFCBANK");
    await screen.findByRole("table");
    const text = (name: string | RegExp) => cells(name).map((c) => c.textContent?.replace("Better by this measure: ", "").replace("◆", ""));
    expect(text("Current Price")).toEqual(["₹1,283.70", "₹2,614.50", "₹875.00"]);            // INR
    expect(text("Market Cap")).toEqual(["₹17.37 L Cr", "₹9.46 L Cr", "₹13.49 L Cr"]);        // INR_CR, Indian grouping
    expect(text("P/E")).toEqual(["21.16", "18.33", "16.84"]);                                 // x
    expect(text("ROE")).toEqual(["9.0%", "45.8%", "14.0%"]);                                  // pct
    expect(text("Profit growth")).toEqual(["−1.2%", "4.4%", "11.4%"]);                        // a fall keeps its minus sign
    expect(text("Composite score")).toEqual(["42", "64", "48"]);                              // score
    expect(text("Red flags")).toEqual(["1", "0", "2"]);                                       // count: a real zero stays 0
    expect(text("Promoter holding")).toEqual(["50.4%", "71.8%", "0.0%"]);

    // Missing values: a dash with the reason on hover.
    const ev = cells("Enterprise Value")[2];
    expect(ev).toHaveTextContent("—");
    expect(within(ev).getByText("—")).toHaveAttribute("title", "Not available for this company: an input is missing or the figure does not apply");
    expect(within(cells("OPM")[2]).getByText("—")).toHaveAttribute("title", "Does not apply to banks and NBFCs, so it is left blank");
    expect(within(cells("Free cash flow")[2]).getByText("—")).toHaveAttribute("title", "Does not apply to banks and NBFCs, so it is left blank");
    expect(within(cells("NIM")[0]).getByText("—")).toHaveAttribute("title", "Reported by banks and NBFCs only");
    expect(text("NIM")).toEqual(["—", "—", "3.5%"]);
    expect(text("Gross NPA %")).toEqual(["—", "—", "1.1%"]);

    // Every null in the payload is a dash on screen, and nothing unformatted leaks through.
    const nulls = THREE.groups.flatMap((g) => g.rows.flatMap((r) => r.values)).filter((v) => v === null).length;
    expect(nulls).toBeGreaterThan(10);
    const table = screen.getByRole("table");
    expect(within(table).getAllByText("—")).toHaveLength(nulls);
    expect(table.textContent).not.toMatch(/NaN|Infinity|undefined|null/);
  });

  it("marks the better figure with a marker and words, explains the marker once, and shows every note", async () => {
    mount("/compare?ids=RELIANCE,TCS,HDFCBANK");
    await screen.findByRole("table");
    const marked = (name: string | RegExp) => cells(name).map((c) => within(c).queryByText("Better by this measure:") !== null);
    expect(marked("P/E")).toEqual([false, false, true]);                 // lower is better: HDFC Bank at 16.84
    expect(marked("ROE")).toEqual([false, true, false]);                 // higher is better: TCS
    expect(marked("Current Price")).toEqual([false, false, false]);      // no better or worse price
    expect(marked("Promoter holding")).toEqual([false, false, false]);
    expect(marked("Pledged percentage")).toEqual([false, false, false]); // all equal: nothing marked
    const best = cells("P/E")[2];
    expect(within(best).getByText("◆")).toHaveAttribute("aria-hidden", "true");
    expect(best).toHaveAttribute("title", "The better figure in this row, by this measure alone");
    // "Red flags" arrives from the API with the company that has the most flags marked as the better one
    // (it borrows the forensics score's direction). That is not shown.
    const flags = THREE.groups.flatMap((g) => g.rows).find((r) => r.key === "red_flags");
    expect(flags).toMatchObject({ values: [1, 0, 2], best: 2, higher_is_better: true });
    expect(marked("Red flags")).toEqual([false, false, false]);
    // One marker per other row that has a better figure, and no others.
    const expected = THREE.groups.flatMap((g) => g.rows).filter((r) => r.best !== null && r.key !== "red_flags").length;
    expect(expected).toBeGreaterThan(20);
    expect(within(screen.getByRole("table")).getAllByText("Better by this measure:")).toHaveLength(expected);

    // The marker is explained once, with the API's own words; the other notes are warnings above the table.
    expect(THREE.notes[THREE.notes.length - 1]).toBe(MARKER_NOTE);
    expect(screen.getAllByText(MARKER_NOTE)).toHaveLength(1);
    const warnings = screen.getByRole("note", { name: "Before you compare" });
    expect(within(warnings).getByText(LENDER_NOTE)).toBeInTheDocument();
    expect(within(warnings).getByText(INDUSTRY_NOTE)).toBeInTheDocument();
    expect(THREE.notes).toHaveLength(3);
    for (const note of THREE.notes) expect(screen.getByText(note)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/\b(buy|sell|target)\b/i);
  });

  it("explains a measure on focus: its description, the catalogue formula and which way is better", async () => {
    mount("/compare?ids=RELIANCE,TCS");
    await screen.findByRole("table");
    fireEvent.focus(within(screen.getByRole("rowheader", { name: "P/E" })).getByText("P/E"));
    expect((await screen.findAllByText("Price to earnings.")).length).toBeGreaterThan(0);                               // the row's description
    expect(screen.getAllByText("How many rupees you pay for one rupee of yearly profit.").length).toBeGreaterThan(0);   // the catalogue meaning
    expect(screen.getAllByText("Market cap / net profit (TTM). Not shown when profit is zero or negative.").length).toBeGreaterThan(0);
    expect(screen.getAllByText("By this measure alone, a lower figure counts as the better one.").length).toBeGreaterThan(0);
  });

  it("draws the rebased price lines with a legend naming each company, and the API's note", async () => {
    mount("/compare?ids=RELIANCE,TCS,HDFCBANK");
    await screen.findByRole("table");
    const legend = screen.getByRole("list", { name: "Lines in the chart, with their latest values" });
    const items = within(legend).getAllByRole("listitem").map((li) => li.textContent);
    expect(items).toEqual(["RELIANCE(solid line)82.5(−17.5%)", "TCS(dashed line)80.9(−19.1%)", "HDFCBANK(dotted line)87.8(−12.2%)", "latest values, 14 Dec 2026"]);
    const chart = screen.getByRole("img", { name: /^Price of RELIANCE, TCS, HDFCBANK rebased to 100 on 15 Dec 2025\. On 14 Dec 2026: RELIANCE 82\.5, TCS 80\.9, HDFCBANK 87\.8\.$/ });
    await waitFor(() => expect(chart.querySelectorAll("path.recharts-line-curve")).toHaveLength(3));
    expect(THREE.prices?.note).toMatch(/^Adjusted closing prices rebased to 100/);
    expect(screen.getByText((text) => text.startsWith(THREE.prices?.note ?? "no note"))).toBeInTheDocument();
    expect(screen.getByText(/51 dates from 15 Dec 2025 to 14 Dec 2026\./)).toBeInTheDocument();
  });

  it("says there is no common price history when the API sends no prices", async () => {
    override = () => ({ body: { ...three, prices: null } });
    mount("/compare?ids=RELIANCE,TCS,HDFCBANK");
    await screen.findByRole("table");
    expect(screen.getByText(/There is no common price history to draw/)).toBeInTheDocument();
    expect(screen.queryByRole("img", { name: /rebased to 100/ })).toBeNull();
  });

  it("removes a company by rewriting ids with the ISINs that are left", async () => {
    mount("/compare?ids=RELIANCE,TCS,HDFCBANK");
    await screen.findByRole("table");
    fireEvent.click(screen.getByRole("button", { name: "Remove HDFCBANK from the comparison" }));
    await waitFor(() => expect(idsInAddress()).toBe(`${RELIANCE},${TCS}`));
    expect(await screen.findByRole("table", { name: "Side-by-side figures for RELIANCE, TCS" })).toBeInTheDocument();
    expect(compareCalls).toEqual(["RELIANCE,TCS,HDFCBANK", `${RELIANCE},${TCS}`]);
    expect(columns()).toHaveLength(2);
    expect(screen.getByText("2 of 4 companies")).toBeInTheDocument();
    expect(screen.queryByText(LENDER_NOTE)).toBeNull();                                      // no lender left, so no lender warning
    expect(screen.getByText(INDUSTRY_NOTE)).toBeInTheDocument();
    expect(screen.queryByRole("rowheader", { name: "Banks and NBFCs" })).toBeNull();

    // Removing the last company but one, then the last, ends on the empty page.
    fireEvent.click(screen.getByRole("button", { name: "Remove TCS from the comparison" }));
    await waitFor(() => expect(idsInAddress()).toBe(RELIANCE));
    expect(await screen.findByRole("table", { name: "Figures for RELIANCE" })).toBeInTheDocument();
    expect(screen.queryByRole("note", { name: "Before you compare" })).toBeNull();           // only the marker note is left
    expect(screen.getAllByText(MARKER_NOTE)).toHaveLength(1);
    expect(screen.queryByText("Better by this measure:")).toBeNull();                        // one company: nothing to mark
    fireEvent.click(screen.getByRole("button", { name: "Remove RELIANCE from the comparison" }));
    expect(await screen.findByText("Choose the first company")).toBeInTheDocument();
    expect(idsInAddress()).toBeUndefined();
  });

  it("adds a company from the search box, and will not add one twice", async () => {
    mount(`/compare?ids=${RELIANCE}`);
    await screen.findByRole("table", { name: "Figures for RELIANCE" });
    const box = screen.getByRole("combobox", { name: "Add a company to the comparison" });
    fireEvent.focus(box);
    fireEvent.change(box, { target: { value: "t" } });
    const list = await screen.findByRole("listbox", { name: "Matching companies" });
    const options = await within(list).findAllByRole("option");
    expect(options.map((o) => o.textContent)).toEqual(["RELIANCEReliance Industries Limitedalready compared", "TCSTata Consultancy Services Limited₹9.46 L Cr"]);
    expect(options[0]).toHaveAttribute("aria-disabled", "true");
    fireEvent.mouseDown(options[0]);                                                          // already there: nothing happens
    expect(idsInAddress()).toBe(RELIANCE);
    fireEvent.mouseDown(options[1]);
    await waitFor(() => expect(idsInAddress()).toBe(`${RELIANCE},${TCS}`));
    expect(await screen.findByRole("table", { name: "Side-by-side figures for RELIANCE, TCS" })).toBeInTheDocument();
    expect(compareCalls).toEqual([RELIANCE, `${RELIANCE},${TCS}`]);
    expect(box).toHaveValue("");
  });

  it("replaces the search box with a note once the most the API allows are on screen", async () => {
    override = () => ({ body: { ...three, max: 3 } });
    mount("/compare?ids=RELIANCE,TCS,HDFCBANK");
    await screen.findByRole("table");
    expect(screen.getByText("Three companies is the most that can be compared. Remove one to add another.")).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.getByText("3 of 3 companies")).toBeInTheDocument();
  });

  it("with no ids, explains the page and offers the search box without calling the API", async () => {
    mount("/compare");
    expect(await screen.findByText("Choose the first company")).toBeInTheDocument();
    expect(screen.getByText(/Put up to four companies side by side/)).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
    const box = screen.getByRole("combobox", { name: "Add a company to the comparison" });
    fireEvent.focus(box);
    fireEvent.change(box, { target: { value: "reliance" } });
    const options = await screen.findAllByRole("option");
    expect(compareCalls).toEqual([]);
    fireEvent.keyDown(box, { key: "Enter" });                                                 // the first match
    await waitFor(() => expect(idsInAddress()).toBe(RELIANCE));
    expect(options[0]).toHaveTextContent("RELIANCE");
    expect(await screen.findByRole("table", { name: "Figures for RELIANCE" })).toBeInTheDocument();
  });

  it("shows the API's message for an unknown id, with a way to remove it", async () => {
    mount("/compare?ids=RELIANCE,NOSUCHCO");
    expect(await screen.findByText("A company in this comparison could not be found")).toBeInTheDocument();
    expect(screen.getByText("No security matches 'NOSUCHCO'.")).toBeInTheDocument();
    const named = screen.getByRole("list", { name: "Companies named in this comparison" });
    expect(within(named).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["RELIANCE", "NOSUCHCOnot found"]);
    expect(within(named).getByRole("button", { name: "Remove RELIANCE" })).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Remove NOSUCHCO and compare the rest" }));
    await waitFor(() => expect(idsInAddress()).toBe("RELIANCE"));
    expect(await screen.findByRole("table", { name: "Figures for RELIANCE" })).toBeInTheDocument();
    expect(compareCalls).toEqual(["RELIANCE,NOSUCHCO", "RELIANCE"]);
  });

  it("shows other failures with a retry that asks again", async () => {
    let fail = true;
    override = () => (fail ? { status: 500, body: { detail: "The market snapshot could not be built." } } : undefined);
    mount("/compare?ids=RELIANCE,TCS");
    expect(await screen.findByText("This could not be loaded")).toBeInTheDocument();
    expect(screen.getByText("The market snapshot could not be built.")).toBeInTheDocument();
    fail = false;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("table", { name: "Side-by-side figures for RELIANCE, TCS" })).toBeInTheDocument();
    expect(compareCalls).toEqual(["RELIANCE,TCS", "RELIANCE,TCS"]);
  });

  it("leaves a company that is not in the market snapshot blank, with the reason, and shows the API's note about it", async () => {
    // The real two-company payload with TCS changed to what the API sends for a security outside the snapshot.
    const base = TWO;
    const note = "TCS: not in the latest market snapshot (not traded recently), so no figures are shown.";
    const payload: ComparePayload = {
      ...base,
      companies: [base.companies[0], { ...base.companies[1], industry: null, sector: null, financial_kind: null, basis: null, source: null, status: null, period: null, as_of: null, in_snapshot: false }],
      groups: base.groups.map((g) => ({ ...g, rows: g.rows.map((r) => ({ ...r, values: [r.values[0], null], best: null })) })),
      prices: base.prices ? { ...base.prices, series: base.prices.series.slice(0, 1) } : null,
      notes: [note, MARKER_NOTE],
    };
    override = () => ({ body: payload });
    mount("/compare?ids=RELIANCE,TCS");
    await screen.findByRole("table");
    expect(screen.getByText(note)).toBeInTheDocument();
    const why = "Not in the latest market snapshot (not traded recently), so no figures are shown";
    for (const name of ["P/E", "Market Cap", "ROE", "Return 1year"]) {
      const [first, second] = cells(name);
      expect(first).not.toHaveTextContent("—");
      expect(within(second).getByText("—")).toHaveAttribute("title", why);
    }
    for (const name of ["Industry", "Statements", "Period", "Statement source", "Prices as of"]) {
      expect(within(cells(name)[1]).getByText("—").getAttribute("title")).toBeTruthy();
    }
    expect(screen.queryByText("Better by this measure:")).toBeNull();
    // It has no line in the chart, and the legend says so instead of leaving it out silently.
    const legend = within(screen.getByRole("list", { name: "Lines in the chart, with their latest values" })).getAllByRole("listitem");
    expect(legend.map((li) => li.textContent)).toEqual(["RELIANCE(solid line)82.5(−17.5%)", "TCS—", "latest values, 14 Dec 2026"]);
  });
});

describe("compare helpers", () => {
  it("parses ids from the address: trimmed, blanks and repeats dropped, order kept", () => {
    expect(parseIds(undefined)).toEqual([]);
    expect(parseIds("")).toEqual([]);
    expect(parseIds(" RELIANCE, tcs ,,reliance,INE040A01034 ")).toEqual(["RELIANCE", "tcs", "INE040A01034"]);
  });

  it("gives a reason for a blank cell only where the cause is known", () => {
    const bank = THREE.companies[2];
    const reliance = THREE.companies[0];
    expect(missingReason(bank, "roce")).toBe("Does not apply to banks and NBFCs, so it is left blank");
    expect(missingReason(reliance, "cet1_pct")).toBe("Reported by banks and NBFCs only");
    expect(missingReason(bank, "piotroski")).toBe("Not available for this company: an input is missing or the figure does not apply");
    expect(missingReason({ ...reliance, in_snapshot: false }, "pe")).toMatch(/^Not in the latest market snapshot/);
    expect(missingReason({ ...reliance, basis: null }, "pe")).toMatch(/no financial statements are loaded/);
  });

  it("does not trust the direction of the red-flags row while the API sends it the wrong way round", () => {
    const rows = THREE.groups.flatMap((g) => g.rows);
    const flags = rows.find((r) => r.key === "red_flags");
    if (!flags) throw new Error("the fixture has no red-flags row");
    expect(directionUnreliable(flags)).toBe(true);
    expect(directionUnreliable({ ...flags, higher_is_better: false, best: 1 })).toBe(false);   // a corrected payload is shown as sent
    expect(rows.filter(directionUnreliable)).toEqual([flags]);
  });
});
