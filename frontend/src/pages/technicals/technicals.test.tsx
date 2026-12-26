/**
 * Render tests for the Technicals page. The fixtures were captured from the real backend on a copy of the real
 * database (RELIANCE, the NSE session of 15 Dec 2026), then trimmed to a few rows each; tests that need missing
 * values change a clone in place and say so. The company price chart is replaced by a stub (it has its own test);
 * the indicator chart runs the real charting library against a do-nothing canvas.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRootRoute, createRoute, createRouter, Outlet, RouterProvider } from "@tanstack/react-router";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import indicatorsFx from "./__fixtures__/indicators.json";
import seriesFx from "./__fixtures__/indicator_series_w.json";
import checklistFx from "./__fixtures__/checklist.json";
import pricesFx from "./__fixtures__/prices_w.json";
import scanFx from "./__fixtures__/scan.json";
import stockFx from "./__fixtures__/stock_reliance.json";
import { scanSpec } from "./MarketScan";
import { draftProblem } from "./MyIndicators";
import { Technicals } from "./Technicals";
import type { IndicatorList, TechAnalysis, TechScan } from "./types";

vi.mock("@/components/PriceChart", () => ({
  PriceChart: ({ id, isin }: { id: string; isin: string }) => <div data-testid="price-chart">{`chart ${id} ${isin}`}</div>,
}));

vi.mock("@/lib/utils", async (original) => {
  const real = await original<typeof import("@/lib/utils")>();
  const colors: Record<string, string> = {
    "--surface": "#ffffff", "--text-muted": "#566070", "--text-faint": "#8791a0", "--grid": "#eceff3", "--border": "#e0e4ea",
    "--border-strong": "#c9d0da", "--up-fill": "#1ea457", "--down-fill": "#dc3c3d", "--accent": "#4252d6", "--text": "#141a22",
    "--s1": "#257de0", "--s2": "#f47230", "--s3": "#00b894", "--s4": "#f2a600", "--s5": "#ee7fac", "--s6": "#008a17", "--s7": "#6a4ce2", "--s8": "#ec4647",
  };
  return { ...real, cssVar: (name: string) => colors[name] ?? "#888888" };
});

interface Call { url: string; path: string; method: string; body: any }
interface Reply { status?: number; body: unknown }

let calls: Call[] = [];
let override: ((c: Call) => Reply | undefined) | null = null;

const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x)) as T;

class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}

const noopContext = new Proxy({}, {
  get: (_target, prop) => {
    if (prop === "measureText") return () => ({ width: 8, actualBoundingBoxAscent: 8, actualBoundingBoxDescent: 2 });
    if (prop === "createLinearGradient" || prop === "createPattern") return () => ({ addColorStop() {} });
    if (prop === "getImageData") return () => ({ data: new Uint8ClampedArray(4) });
    if (prop === "canvas") return document.createElement("canvas");
    return () => {};
  },
  set: () => true,
});

function respond(c: Call): Reply {
  const custom = override?.(c);
  if (custom) return custom;
  const { path, method } = c;
  if (path.endsWith("/api/formulas")) return { body: { formulas: [] } };
  if (path.endsWith("/api/watchlists")) return { body: { watchlists: [{ id: 3, name: "Core", color: null, position: 0, columns: null, items: 2 }] } };
  if (path.endsWith("/api/search")) return { body: { securities: [] } };
  if (/\/api\/company\/[^/]+\/technicals\/indicators$/.test(path)) return { body: seriesFx };
  if (/\/api\/company\/[^/]+\/technicals$/.test(path)) return { body: stockFx };
  if (/\/api\/company\/[^/]+\/prices$/.test(path)) return { body: pricesFx };
  if (path.endsWith("/api/technicals/checklist")) return { body: checklistFx };
  if (path.endsWith("/api/technicals/scan")) return { body: scanFx };
  if (path.endsWith("/api/technicals/indicators") && method === "GET") return { body: indicatorsFx };
  if (path.endsWith("/api/technicals/indicators") && method === "POST") return { body: { id: 9, ...c.body, label: "x", pane: "price", formula_id: "sma" } };
  if (/\/api\/technicals\/indicators\/\d+$/.test(path)) return { body: { deleted: 1 } };
  return { body: {} };
}

function mount(path: string) {
  const root = createRootRoute({ component: () => <Outlet /> });
  const routes = [
    createRoute({ getParentRoute: () => root, path: "/technicals", component: Technicals,
      validateSearch: (s: Record<string, unknown>) => ({
        id: typeof s.id === "string" ? s.id : undefined,
        tab: typeof s.tab === "string" ? s.tab : undefined,
        watchlist: s.watchlist === undefined ? undefined : Number(s.watchlist),
      }) }),
    createRoute({ getParentRoute: () => root, path: "/company/$id", component: () => <div>company page</div> }),
    createRoute({ getParentRoute: () => root, path: "/formulas", component: () => null }),
  ];
  const router = createRouter({ routeTree: root.addChildren(routes), history: createMemoryHistory({ initialEntries: [path] }) });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        {/* eslint-disable-next-line @typescript-eslint/no-explicit-any */}
        <RouterProvider router={router as any} />
      </TooltipProvider>
    </QueryClientProvider>,
  );
  return router;
}

