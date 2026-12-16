/**
 * Phase 6: PNG/PDF sharing on the PEAD scanner, the Valuation Lab's DCF and the portfolio, and the company page's
 * Export menu with Excel templates. The picture itself is drawn on a canvas (lib/share, tested on its own), so here
 * `shareCard` is replaced by a recorder: the tests check which card each button builds from what is on screen, that
 * the DCF card says it is an estimate and not a target, and that the portfolio card is not made before the privacy
 * warning is confirmed. Fixtures are the payloads the other page tests already use (captured from the backend).
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRootRoute, createRoute, createRouter, Outlet, RouterProvider } from "@tanstack/react-router";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { ShareSpec, TableBlock } from "@/lib/share";
import type { CompanyHeader } from "@/lib/types";
import dcf from "./__fixtures__/dcf_reliance.json";
import formulas from "./__fixtures__/formulas.json";
import fx5 from "./__fixtures__/phase5.json";
import reliance from "./__fixtures__/valuation_reliance.json";
import header from "./company/__fixtures__/header.json";
import { Header } from "./company/Header";
import scanner from "./pead/__fixtures__/scanner.json";
import status from "./pead/__fixtures__/status.json";
import { PeadResearch } from "./pead/PeadResearch";
import { Portfolio } from "./portfolio/Portfolio";
import templates from "./settings/__fixtures__/templates.json";
import { ValuationLab } from "./ValuationLab";

const shared = vi.hoisted(() => [] as { spec: ShareSpec; opts: { format: string; mode: string; filename: string } }[]);
vi.mock("@/lib/share", async (importOriginal) => {
  const mod = await importOriginal<typeof import("@/lib/share")>();
  return {
    ...mod,
    shareCard: vi.fn(async (spec: ShareSpec, opts: { format: string; mode: string; filename: string }) => {
      shared.push({ spec, opts });
      return "saved";
    }),
  };
});

interface Call { url: string; path: string; method: string; body: any }
let calls: Call[] = [];

class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}

function respond(c: Call): unknown {
  const { path, method, body } = c;
  if (path.endsWith("/api/formulas")) return formulas;
  if (path.endsWith("/api/watchlists")) return { watchlists: [{ id: 3, name: "Core holdings", color: null, position: 0, columns: null, items: 4 }] };
  if (path.endsWith("/api/pead/status")) return status;
  if (path.endsWith("/api/pead/scanner")) return scanner;
  if (path.endsWith("/valuation/dcf")) return { ...dcf, method: body.method, inputs: body.inputs };
  if (path.endsWith("/api/valuation/snapshots")) return { snapshots: [] };
  if (/\/api\/company\/[^/]+\/valuation$/.test(path)) return reliance;
  if (path.endsWith("/api/portfolios") && method === "GET") return fx5.pf_list;
  if (/\/api\/portfolios\/\d+\/summary$/.test(path)) return fx5.pf_summary;
  if (path === "/api/templates") return templates.list;
  return {};
}

let router: ReturnType<typeof createRouter>;
function mount(path: string) {
  const root = createRootRoute({ component: () => <Outlet /> });
  const text = (v: unknown) => (typeof v === "string" ? v : undefined);
  const routes = [
    createRoute({ getParentRoute: () => root, path: "/pead", component: PeadResearch, validateSearch: (s: Record<string, unknown>) => ({ tab: text(s.tab), event: text(s.event) }) }),
    createRoute({ getParentRoute: () => root, path: "/valuation", component: ValuationLab, validateSearch: (s: Record<string, unknown>) => ({ id: text(s.id) }) }),
    createRoute({ getParentRoute: () => root, path: "/portfolio", component: Portfolio,
      validateSearch: (s: Record<string, unknown>) => ({ id: s.id === undefined ? undefined : Number(s.id), tab: text(s.tab) }) }),
    createRoute({ getParentRoute: () => root, path: "/company/$id", component: () => <Header head={header as unknown as CompanyHeader} watchRef={{ current: null }} /> }),
    createRoute({ getParentRoute: () => root, path: "/settings", component: () => <div>settings page</div> }),
    createRoute({ getParentRoute: () => root, path: "/compare", component: () => null }),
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
  shared.length = 0;
  vi.stubGlobal("ResizeObserver", RO);
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const call: Call = { url, path: url.split("?")[0], method: init?.method ?? "GET", body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined };
    calls.push(call);
    if (call.path.endsWith(".xlsx")) return new Response(new Blob(["PK"]), { status: 200 });
    return new Response(JSON.stringify(respond(call)), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: () => undefined }));
  localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

/** Opens a dropdown menu from its trigger and returns the menu. */
async function openMenu(trigger: HTMLElement) {
  fireEvent.keyDown(trigger, { key: "Enter" });
  return screen.findByRole("menu");
}
const firstColumn = (spec: ShareSpec) => ((spec.blocks.find((b) => b.type === "table") as TableBlock).rows.map((r) => {
  const c = r[0];
  return typeof c === "object" && c ? c.text : c;
}));

