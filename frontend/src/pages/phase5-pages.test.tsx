/**
 * Render tests for the Phase 5 pages (Portfolio, Journal, Master Tracker, Settings: tax rates and backup).
 * `__fixtures__/phase5.json` was captured from the real backend running on the seeded test market of
 * backend/tests/test_portfolio_service.py (made-up trades, not real ones). The tests check that missing costs
 * are named, not hidden; that tax figures and the confirm-the-rates prompt appear; that personal exports warn
 * first; that a restore asks before replacing anything; and that forms post the right shapes.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRootRoute, createRoute, createRouter, Outlet, RouterProvider } from "@tanstack/react-router";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import fx from "./__fixtures__/phase5.json";
import { Journal } from "./journal/Journal";
import { Portfolio } from "./portfolio/Portfolio";
import { BackupCard, TaxRatesCard } from "./settings/BackupTax";
import { MasterTracker } from "./watchlists/MasterTracker";

interface Call { url: string; path: string; method: string; body: any; form?: FormData }
interface Reply { status?: number; body: unknown; raw?: Blob }

let calls: Call[] = [];
let override: ((c: Call) => Reply | undefined) | null = null;

class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}

function respond(c: Call): Reply {
  const custom = override?.(c);
  if (custom) return custom;
  const { path, method } = c;
  if (path.endsWith("/api/formulas")) return { body: { formulas: [] } };
  if (path.endsWith("/api/watchlists")) return { body: { watchlists: [{ id: 3, name: "Core", color: null, position: 0, columns: null, items: 2 }] } };
  if (path.endsWith("/api/portfolios") && method === "GET") return { body: fx.pf_list };
  if (/\/api\/portfolios\/\d+\/summary$/.test(path)) return { body: fx.pf_summary };
  if (/\/api\/portfolios\/\d+\/transactions$/.test(path) && method === "GET") return { body: fx.pf_txns };
  if (/\/api\/portfolios\/\d+\/transactions$/.test(path) && method === "POST") return { body: fx.pf_txns.transactions[0] };
  if (/\/api\/portfolios\/\d+\/tax$/.test(path)) return { body: fx.pf_tax };
  if (/\/api\/portfolios\/\d+\/diagnostics$/.test(path)) return { body: fx.pf_diagnostics };
  if (/\/api\/portfolios\/\d+\/performance$/.test(path)) return { body: fx.pf_performance };
  if (/\/api\/portfolios\/\d+\/export\.xlsx$/.test(path)) return { body: null, raw: new Blob(["PK"]) };
  if (path.endsWith("/api/journal") && method === "GET") return { body: fx.journal };
  if (path.endsWith("/api/master-tracker") && method === "GET") return { body: fx.master_tracker };
  if (path.endsWith("/api/portfolio/tax-rules") && method === "GET") return { body: fx.tax_rules };
  if (path.endsWith("/api/portfolio/tax-rules") && method === "PUT") return { body: c.body };
  if (path.endsWith("/api/backup/safety")) return { body: { backups: [] } };
  if (path.endsWith("/api/backup/inspect")) {
    return { body: { app: "market-lens", format: 1, app_version: "0.1.0", created_at: "2026-12-16T10:00:00+00:00", note: "",
      counts: { portfolios: 2, portfolio_txns: 48, journal_entries: 7, watchlists: 3 } } };
  }
  if (path.endsWith("/api/backup/restore")) return { body: { restored: true, safety_backup: "/x/backups/before-restore_a.mlbackup.zip", counts: {} } };
  return { body: {} };
}

function mount(path: string, element?: () => ReactElement) {
  const root = createRootRoute({ component: () => <Outlet /> });
  const routes = [
    createRoute({ getParentRoute: () => root, path: "/portfolio", component: Portfolio,
      validateSearch: (s: Record<string, unknown>) => ({ id: s.id === undefined ? undefined : Number(s.id), tab: typeof s.tab === "string" ? s.tab : undefined }) }),
    createRoute({ getParentRoute: () => root, path: "/journal", component: Journal }),
    createRoute({ getParentRoute: () => root, path: "/x", component: element ?? (() => null) }),
    createRoute({ getParentRoute: () => root, path: "/company/$id", component: () => <div>company page</div> }),
    createRoute({ getParentRoute: () => root, path: "/settings", component: () => null }),
    createRoute({ getParentRoute: () => root, path: "/pead", component: () => null }),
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
    const form = init?.body instanceof FormData ? init.body : undefined;
    const call: Call = { url, path: url.split("?")[0], method: init?.method ?? "GET", form,
      body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined };
    calls.push(call);
    const reply = respond(call);
    if (reply.raw) return new Response(reply.raw, { status: 200 });
    return new Response(JSON.stringify(reply.body), { status: reply.status ?? 200, headers: { "Content-Type": "application/json" } });
  }));
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: () => undefined }));
  localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Portfolio", () => {
  it("shows totals, names holdings whose cost is unknown and says what XIRR left out", async () => {
    mount("/portfolio");
    expect(await screen.findByRole("heading", { name: /Long term/ })).toBeInTheDocument();
    expect(await screen.findByText("₹45,620")).toBeInTheDocument();         // value
    expect(screen.getByText("₹28,510")).toBeInTheDocument();               // invested (known costs)
    expect(screen.getByText(/Excludes ₹15,020 of holdings whose cost is not recorded/)).toBeInTheDocument();
    expect(screen.getByText(/Left out of XIRR: HDFCBANK \(purchase price not recorded\)/)).toBeInTheDocument();
    expect(screen.getByText("+4.8%")).toBeInTheDocument();                 // XIRR 4.85%
    expect(screen.getByText(/BONUS 1:1: 5 → 10 shares/)).toBeInTheDocument();
  });

  it("capital gains: the year's estimate and a prompt to confirm the rates", async () => {
    mount("/portfolio?tab=tax");
    expect(await screen.findByText(/Please confirm them in/)).toBeInTheDocument();
    expect(screen.getByText("₹308.75")).toBeInTheDocument();
    expect(screen.getByText(/Short-term at 15% on ₹1,979/)).toBeInTheDocument();
    expect(screen.getAllByText("Long term").length).toBeGreaterThan(0);
  });

  it("diagnostics: the diversification score and its parts", async () => {
    mount("/portfolio?tab=diagnostics");
    expect(await screen.findByText("43 / 100")).toBeInTheDocument();
    expect(screen.getByText("Number of holdings")).toBeInTheDocument();
    expect(screen.getByText(/of value is in companies with at least one red flag/)).toBeInTheDocument();
  });

  it("adds a trade with the right shape", async () => {
    mount("/portfolio");
    fireEvent.click(await screen.findByRole("button", { name: /Add trade/ }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText("Security"), { target: { value: "INE002A01018" } });
    fireEvent.change(within(dialog).getByLabelText("Quantity"), { target: { value: "3" } });
    fireEvent.change(within(dialog).getByLabelText("Price per share (₹)"), { target: { value: "1290.5" } });
    fireEvent.change(within(dialog).getByLabelText("Charges"), { target: { value: "12" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Add" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && /transactions$/.test(c.path))).toBe(true));
    const body = calls.find((c) => c.method === "POST" && /transactions$/.test(c.path))!.body;
    expect(body).toMatchObject({ isin: "INE002A01018", kind: "buy", quantity: "3", price: "1290.5", charges: "12", stt: "0" });
  });

  it("warns before exporting personal data", async () => {
    mount("/portfolio");
    fireEvent.click(await screen.findByRole("button", { name: /Export/ }));
    expect(await screen.findByText(/contains your holdings, trades, amounts and gains/)).toBeInTheDocument();
    expect(calls.some((c) => c.path.endsWith("export.xlsx"))).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Export" }));
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("export.xlsx"))).toBe(true));
  });
});

describe("Journal", () => {
  it("shows the statistics and setups from closed trades", async () => {
    mount("/journal");
    expect(await screen.findByRole("heading", { name: "Journal" })).toBeInTheDocument();
    expect((await screen.findAllByText("100%")).length).toBe(2);           // the win rate, overall and for the setup
    expect(screen.getAllByText("+2.00R").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Breakout").length).toBeGreaterThan(0);
    expect(screen.getByText("small sample")).toBeInTheDocument();
  });
});

describe("Master Tracker", () => {
  it("combines the scores, institutional change, my note and conviction", async () => {
    mount("/x", () => <MasterTracker />);
    expect(await screen.findByText("Retail and Jio")).toBeInTheDocument();
    expect(screen.getByText("+0.70 pp")).toBeInTheDocument();              // FII +0.4, DII +0.3
    fireEvent.change(screen.getByLabelText("Conviction for RELIANCE"), { target: { value: "4" } });
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH" && c.body?.conviction === 4)).toBe(true));
  });
});

describe("Settings", () => {
  it("tax rates: confirming saves them as confirmed", async () => {
    mount("/x", () => <TaxRatesCard />);
    expect(await screen.findByText("Please confirm")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /These rates are right/ }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT" && c.body?.confirmed === true)).toBe(true));
    expect(await screen.findByText(/Confirmed by you/)).toBeInTheDocument();
  });

  it("restore shows what the backup holds and asks before replacing anything", async () => {
    mount("/x", () => <BackupCard />);
    const input = await screen.findByLabelText("Backup file to restore");
    fireEvent.change(input, { target: { files: [new File(["zip"], "b.mlbackup.zip", { type: "application/zip" })] } });
    expect(await screen.findByText(/2 portfolios · 48 transactions/)).toBeInTheDocument();
    expect(calls.some((c) => c.path.endsWith("/api/backup/restore"))).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Replace and restore" }));
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/api/backup/restore") && c.form?.get("confirm") === "replace")).toBe(true));
    expect(await screen.findByText(/Your data before the restore was saved as before-restore_a.mlbackup.zip/)).toBeInTheDocument();
  });
});
