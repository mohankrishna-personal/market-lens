/**
 * Render tests for Phase 3: the PEAD Research page (scanner, event study, event detail) and Backtests,
 * against payloads captured from the real backend and trimmed (__fixtures__). They check what is sent to
 * the API, that timing and Day 0 are shown as the exchange published them, that missing values show "—"
 * with a reason, and that the backtest refuses a look-ahead combination before it is sent.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRootRoute, createRoute, createRouter, Outlet, RouterProvider } from "@tanstack/react-router";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { NAV } from "@/lib/nav";
import formulas from "../__fixtures__/formulas.json";
import { Backtests } from "../backtests/Backtests";
import btDefaults from "./__fixtures__/bt_defaults.json";
import btRun from "./__fixtures__/bt_run.json";
import eventTcs from "./__fixtures__/event_tcs.json";
import scanner from "./__fixtures__/scanner.json";
import status from "./__fixtures__/status.json";
import study from "./__fixtures__/study.json";
import { PeadResearch } from "./PeadResearch";

interface Call { url: string; path: string; method: string; body: any }

let calls: Call[] = [];

class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}

function respond(c: Call): { status?: number; body: unknown } {
  const { path, method } = c;
  if (path.endsWith("/api/formulas")) return { body: formulas };
  if (path.endsWith("/api/watchlists")) return { body: { watchlists: [{ id: 3, name: "Core holdings", color: null, position: 0, columns: null, items: 4 }] } };
  if (path.endsWith("/api/pead/status")) return { body: status };
  if (path.endsWith("/api/pead/scanner")) return { body: scanner };
  if (path.endsWith("/api/pead/study")) return { body: study };
  if (path.includes("/api/pead/events/")) return { body: eventTcs };
  if (path.endsWith("/api/pead/events")) return { body: { rows: [eventTcs.event], total: 1 } };
  if (path.endsWith("/api/pead/calendar")) return { body: { rows: [], from: "2026-12-12", to: "2027-01-14", source: "NSE", note: "Watchlists only." } };
  if (path.endsWith("/api/backtests/defaults")) return { body: btDefaults };
  if (path.endsWith("/api/backtests/strategies")) return { body: method === "POST" ? { id: 1, version: 1 } : { strategies: [] } };
  if (path.endsWith("/api/backtests/runs")) return { body: { runs: [] } };
  if (path.endsWith("/api/backtests/run")) return { body: btRun };
  if (/\/api\/backtests\/runs\/\d+$/.test(path)) return { body: btRun };
  return { body: {} };
}

let router: ReturnType<typeof createRouter>;

function mount(path: string) {
  const root = createRootRoute({ component: () => <Outlet /> });
  const text = (v: unknown) => (typeof v === "string" ? v : undefined);
  const routes = [
    createRoute({ getParentRoute: () => root, path: "/pead", component: PeadResearch, validateSearch: (s: Record<string, unknown>) => ({ tab: text(s.tab), event: text(s.event) }) }),
    createRoute({ getParentRoute: () => root, path: "/backtests", component: Backtests, validateSearch: (s: Record<string, unknown>) => ({ run: s.run !== undefined ? Number(s.run) : undefined }) }),
    createRoute({ getParentRoute: () => root, path: "/company/$id", component: () => <div>company page</div> }),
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

const SLOW = { timeout: 4000 };
const sizes: Record<string, PropertyDescriptor | undefined> = {};
beforeAll(() => {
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

describe("navigation", () => {
  it("PEAD Research and Backtests are real pages now, not Phase 3 placeholders", () => {
    expect(NAV.find((n) => n.path === "/pead")?.phase).toBeUndefined();
    expect(NAV.find((n) => n.path === "/backtests")?.phase).toBeUndefined();
  });
});

describe("PEAD scanner", () => {
  it("lists the latest results with timing, SUE, stage and score, and filters by screen", async () => {
    mount("/pead");
    expect(await screen.findByText("TCS", {}, SLOW)).toBeInTheDocument();
    expect(screen.getByText(/6,546/)).toBeInTheDocument();                          // events in the database
    expect(screen.getByText(/Consensus surprise hidden/)).toBeInTheDocument();      // never fabricated
    const row = screen.getByText("TCS").closest("[role=row]") as HTMLElement;
    expect(within(row).getByText("Q2 FY27")).toBeInTheDocument();
    expect(within(row).getByText("Post")).toBeInTheDocument();                      // filed 15:40 IST, after the close
    expect(within(row).getByText("8 Oct 2026, 15:40 IST")).toBeInTheDocument();      // IST wall clock, not shifted
    expect(within(row).getByText("9 Oct 2026")).toBeInTheDocument();                 // Day 0 = next session
    expect(within(row).getByText("Active drift")).toBeInTheDocument();
    expect(within(row).getByText("66")).toBeInTheDocument();                        // PEAD Score, rounded
    // Change the screen: the request carries it.
    fireEvent.change(screen.getByLabelText("Screen"), { target: { value: "fresh_positive" } });
    await waitFor(() => expect(calls.some((c) => c.url.includes("screen=fresh_positive"))).toBe(true));
  });
});

describe("PEAD event detail", () => {
  it("shows when the result became public, Day 0, the SUE inputs and S/C figures apart", async () => {
    mount(`/pead?tab=events&event=${encodeURIComponent("INE467B01029:2026-09-30")}`);
    expect(await screen.findByText("When it became public", {}, SLOW)).toBeInTheDocument();
    expect(screen.getAllByText("8 Oct 2026, 15:40 IST").length).toBeGreaterThan(0);
    expect(screen.getByText("8 Oct 2026, 22:07 IST")).toBeInTheDocument();          // the later XBRL listing
    expect(screen.getByText("Post-market")).toBeInTheDocument();
    expect(screen.getByText(/EPS 38.37 vs 33.37 a year ago/)).toBeInTheDocument();
    expect(screen.getAllByText("+1.76").length).toBeGreaterThan(0);
    expect(screen.getByText("Reported figures (S and C kept apart)")).toBeInTheDocument();
    const call = calls.find((c) => c.path.includes("/api/pead/events/"));
    expect(decodeURIComponent(call?.path ?? "")).toContain("INE467B01029:2026-09-30");
  });
});

describe("PEAD event study", () => {
  it("draws groups with window averages and sends the chosen model", async () => {
    mount("/pead?tab=study");
    expect(await screen.findByText("Average CAR by window", {}, SLOW)).toBeInTheDocument();
    expect(screen.getAllByText(/Positive surprise \(SUE > 0\)/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Negative surprise \(SUE < 0\)/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Survivorship/).length).toBeGreaterThan(0);  // in the status bar and the study warnings
    fireEvent.click(screen.getByRole("radio", { name: "Market model" }));
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/api/pead/study") && c.body.model === "mm")).toBe(true));
  });
});

describe("Backtests", () => {
  it("refuses a Day 0 close condition with an open entry, then runs and reports in- and out-of-sample", async () => {
    mount("/backtests");
    expect(await screen.findByText("Strategy", {}, SLOW)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Day 0 volume ratio at least"), { target: { value: "2" } });
    expect(screen.getByText(/only known at the close/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Day 0 volume ratio at least"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: /Run backtest/ }));
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/api/backtests/run"))).toBe(true));
    const sent = calls.find((c) => c.path.endsWith("/api/backtests/run"))!.body.spec;
    expect(sent.kind).toBe("pead");
    expect(sent.filters.vol_ratio_min).toBeNull();
    expect(sent.entry).toBe("open");
    expect(await screen.findByText("Results: whole period, in-sample and out-of-sample", {}, SLOW)).toBeInTheDocument();
    expect(screen.getAllByText("Out-of-sample").length).toBeGreaterThan(0);
    expect(screen.getByText(/Warnings: read before trusting these numbers/)).toBeInTheDocument();
    expect(screen.getByText("Costs paid (charges + slippage)")).toBeInTheDocument();
    expect(screen.getByText(/Round trip on ₹1 lakh/)).toBeInTheDocument();
  });
});
