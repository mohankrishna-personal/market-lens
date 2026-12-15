import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRootRoute, createRoute, createRouter, Outlet, RouterProvider } from "@tanstack/react-router";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import events from "./__fixtures__/events.json";
import header from "./__fixtures__/header.json";
import ratios from "./__fixtures__/ratios.json";
import { Company } from "./Company";

vi.mock("@/components/PriceChart", () => ({ PriceChart: ({ minimal }: { minimal?: boolean }) => <div data-testid={minimal ? "mini-chart" : "chart"} /> }));

class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}

let calls: { url: string; method: string }[] = [];
let ratiosAvailable = true;
let refreshReply: { status: number; body: unknown } = { status: 200, body: {} };

function respond(url: string, method: string): { status: number; body: unknown } {
  const path = url.split("?")[0];
  if (path.endsWith("/refresh") && method === "POST") {
    if (refreshReply.status === 200) ratiosAvailable = true;      // statements are loaded once the refresh succeeds
    return refreshReply;
  }
  if (path.endsWith("/ratios")) return { status: 200, body: ratiosAvailable ? ratios : { available: false, reason: "No statements are loaded for this company yet." } };
  if (path.endsWith("/events")) return { status: 200, body: events };
  if (path.includes("/api/watchlists/membership")) return { status: 200, body: { isin: header.isin, watchlist_ids: [] } };
  if (path.endsWith("/api/watchlists")) return { status: 200, body: { watchlists: [] } };
  if (path.endsWith("/api/formulas")) return { status: 200, body: { formulas: [] } };
  if (/\/api\/company\/[^/]+$/.test(path)) return { status: 200, body: { ...header, refreshable: true, refresh_source: "Yahoo Finance (fallback)" } };
  return { status: 200, body: {} };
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
  calls = [];
  ratiosAvailable = true;
  refreshReply = { status: 200, body: { status: "ok", source: "Yahoo Finance (fallback)", fetched: true, new: 42, changed: 3, unchanged: 500,
    latest_quarter: "2026-09-30", previous_latest_quarter: "2026-06-30", prices_updating: false } };
  vi.stubGlobal("ResizeObserver", RO);
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    calls.push({ url: String(input), method });
    const r = respond(String(input), method);
    return new Response(JSON.stringify(r.body), { status: r.status, headers: { "Content-Type": "application/json" } });
  }));
  localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("price graph toggle", () => {
  it("shows the graph above every tab, hides it on request and remembers the choice", async () => {
    const first = mount("/company/ITC?tab=ratios");
    expect(await screen.findByTestId("mini-chart")).toBeInTheDocument();           // visible on a non-chart tab
    fireEvent.click(screen.getByRole("button", { name: /Hide graph/, pressed: true }));
    expect(screen.queryByTestId("mini-chart")).toBeNull();
    expect(localStorage.getItem("ml.company.graph")).toBe("false");
    first.unmount();

    mount("/company/ITC");                                                         // a later visit: still hidden
    expect(await screen.findByRole("heading", { name: header.name })).toBeInTheDocument();
    expect(screen.queryByTestId("mini-chart")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Show graph/ }));
    expect(await screen.findByTestId("mini-chart")).toBeInTheDocument();
    expect(localStorage.getItem("ml.company.graph")).toBe("true");
    fireEvent.keyDown(window, { key: "h" });                                       // keyboard shortcut
    expect(screen.queryByTestId("mini-chart")).toBeNull();
  });

  it("leaves the Chart tab alone: the full chart is always there", async () => {
    mount("/company/ITC?tab=chart");
    expect(await screen.findByTestId("chart")).toBeInTheDocument();
    expect(screen.queryByTestId("mini-chart")).toBeNull();
    expect(screen.getByRole("button", { name: /Hide graph|Show graph/ })).toBeDisabled();
  });
});

describe("refresh one company", () => {
  it("fetches the latest statements, reports what changed and reloads the page's numbers", async () => {
    mount("/company/ITC?tab=ratios");
    expect(await screen.findByText("Ratios by year")).toBeInTheDocument();
    const before = calls.filter((c) => c.url.endsWith("/ratios") || /\/api\/company\/[^/]+$/.test(c.url.split("?")[0])).length;
    fireEvent.click(screen.getByRole("button", { name: /Refresh ratios/ }));
    expect((await screen.findAllByText(/Updated from Yahoo Finance \(fallback\)/)).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/42 new figures, 3 revised/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/new quarter: 30 Sep 2026/).length).toBeGreaterThan(0);
    expect(calls.filter((c) => c.method === "POST" && c.url.includes(`/api/company/${header.isin}/refresh`))).toHaveLength(1);
    await waitFor(() => {
      const after = calls.filter((c) => c.url.endsWith("/ratios") || /\/api\/company\/[^/]+$/.test(c.url.split("?")[0])).length;
      expect(after).toBeGreaterThan(before);                                       // header and ratios were fetched again
    });
  });

  it("works for a company with no statements yet", async () => {
    ratiosAvailable = false;
    mount("/company/ITC?tab=ratios");
    expect(await screen.findByText("No ratios to show")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Fetch statements now/ }));
    expect(await screen.findByText("Ratios by year")).toBeInTheDocument();          // ratios appear without leaving the page
  });

  it("says plainly when the source has nothing or refuses", async () => {
    refreshReply = { status: 200, body: { status: "rejected", source: "Yahoo Finance (fallback)", fetched: true, message: "Not loaded: statements are in USD, not INR (not converted). Import a file for this company instead." } };
    mount("/company/ITC?tab=ratios");
    expect(await screen.findByText("Ratios by year")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Refresh ratios/ }));
    expect(await screen.findByText(/statements are in USD, not INR/)).toBeInTheDocument();
    cleanup();

    refreshReply = { status: 503, body: { detail: "Yahoo Finance did not answer just now (RuntimeError). It may be limiting requests; try again in a minute." } };
    mount("/company/ITC?tab=ratios");
    expect(await screen.findByText("Ratios by year")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Refresh ratios/ }));
    expect(await screen.findByText(/try again in a minute/)).toBeInTheDocument();
  });
});