function noBadNumbers() {
  expect(document.body.textContent).not.toMatch(/NaN|Infinity|undefined|null/);
  // A raw float (more than four decimals) never reaches the screen: checked text node by text node, since
  // neighbouring table cells run together in textContent.
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) expect(n.textContent ?? "").not.toMatch(/\d\.\d{5,}/);
}

const gets = (re: RegExp) => calls.filter((c) => c.method === "GET" && re.test(c.url)).map((c) => c.url);

beforeEach(() => {
  calls = [];
  override = null;
  localStorage.clear();
  vi.stubGlobal("ResizeObserver", RO);
  vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }));
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => noopContext as unknown as CanvasRenderingContext2D);
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const call: Call = { url, path: url.split("?")[0], method: init?.method ?? "GET", body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined };
    calls.push(call);
    const reply = respond(call);
    return new Response(JSON.stringify(reply.body), { status: reply.status ?? 200, headers: { "Content-Type": "application/json" } });
  }));
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("Technicals: one stock", () => {
  it("shows where the price stands, its levels, gaps, crossovers and breakouts, from the real payload", async () => {
    mount("/technicals?id=RELIANCE");
    expect(await screen.findByText("Reliance Industries Limited")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Stock/ })).toHaveAttribute("aria-selected", "true");
    expect(gets(/\/api\/company\/RELIANCE\/technicals\?/)).toEqual(["/api/company/RELIANCE/technicals?lookback=2y&min_gap=1"]);
    expect(screen.getByTestId("price-chart")).toHaveTextContent("chart INE002A01018 INE002A01018");
    // Summary: the close, the trend in words and the MACD state from the backend.
    expect(screen.getByText("₹1,271.00")).toBeInTheDocument();
    expect(screen.getByText("Close is below all 4 averages")).toBeInTheDocument();
    expect(screen.getByText("MACD is below its signal line and below zero")).toBeInTheDocument();
    expect(screen.getAllByText("▼ below")).toHaveLength(4);
    // Levels, with the side of the close in words.
    const levels = screen.getByRole("table", { name: "Support and resistance levels" });
    expect(within(levels).getAllByText("Resistance (above)").length).toBeGreaterThan(0);
    expect(within(levels).getAllByText("Support (below)").length).toBeGreaterThan(0);
    // An open gap names the still-open range; a filled one says when.
    const gaps = screen.getByRole("table", { name: "Opening gaps" });
    expect(within(gaps).getByText("Open: 1,174.60 – 1,214.20")).toBeInTheDocument();
    expect(within(gaps).getByText(/Filled on 29 Jun 2026 \(9 sessions\)/)).toBeInTheDocument();
    expect(within(gaps).getAllByText("▲ Gap-up").length).toBeGreaterThan(0);
    // A breakout 3 sessions old cannot be judged at 5 sessions: "—" with the reason, not "No".
    const brk = screen.getByRole("table", { name: "Breakouts and breakdowns" });
    const first = within(brk).getAllByRole("row")[1];
    const held = within(first).getAllByTitle("Only 3 sessions have passed since; it needs 5.");
    expect(held[0]).toHaveTextContent("—");
    expect(screen.getByText(/They are not a forecast and not advice/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /RELIANCE · company page/ })).toHaveAttribute("href", "/company/RELIANCE");
    noBadNumbers();
  });

  it("changes the period and the smallest gap, and filters crossovers by pair", async () => {
    mount("/technicals?id=RELIANCE");
    await screen.findByText("Reliance Industries Limited");
    fireEvent.click(screen.getByRole("radio", { name: "5 years" }));
    await waitFor(() => expect(gets(/technicals\?lookback=5y&min_gap=1$/)).toHaveLength(1));
    fireEvent.change(screen.getByRole("combobox", { name: "Smallest gap" }), { target: { value: "3" } });
    await waitFor(() => expect(gets(/technicals\?lookback=5y&min_gap=3$/)).toHaveLength(1));
    const cross = screen.getByRole("table", { name: "Moving-average crossovers" });
    const all = within(cross).getAllByRole("row").length;
    fireEvent.click(screen.getByRole("radio", { name: "50 / 200" }));
    const after = screen.queryByRole("table", { name: "Moving-average crossovers" });
    const n50 = stockFx.crossovers.rows.filter((r) => r.pair === "50_200").length;
    if (n50) expect(within(after!).getAllByRole("row")).toHaveLength(n50 + 1);
    else expect(screen.getByText("No crossover of these averages in this period.")).toBeInTheDocument();
    expect(all).toBe(stockFx.crossovers.rows.length + 1);
  });

  it("missing readings show — with their reason, and data breaks are listed apart", async () => {
    const a = clone(stockFx) as unknown as TechAnalysis;
    a.summary!.rsi = { ...a.summary!.rsi, v: null, reason: "needs 15 sessions; only 10 sessions are loaded" };
    a.summary!.rsi_state = null;
    a.summary!.warnings = ["A data break on 02 Jun 2026 lies inside the look-back of: the 100-day average. Those readings mix prices from before and after it."];
    a.levels = { ...a.levels!, rows: [], reason: "No price was turned at twice in this period." };
    a.gaps!.rows[0] = { ...a.gaps!.rows[0], filled: null, filled_on: null, sessions_to_fill: null, fill_reason: "A data break on 03 Jun 2026 came before this gap was filled; prices after it are not comparable." };
    a.data_breaks = [{ date: "2026-06-02", move_pct: -38.2, actions: "DEMERGER", note: "The adjusted price moved -38% in one session (the prices are not adjusted for this corporate action): DEMERGER.", in_window: true }];
    override = (c) => (/\/technicals$/.test(c.path) ? { body: a } : undefined);
    mount("/technicals?id=RELIANCE");
    expect(await screen.findByText("No price was turned at twice in this period.")).toBeInTheDocument();
    expect(screen.getByText(/lies inside the look-back of: the 100-day average/)).toBeInTheDocument();
    expect(screen.getByText("Data breaks")).toBeInTheDocument();
    expect(screen.getByText(/the prices are not adjusted for this corporate action\): DEMERGER/)).toBeInTheDocument();
    expect(screen.getByTitle(/came before this gap was filled/)).toHaveTextContent("—");
    noBadNumbers();
  });

  it("a security without prices says so", async () => {
    override = (c) => (/\/technicals$/.test(c.path)
      ? { body: { isin: "INE000X01011", name: "No Bars Ltd", symbol: "NOBARS", freshness: "end-of-day", lookback: "2y", lookbacks: ["1y", "2y", "5y", "all"], available: false, reason: "No price bars are loaded for this security." } }
      : undefined);
    mount("/technicals?id=NOBARS");
    expect(await screen.findByText("No technicals for NOBARS")).toBeInTheDocument();
    expect(screen.getByText("No price bars are loaded for this security.")).toBeInTheDocument();
  });

  it("without a stock, the Stock tab asks for one", async () => {
    mount("/technicals?tab=stock");
    expect(await screen.findByText("Choose a stock")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Choose a stock" })).toBeInTheDocument();
  });
});