describe("Share: PEAD scanner", () => {
  it("shares the table as a picture, in the order shown on screen", async () => {
    mount("/pead");
    expect(await screen.findByText("TCS", {}, SLOW)).toBeInTheDocument();
    const share = screen.getByRole("button", { name: /^Share/ });
    expect(share).toBeEnabled();

    // Sort by company: the card follows the table.
    fireEvent.click(screen.getByRole("button", { name: /^Company/ }));
    const onScreen = () => screen.getAllByRole("row").map((r) => within(r).queryByRole("link")?.textContent).filter(Boolean);
    await waitFor(() => expect(onScreen()).toEqual([...scanner.rows.map((r) => r.symbol)].sort()));

    fireEvent.click(within(await openMenu(share)).getByRole("menuitem", { name: /Save image/ }));
    await waitFor(() => expect(shared).toHaveLength(1));
    const { spec, opts } = shared[0];
    expect(opts).toMatchObject({ format: "png", mode: "save", filename: "PEAD_scanner_recent_60" });
    expect(spec.title).toBe(`PEAD scanner: ${scanner.screens.recent.name}`);
    expect(firstColumn(spec).map((t) => String(t).replace(" (S)", ""))).toEqual(onScreen());
    expect(JSON.stringify(spec)).not.toMatch(/NaN|Infinity/);
  });
});

describe("Share: Valuation Lab DCF", () => {
  it("shares the current result as a PDF that says it is an estimate, not a target", async () => {
    mount("/valuation?id=RELIANCE");
    expect(await screen.findByRole("heading", { name: "Reliance Industries Limited" })).toBeInTheDocument();
    const share = await screen.findByRole("button", { name: /^Share$/ }, SLOW);
    await waitFor(() => expect(share).toBeEnabled(), SLOW);              // only once the result matches the inputs
    fireEvent.click(within(await openMenu(share)).getByRole("menuitem", { name: /Save PDF/ }));
    await waitFor(() => expect(shared).toHaveLength(1));
    const { spec, opts } = shared[0];
    expect(opts).toMatchObject({ format: "pdf", mode: "save", filename: "RELIANCE_DCF_fcff" });
    expect(spec.title).toContain("Reliance Industries Limited");
    expect(spec.badges?.map((b) => b.text)).toContain("Estimate, not a target");
    expect(spec.subtitle).toContain("not a target price");
    expect(JSON.stringify(spec)).not.toMatch(/NaN|Infinity/);
  });
});

describe("Share: portfolio", () => {
  it("warns about personal data before any picture is made", async () => {
    mount("/portfolio");
    expect(await screen.findByRole("heading", { name: /Long term/ })).toBeInTheDocument();
    const share = await screen.findByRole("button", { name: /^Share/ });
    await waitFor(() => expect(share).toBeEnabled());
    fireEvent.click(within(await openMenu(share)).getByRole("menuitem", { name: /Save image/ }));
    expect(await screen.findByText(/The picture contains your holdings, trades, amounts and gains/)).toBeInTheDocument();
    expect(shared).toHaveLength(0);                                          // nothing made yet
    fireEvent.click(screen.getByRole("button", { name: "Export" }));
    await waitFor(() => expect(shared).toHaveLength(1));
    expect(shared[0].spec.title).toBe("Long term");
    expect(shared[0].spec.badges?.map((b) => b.text)).toContain("Personal data");
  });
});

describe("Company header: Export menu", () => {
  it("offers the standard workbook and each template, and downloads the filled template", async () => {
    mount(`/company/${header.isin}`);
    const trigger = await screen.findByRole("button", { name: /^Export/ });
    const menu = await openMenu(trigger);
    expect(within(menu).getByRole("menuitem", { name: /Standard workbook/ })).toBeInTheDocument();
    const fill = await within(menu).findByRole("menuitem", { name: /Fill My model/ });
    expect(within(fill).getByText("Default")).toBeInTheDocument();
    expect(within(menu).getByRole("menuitem", { name: /Manage templates/ })).toBeInTheDocument();
    fireEvent.click(fill);
    await waitFor(() => expect(calls.some((c) => c.path === `/api/company/${header.isin}/export-template/1.xlsx`)).toBe(true));
  });

  it("still downloads the standard workbook", async () => {
    mount(`/company/${header.isin}`);
    const menu = await openMenu(await screen.findByRole("button", { name: /^Export/ }));
    fireEvent.click(within(menu).getByRole("menuitem", { name: /Standard workbook/ }));
    await waitFor(() => expect(calls.some((c) => c.path === `/api/company/${header.isin}/export.xlsx`)).toBe(true));
  });

  it("Manage templates opens Settings at the templates card", async () => {
    mount(`/company/${header.isin}`);
    const menu = await openMenu(await screen.findByRole("button", { name: /^Export/ }));
    fireEvent.click(within(menu).getByRole("menuitem", { name: /Manage templates/ }));
    expect(await screen.findByText("settings page")).toBeInTheDocument();
    expect(router.state.location.hash).toBe("templates");
  });
});
