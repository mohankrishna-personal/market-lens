/**
 * Render smoke tests for the Company page against real payloads captured from the backend
 * (ITC and HDFC Bank, saved in __fixtures__). They check that every functional tab renders,
 * that missing data shows "—" (never 0), and that nothing fake appears on planned tabs.
 * The price chart needs a canvas, so it is replaced by a stub here.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRootRoute, createRoute, createRouter, Outlet, RouterProvider } from "@tanstack/react-router";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import events from "./__fixtures__/events.json";
import financials from "./__fixtures__/financials.json";
import bank from "./__fixtures__/financials_bank.json";
import header from "./__fixtures__/header.json";
import peers from "./__fixtures__/peers.json";
import ratios from "./__fixtures__/ratios.json";
import { Company } from "./Company";

vi.mock("@/components/PriceChart", () => ({ PriceChart: ({ minimal }: { minimal?: boolean }) => <div data-testid={minimal ? "mini-chart" : "chart"} /> }));

const BANK_ISIN = "INE040A01034";

class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}

function respond(url: string): unknown {
  const path = url.split("?")[0];
  if (path.includes("/api/company/NOSUCH")) return null;
  if (path.endsWith("/financials")) return url.includes(BANK_ISIN) ? bank : financials;
  if (path.endsWith("/ratios")) return ratios;
  if (path.endsWith("/peers")) return peers;
  if (path.endsWith("/events")) return events;
  if (path.includes("/api/watchlists/membership")) return { isin: "INE154A01025", watchlist_ids: [] };
  if (path.endsWith("/api/watchlists")) return { watchlists: [] };
  if (path.endsWith("/api/formulas")) return { formulas: [{ id: "opm", name: "OPM", meaning: "Operating margin.", formula: "Operating profit / sales x 100", unit: "pct", category: "margins", higher_is_better: true, notes: "" }] };
  if (path.endsWith("/api/screener/fields")) return { fields: [], default_columns: [], custom_ratios: [], operators: [], units_note: "" };
  if (path.endsWith("/api/company/HDFCBANK")) {
    return { ...header, isin: BANK_ISIN, name: "HDFC Bank Limited", nse_symbol: "HDFCBANK", is_financial: true, financial_kind: "bank" };
  }
  if (/\/api\/company\/[^/]+$/.test(path)) return header;
  return {};
}

function mount(path: string) {
  const root = createRootRoute({ component: () => <Outlet /> });
  const company = createRoute({
    getParentRoute: () => root, path: "/company/$id", component: Company,
    validateSearch: (s: Record<string, unknown>) => ({ tab: typeof s.tab === "string" ? s.tab : undefined }),
  });
  const others = ["/", "/data", "/formulas"].map((p) => createRoute({ getParentRoute: () => root, path: p, component: () => null }));
  const router = createRouter({ routeTree: root.addChildren([company, ...others]), history: createMemoryHistory({ initialEntries: [path] }) });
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

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", RO);
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const body = respond(String(input));
    if (body === null) return new Response(JSON.stringify({ detail: "No security matches 'NOSUCH'." }), { status: 404 });
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
  localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Company page", () => {
  it("shows the header with price, as-of label and explained stats, and registers the tab", async () => {
    mount("/company/ITC");
    expect(await screen.findByRole("heading", { name: header.name })).toBeInTheDocument();
    expect(screen.getAllByText(/End of day/).length).toBeGreaterThan(0);
    expect(screen.getByText("Market cap")).toBeInTheDocument();
    expect(screen.getByText("52-week range")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Export/ })).toBeEnabled();
    // Compare is a real control now: it opens the comparison page with this company as the first column.
    expect(screen.getByRole("link", { name: "Compare" })).toHaveAttribute("href", `/compare?ids=${header.isin}`);
    expect(screen.queryByRole("button", { name: /Compare \(arrives in Phase/ })).toBeNull();
    expect(screen.getByText(/Red flags and the scorecard arrive in Phase 2/)).toBeInTheDocument();
    await waitFor(() => expect(JSON.parse(localStorage.getItem("ml.tabs") ?? "[]")[0]?.isin).toBe(header.isin));
    expect(await screen.findByTestId("mini-chart")).toBeInTheDocument();           // Overview is the default tab
    expect(screen.getByText(/Source: Yahoo Finance company profile/)).toBeInTheDocument();
    expect(await screen.findByText(/DIV - RS 8 PER SH/)).toBeInTheDocument();
  });

  it("renders statements with expandable schedules and dashes for missing values", async () => {
    mount("/company/ITC?tab=financials");
    expect(await screen.findByRole("columnheader", { name: /Profit and loss/ })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /Balance sheet/ })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /Cash flow/ })).toBeInTheDocument();
    expect(screen.getAllByText("Mar 2026").length).toBeGreaterThan(0);
    const sales = screen.getByRole("rowheader", { name: /^Sales/ }).closest("tr") as HTMLElement;
    expect(sales.textContent).toContain("78,213");                                  // Indian grouping, Rs crore
    const reserves = screen.getByRole("rowheader", { name: /^Reserves/ }).closest("tr") as HTMLElement;
    expect(reserves.textContent).toContain("—");                                    // not reported: dash, never 0
    expect(reserves.textContent).not.toMatch(/\b0\b/);
    expect(screen.queryByRole("rowheader", { name: /Exceptional items/ })).toBeNull();   // schedule line starts collapsed
    screen.getByRole("button", { name: /Show breakdown of Profit before tax/ }).click();
    expect(await screen.findByRole("rowheader", { name: /Exceptional items/ })).toBeInTheDocument();
    expect(screen.getAllByText(/treated as consolidated/).length).toBeGreaterThan(0);
  });

  it("says why yearly figures are held back, on the empty view and on the dash itself", async () => {
    const reason = "Yahoo Finance's yearly figures are held back as wrong: Rs 414 crore of sales for FY26, but two quarters of that year alone add up to Rs 2,227 crore.";
    const real = globalThis.fetch;
    let body: unknown = { ...financials, periods: [], statements: financials.statements.map((s) => ({ ...s, rows: [] })), held_back: { scope: "all", reason }, notes: [] };
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) =>
      String(input).includes("/financials") ? new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } }) : real(input, init)));
    mount("/company/ITC?tab=financials");
    expect(await screen.findByText(/two quarters of that year alone add up to Rs 2,227 crore\. The quarterly results are not affected/)).toBeTruthy();

    cleanup();
    body = {
      ...financials, held_back: { scope: "sales", reason },
      statements: financials.statements.map((s) => ({ ...s, rows: s.rows.map((r) => (r.key === "revenue" ? { ...r, values: r.values.map(() => null) } : r)) })),
    };
    const { container } = mount("/company/ITC?tab=financials");
    await waitFor(() => expect(container.querySelectorAll(`td.dash[title*="held back as wrong"]`).length).toBeGreaterThan(0));
    expect([...container.querySelectorAll(`td.dash[title*="held back as wrong"]`)].every((td) => td.textContent === "—")).toBe(true);
  });

  it("uses the bank layout the API sends", async () => {
    mount("/company/HDFCBANK?tab=financials");
    expect(await screen.findByRole("rowheader", { name: /Net interest income/ })).toBeInTheDocument();
    expect(screen.getByText(/bank \/ NBFC layout/)).toBeInTheDocument();
    expect(screen.getByText("Bank")).toBeInTheDocument();                           // header badge: bank metrics apply
  });

  it("renders ratio groups, yearly history, DuPont and growth", async () => {
    mount("/company/ITC?tab=ratios");
    expect(await screen.findByText("Ratios by year")).toBeInTheDocument();
    expect(screen.getAllByText("Valuation").length).toBeGreaterThan(1);              // the tab and the ratio group
    expect(screen.getByText("DuPont analysis (5-stage)")).toBeInTheDocument();
    expect(screen.getByText(/Net profit rose in/)).toBeInTheDocument();
    expect(screen.getAllByText("ROE").length).toBeGreaterThan(0);
  });

  it("renders peers with the industry median row", async () => {
    mount("/company/ITC?tab=peers");
    expect(await screen.findByText(/Industry median/)).toBeInTheDocument();
    expect(screen.getByText("this company")).toBeInTheDocument();
    expect(screen.getByText(/Peers share the industry/)).toBeInTheDocument();
  });

  it("has no tab left for a later phase: every tab is built", async () => {
    mount("/company/ITC?tab=notes");
    expect(await screen.findByRole("tab", { name: /Notes/, selected: true })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Documents/ })).toBeInTheDocument();
    expect(screen.queryByText(/arrives in Phase/)).toBeNull();
  });

  it("gives a friendly message for an unknown company", async () => {
    mount("/company/NOSUCH");
    expect(await screen.findByText(/No company matches “NOSUCH”/)).toBeInTheDocument();
    expect(screen.getByText("⌘K")).toBeInTheDocument();
  });
});