describe("Technicals: market scan", () => {
  it("opens on the scan by default and links every stock to its technicals and its company page", async () => {
    mount("/technicals");
    expect(await screen.findByRole("table", { name: "Opening gaps in the latest session" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Market scan" })).toHaveAttribute("aria-selected", "true");
    expect(gets(/\/api\/technicals\/scan/)).toEqual(["/api/technicals/scan?min_gap=1&min_volume=1.5&liquid=true"]);
    const gaps = screen.getByRole("table", { name: "Opening gaps in the latest session" });
    expect(within(gaps).getByRole("link", { name: "APEX" })).toHaveAttribute("href", "/technicals?id=APEX&tab=stock");
    expect(within(gaps).getByRole("link", { name: "Company page of APEX" })).toHaveAttribute("href", "/company/APEX");
    expect(within(gaps).getAllByRole("row")).toHaveLength(scanFx.gaps.rows.length + 1);
    expect(screen.getByRole("table", { name: "52-week breakouts and breakdowns" })).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "RSI at 70 or more" })).getByRole("link", { name: "NINSYS" })).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "RSI at 30 or less" })).getByRole("link", { name: "JKSHAH" })).toBeInTheDocument();
    expect(screen.getByText(/2,639 stocks traded on 15 Dec 2026/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Share/ })).toBeEnabled();
    // A cross in the latest session has no "return since": "—" with the reason.
    const cross = screen.getByRole("table", { name: "Moving-average crosses" });
    expect(within(cross).getAllByTitle("The cross happened in the latest session.")[0]).toHaveTextContent("—");
    noBadNumbers();
  });

  it("filters by gap direction, and refetches for a watchlist and without the liquidity rule", async () => {
    const router = mount("/technicals?tab=scan");
    const gaps = await screen.findByRole("table", { name: "Opening gaps in the latest session" });
    fireEvent.click(screen.getByRole("radio", { name: "Down" }));
    const downs = scanFx.gaps.rows.filter((g) => g.direction === "down").length;
    if (downs) expect(within(screen.getByRole("table", { name: "Opening gaps in the latest session" })).getAllByRole("row")).toHaveLength(downs + 1);
    else expect(screen.getByText(/No opening gap of 1% or more/)).toBeInTheDocument();
    expect(gaps).toBeTruthy();
    fireEvent.click(screen.getByRole("switch", { name: "Liquid stocks only" }));
    await waitFor(() => expect(gets(/liquid=false/)).toHaveLength(1));
    await waitFor(() => expect(screen.getByRole("option", { name: "Watchlist: Core" })).toBeInTheDocument());
    fireEvent.change(screen.getByRole("combobox", { name: "Which stocks" }), { target: { value: "3" } });
    await waitFor(() => expect(gets(/watchlist=3/)).toHaveLength(1));
    expect(router.state.location.search).toMatchObject({ watchlist: 3 });
  });

  it("says why RSI lists are empty, and why there is nothing to scan", async () => {
    const s = clone(scanFx) as unknown as TechScan;
    s.rsi = { ...s.rsi, overbought: [], oversold: [], reason: "The screener's table is from 12 Dec 2026, older than the latest session; it is rebuilt after each data load (Data Management)." };
    s.data_breaks = [{ ...s.gaps.rows[0], symbol: "DEMX", isin: "INE999X01010", date: "2026-12-15", move_pct: -40, actions: "DEMERGER", note: "The adjusted price moved -40% in one session (the prices are not adjusted for this corporate action): DEMERGER." }];
    override = (c) => (c.path.endsWith("/api/technicals/scan") ? { body: s } : undefined);
    mount("/technicals");
    expect(await screen.findByText(/older than the latest session/)).toBeInTheDocument();
    expect(screen.getByText("Left out: data breaks")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Stocks left out for data breaks" })).getByRole("link", { name: "DEMX" })).toBeInTheDocument();
    cleanup();
    override = (c) => (c.path.endsWith("/api/technicals/scan") ? { body: { ...clone(scanFx), reason: "This watchlist is empty." } } : undefined);
    mount("/technicals?watchlist=3");
    expect(await screen.findByText("This watchlist is empty.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Share/ })).toBeDisabled();
  });

  it("the share card holds the four lists, the source and the date, and no raw numbers", () => {
    const spec = scanSpec(scanFx as unknown as TechScan, "Core");
    expect(spec.title).toBe("Technical scan of the latest NSE session");
    expect(spec.subtitle).toMatch(/^Watchlist: Core/);
    expect(spec.footer).toEqual({ source: scanFx.source, asOf: "15 Dec 2026" });
    const tables = spec.blocks.filter((b) => b.type === "table");
    expect(tables.map((t) => t.title)).toEqual([
      "Opening gaps", "First close beyond the 52-week range, on volume", "50-day and 200-day crosses, last 5 sessions", "RSI (14) at 70 or more, or 30 or less",
    ]);
    const text = JSON.stringify(spec);
    expect(text).not.toMatch(/NaN|Infinity/);
    expect(text).not.toMatch(/\d\.\d{5,}/);
    expect(text).not.toMatch(/\b(buy|sell|target)\b/i);
  });
});

describe("Technicals: checklist", () => {
  // The table only draws the rows in view, and jsdom has no layout: give it a height.
  beforeEach(() => {
    for (const [key, value] of [["clientHeight", 600], ["clientWidth", 1200], ["offsetHeight", 600], ["offsetWidth", 1200]] as const) {
      Object.defineProperty(HTMLElement.prototype, key, { configurable: true, get: () => value });
    }
  });
  const shown = () => within(screen.getByRole("grid")).queryAllByRole("link").map((a) => a.textContent).filter(Boolean);

  it("lists the stocks that pass all four, and widens or narrows on request", async () => {
    mount("/technicals?tab=checklist");
    expect(await screen.findByRole("link", { name: "GLENMARK" })).toBeInTheDocument();
    expect(gets(/checklist/)).toEqual(["/api/technicals/checklist?window=55&benchmark=Nifty+50&min_volume=1"]);
    const liquid = checklistFx.rows.filter((r) => r.liquid);
    const four = liquid.filter((r) => r.passed === 4).map((r) => r.symbol);
    expect(shown().sort()).toEqual([...four].sort());
    fireEvent.click(screen.getByRole("radio", { name: /Every stock/ }));
    expect(shown()).toHaveLength(liquid.length);
    // A check spoiled by a demerger is a dash with its reason, not a fail.
    expect(screen.getByTitle(/demerger or similar event on 30 Apr 2026/)).toHaveTextContent("—");
    fireEvent.click(screen.getByRole("button", { name: /Hot industry/ }));
    expect(shown()).toHaveLength(liquid.filter((r) => r.checks.industry.passed).length);
    noBadNumbers();
  });

  it("asks again for another period, index or volume", async () => {
    mount("/technicals?tab=checklist");
    await screen.findByRole("grid");
    fireEvent.change(screen.getByRole("combobox", { name: "Relative strength period" }), { target: { value: "123" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Compare with" }), { target: { value: "Nifty 500" } });
    await waitFor(() => expect(gets(/window=123&benchmark=Nifty\+500/).length).toBeGreaterThan(0));
  });

  it("says why there is nothing to check", async () => {
    override = (c) => (c.path.endsWith("/checklist") ? { body: { available: false, reason: "This watchlist is empty.", params: checklistFx.params } } : undefined);
    mount("/technicals?tab=checklist&watchlist=3");
    expect(await screen.findByText("This watchlist is empty.")).toBeInTheDocument();
  });
});

describe("Technicals: my indicators", () => {
  it("lists my indicators and draws the ticked ones on the chosen stock", async () => {
    mount("/technicals?tab=indicators&id=RELIANCE");
    const list = await screen.findByRole("list", { name: "Saved indicators" });
    expect(within(list).getAllByRole("listitem")).toHaveLength((indicatorsFx as unknown as IndicatorList).indicators.length);
    expect(within(list).getByText("Bollinger Bands (20, 2)")).toBeInTheDocument();
    expect(await screen.findByRole("img", { name: "Daily close of RELIANCE with my indicators" })).toBeInTheDocument();
    expect(gets(/\/technicals\/indicators\?/)).toEqual(["/api/company/RELIANCE/technicals/indicators?ids=1%2C2%2C3%2C4%2C5&tf=D&adjusted=true"]);
    expect(gets(/\/prices\?/)).toEqual(["/api/company/RELIANCE/prices?tf=D&adjusted=true"]);
    // The legend gives each one's latest value; untick one and it is no longer asked for.
    expect(screen.getAllByText(/^latest /).length).toBe(5);
    fireEvent.click(screen.getByRole("checkbox", { name: "Show RSI 14 on the chart" }));
    await waitFor(() => expect(gets(/ids=1%2C2%2C4%2C5&/)).toHaveLength(1));
    expect(JSON.parse(localStorage.getItem("ml.technicals.hidden") ?? "[]")).toEqual([3]);
    fireEvent.click(screen.getByRole("radio", { name: "Weekly" }));
    await waitFor(() => expect(gets(/tf=W/).length).toBeGreaterThanOrEqual(2));
    expect(screen.getByText(/Charting library: TradingView Lightweight Charts/)).toBeInTheDocument();
    noBadNumbers();
  });

  it("checks a new indicator before saving, shows the backend's refusal, and saves a good one", async () => {
    mount("/technicals?tab=indicators&id=RELIANCE");
    await screen.findByRole("list", { name: "Saved indicators" });
    fireEvent.click(screen.getByRole("button", { name: /Add indicator/ }));
    const form = screen.getByRole("form", { name: "New indicator" });
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    expect(within(form).getByRole("alert")).toHaveTextContent("Give the indicator a name.");
    fireEvent.change(within(form).getByRole("textbox", { name: "Indicator name" }), { target: { value: "Slow SMA" } });
    fireEvent.change(within(form).getByRole("spinbutton", { name: "Sessions" }), { target: { value: "1" } });
    expect(within(form).getByRole("alert")).toHaveTextContent("Sessions must be between 2 and 500.");
    fireEvent.change(within(form).getByRole("spinbutton", { name: "Sessions" }), { target: { value: "100" } });
    override = (c) => (c.method === "POST" ? { status: 400, body: { detail: "You can keep up to 24 indicators. Delete one first." } } : undefined);
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    expect(await within(form).findByText("You can keep up to 24 indicators. Delete one first.")).toBeInTheDocument();
    override = null;
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.filter((c) => c.method === "POST")).toHaveLength(2));
    expect(calls.filter((c) => c.method === "POST")[1].body).toEqual({ name: "Slow SMA", type: "sma", params: { length: 100 } });
    await waitFor(() => expect(screen.queryByRole("form", { name: "New indicator" })).toBeNull());
  });

  it("asks before deleting, and asks for a stock when none is chosen", async () => {
    mount("/technicals?tab=indicators");
    await screen.findByRole("list", { name: "Saved indicators" });
    expect(screen.getByText("Choose a stock to draw them on")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Delete ADX" }));
    expect(screen.getByText("Delete “ADX”?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE" && c.path.endsWith("/api/technicals/indicators/5"))).toBe(true));
  });

  it("draftProblem mirrors the backend's rules", () => {
    const list = indicatorsFx as unknown as IndicatorList;
    const bands = list.types.find((t) => t.type === "bollinger");
    const d = { id: null, name: "My bands", type: "bollinger", params: { length: "20", mult: "2" } };
    expect(draftProblem(d, bands, list.indicators)).toBeNull();
    expect(draftProblem({ ...d, name: "  " }, bands, list.indicators)).toBe("Give the indicator a name.");
    expect(draftProblem({ ...d, name: "bands 20" }, bands, list.indicators)).toMatch(/already have an indicator called “bands 20”/);
    expect(draftProblem({ ...d, params: { length: "20.5", mult: "2" } }, bands, list.indicators)).toBe("Sessions must be a whole number.");
    expect(draftProblem({ ...d, params: { length: "20", mult: "11" } }, bands, list.indicators)).toBe("Standard deviations must be between 0.1 and 10.");
    expect(draftProblem({ ...d, params: { length: "", mult: "2" } }, bands, list.indicators)).toBe("Sessions must be a number.");
    expect(draftProblem(d, undefined, list.indicators)).toBe("Choose one of the indicator types offered.");
  });
});
