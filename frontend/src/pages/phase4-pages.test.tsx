/**
 * Render tests for the Phase 4 pages (Market Pulse, Alerts, Trackers) against payloads captured from the
 * real backend and trimmed (__fixtures__). They check that the gauge says which readings were left out and
 * why, that a switched-off source says so, that an alert is posted with the right shape, and that a
 * server-side validation message reaches the person.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRootRoute, createRoute, createRouter, Outlet, RouterProvider } from "@tanstack/react-router";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import rules from "./__fixtures__/alert_rules.json";
import flows from "./__fixtures__/pulse_flows.json";
import mood from "./__fixtures__/pulse_mood.json";
import surveillance from "./__fixtures__/pulse_surveillance.json";
import trackers from "./__fixtures__/trackers.json";
import { Alerts } from "./alerts/Alerts";
import { MarketPulse } from "./pulse/MarketPulse";
import { Sectors } from "./Sectors";

interface Call { url: string; path: string; method: string; body: any }
interface Reply { status?: number; body: unknown }

let calls: Call[] = [];
let override: ((c: Call) => Reply | undefined) | null = null;

class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}

const OFF = "Switched off: the source did not answer at 2026-12-16 19:05 IST (NSE refused automated access). Last good data: 2026-12-15.";

function respond(c: Call): Reply {
  const custom = override?.(c);
  if (custom) return custom;
  const { path, method } = c;
  if (path.endsWith("/api/formulas")) return { body: { formulas: [] } };
  if (path.endsWith("/api/watchlists")) return { body: { watchlists: [{ id: 3, name: "Core holdings", color: null, position: 0, columns: null, items: 4 }] } };
  if (path.endsWith("/api/workspaces")) return { body: { workspaces: [] } };
  if (path.endsWith("/api/pulse/mood")) return { body: mood };
  if (path.endsWith("/api/pulse/flows")) return { body: flows };
  if (path.endsWith("/api/pulse/surveillance")) return { body: surveillance };
  if (path.endsWith("/api/pulse/deals")) return { body: { rows: [], note: OFF } };
  if (path.endsWith("/api/pulse/breadth")) return { body: { rows: [], latest: null, note: "Breadth history is built with the evening update." } };
  if (path.endsWith("/api/pulse/delivery")) return { body: { rows: [], latest: null, shockers: [] } };
  if (path.endsWith("/api/pulse/ipos")) return { body: { open: [], upcoming: [], closed: [], note: null } };
  if (path.endsWith("/api/pulse/calendar")) return { body: { items: [], note: "Dates as notified.", sources: "NSE" } };
  if (path.endsWith("/api/pulse/announcements")) return { body: { items: [], note: null, source: "NSE corporate announcements" } };
  if (path.endsWith("/api/pulse/insider")) return { body: { insider: [], sast: [], insider_note: "Per company.", sast_note: null } };
  if (path.endsWith("/api/pulse/mcap")) return { body: { buckets: [], rule: "SEBI" } };
  if (path.endsWith("/api/pulse/feeds")) return { body: { feeds: [], built_at: null } };
  if (path.endsWith("/api/trackers")) return { body: trackers };
  if (path.endsWith("/api/trackers/industries")) return { body: { industries: ["Capital Goods", "Healthcare"] } };
  if (path.endsWith("/api/trackers/brent")) {
    return { body: { ...trackers.series.find((s) => s.id === "brent"), t: ["2026-12-12", "2026-12-15"], v: [84.1, 84.98], stocks: [], revisions: 0,
      correlation_note: "Correlation of monthly changes." } };
  }
  if (path.endsWith("/api/alerts/rules")) return { body: rules };
  if (path.endsWith("/api/alerts") && method === "GET") return { body: { alerts: [], checked_at: null, notifications: true } };
  if (path.endsWith("/api/alerts/events")) return { body: { events: [], unread: 0 } };
  return { body: {} };
}

function mount(path: string) {
  const root = createRootRoute({ component: () => <Outlet /> });
  const text = (v: unknown) => (typeof v === "string" ? v : undefined);
  const routes = [
    createRoute({ getParentRoute: () => root, path: "/pulse", component: MarketPulse }),
    createRoute({ getParentRoute: () => root, path: "/alerts", component: Alerts }),
    createRoute({ getParentRoute: () => root, path: "/sectors", component: Sectors,
      validateSearch: (s: Record<string, unknown>) => ({ name: text(s.name), view: text(s.view), series: text(s.series) }) }),
    createRoute({ getParentRoute: () => root, path: "/company/$id", component: () => <div>company page</div> }),
    createRoute({ getParentRoute: () => root, path: "/", component: () => null }),
  ];
  const router = createRouter({ routeTree: root.addChildren(routes), history: createMemoryHistory({ initialEntries: [path] }) });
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
  // Show only the widgets under test: a saved standard layout is not needed, the page reads this list.
  localStorage.setItem("ml.pulse.workspace", JSON.stringify("default"));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Market Pulse", () => {
  it("shows the gauge, its zone in words, and which readings were left out and why", async () => {
    mount("/pulse");
    expect(await screen.findByRole("heading", { name: "Market Pulse" })).toBeInTheDocument();
    expect((await screen.findAllByText(String(Math.round(mood.score as number)))).length).toBeGreaterThan(0);
    expect(screen.getAllByText("Greed").length).toBeGreaterThan(0);
    expect(screen.getByText(mood.note as string)).toBeInTheDocument();
    // The two derivatives readings are still building their 250-session history: labelled, not hidden.
    expect(screen.getAllByText("building history").length).toBe(2);
    expect(screen.getByRole("img", { name: /Market Mood 65 of 100: Greed/ })).toBeInTheDocument();
  });

  it("says plainly when a source is switched off instead of showing anything", async () => {
    mount("/pulse");
    expect(await screen.findByText(new RegExp("Switched off: the source did not answer"))).toBeInTheDocument();
    expect(await screen.findByText(/Long-term ASM/)).toBeInTheDocument();
  });

  it("filters the watchlist-aware widgets when a watchlist is chosen", async () => {
    mount("/pulse");
    const focus = await screen.findByLabelText("Focus");
    await waitFor(() => expect(focus.querySelectorAll("option").length).toBe(2));
    fireEvent.change(focus, { target: { value: "3" } });
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/api/pulse/surveillance") && c.url.includes("watchlist=3"))).toBe(true));
    expect(screen.getByText(/filtered to/)).toBeInTheDocument();
  });

  it("saves an edited layout as a named workspace", async () => {
    override = (c) => (c.path.endsWith("/api/workspaces") && c.method === "POST" ? { body: { id: 7, name: c.body.name, layout: c.body.layout, position: 1 } } : undefined);
    mount("/pulse");
    fireEvent.click(await screen.findByRole("button", { name: /Edit layout/ }));
    fireEvent.click(screen.getByRole("button", { name: "Remove Data sources" }));
    fireEvent.click(screen.getByRole("button", { name: /Save as workspace/ }));
    fireEvent.change(await screen.findByLabelText("Workspace name"), { target: { value: "Morning" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/api/workspaces") && c.method === "POST")).toBe(true));
    const post = calls.find((c) => c.path.endsWith("/api/workspaces") && c.method === "POST")!;
    expect(post.body.name).toBe("Morning");
    expect(post.body.layout.some((i: { widget: string }) => i.widget === "feeds")).toBe(false);
    expect(post.body.layout[0].widget).toBe("mood");
  });
});

describe("Alerts", () => {
  it("creates an alert with the chosen rule, scope and numbers", async () => {
    override = (c) => (c.path.endsWith("/api/alerts") && c.method === "POST" ? { body: { id: 1 } } : undefined);
    mount("/alerts");
    fireEvent.click(await screen.findByRole("button", { name: /New alert/ }));
    await screen.findByRole("option", { name: "Price crosses a level" });
    fireEvent.change(screen.getByLabelText("Stock"), { target: { value: "RELIANCE" } });
    fireEvent.change(screen.getByLabelText("Level"), { target: { value: "1400" } });
    fireEvent.click(screen.getByRole("button", { name: "Create alert" }));
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/api/alerts") && c.method === "POST")).toBe(true));
    const body = calls.find((c) => c.path.endsWith("/api/alerts") && c.method === "POST")!.body;
    expect(body).toMatchObject({ kind: "price_cross", scope: "stock", target: "RELIANCE", notify: true, params: { direction: "above", level: 1400 } });
  });

  it("shows the server's reason when an alert is refused", async () => {
    override = (c) => (c.path.endsWith("/api/alerts") && c.method === "POST" ? { status: 422, body: { detail: "Enter a number for 'Level'." } } : undefined);
    mount("/alerts");
    fireEvent.click(await screen.findByRole("button", { name: /New alert/ }));
    await screen.findByLabelText("Alert rule");
    fireEvent.click(screen.getByRole("button", { name: "Create alert" }));
    expect(await screen.findByText("Enter a number for 'Level'.")).toBeInTheDocument();
  });

  it("offers market-wide rules only for the market", async () => {
    mount("/alerts");
    fireEvent.click(await screen.findByRole("button", { name: /New alert/ }));
    const rule = await screen.findByLabelText("Alert rule");
    await screen.findByRole("option", { name: "Market Mood zone" });
    fireEvent.change(rule, { target: { value: "mood_zone" } });
    await waitFor(() => expect(screen.queryByLabelText("Stock")).toBeNull());
    expect(screen.getByLabelText("Zone")).toBeInTheDocument();
  });
});

describe("Trackers", () => {
  it("lists series by kind with their source label, and says what can only be imported", async () => {
    mount("/sectors?view=trackers&series=brent");
    expect(await screen.findByRole("heading", { name: "Trackers" })).toBeInTheDocument();
    expect((await screen.findAllByText("Brent crude")).length).toBeGreaterThan(0);
    expect(screen.getByText(/MoSPI's API serves the old 2012-base CPI only up to December 2025/)).toBeInTheDocument();
    expect(await screen.findByText(/Front-month Brent crude futures/)).toBeInTheDocument();
  });
});
