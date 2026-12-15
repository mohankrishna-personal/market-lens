/**
 * Segments, Shareholding and Filings & news tabs, rendered against payloads captured from the real
 * backend and trimmed (Reliance and HDFC Bank, in __fixtures__; the values are untouched).
 *
 * The backend had nothing to capture for three things, so the tests feed them inputs of their own,
 * each named "test input" where it is defined: the news feed, a credit-rating row, and my own KPI
 * rows (which are typed in by the user anyway). None of it exists outside this file.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { CompanyHeader, CustomKpis, FilingsPayload, NewsPayload, SegmentsPayload, ShareholdingPayload } from "@/lib/types";
import filingsJson from "./__fixtures__/filings.json";
import headerJson from "./__fixtures__/header.json";
import segmentsJson from "./__fixtures__/segments.json";
import bankHoldingJson from "./__fixtures__/shareholding_bank.json";
import holdingJson from "./__fixtures__/shareholding.json";
import { FilingsTab } from "./FilingsTab";
import { SegmentsTab } from "./SegmentsTab";
import { ShareholdingTab } from "./ShareholdingTab";

const ISIN = "INE002A01018";
const head = { ...headerJson, isin: ISIN, name: "Reliance Industries Limited", nse_symbol: "RELIANCE", refreshable: true } as unknown as CompanyHeader;
const SEGMENTS = segmentsJson as unknown as SegmentsPayload;
const HOLDING = holdingJson as unknown as ShareholdingPayload;
const BANK_HOLDING = bankHoldingJson as unknown as ShareholdingPayload;
const FILINGS = filingsJson as unknown as FilingsPayload;
const NO_KPIS: CustomKpis = SEGMENTS.kpis;

class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}

interface Reply {
  status?: number;
  body: unknown;
}
interface Call {
  url: string;
  method: string;
  body: unknown;
}
let calls: Call[] = [];
let route: (call: Call) => Reply | undefined = () => undefined;

const pathOf = (url: string) => url.split("?")[0];
const param = (url: string, key: string) => new URL(url, "http://local").searchParams.get(key);
const sent = (method: string, ending: string) => calls.filter((c) => c.method === method && pathOf(c.url).endsWith(ending));
const rowOf = (table: HTMLElement, name: string | RegExp) => within(table).getByRole("rowheader", { name }).closest("tr") as HTMLElement;

function mount(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <TooltipProvider>{ui}</TooltipProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  calls = [];
  route = () => undefined;
  vi.stubGlobal("ResizeObserver", RO);
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const call: Call = { url: String(input), method: init?.method ?? "GET", body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined };
    calls.push(call);
    const reply = route(call) ?? { body: {} };
    return new Response(JSON.stringify(reply.body), { status: reply.status ?? 200, headers: { "Content-Type": "application/json" } });
  }));
  localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

// ------------------------------------------------------------------------------------------------ Segments

describe("Segments tab", () => {
  const serve = (payload: unknown) => {
    route = (c) => (c.method === "GET" && pathOf(c.url).endsWith("/segments") ? { body: payload } : undefined);
  };

  it("shows the filed segment figures with a totals row, margins, the expense schedule and where they came from", async () => {
    serve(SEGMENTS);
    mount(<SegmentsTab head={head} onBasis={() => {}} />);
    const revenue = await screen.findByRole("table", { name: /^Segment revenue/ });
    expect(calls[0].url).toBe(`/api/company/${ISIN}/segments`);                      // no basis asked for: the backend picks

    expect(within(revenue).getAllByRole("columnheader")).toHaveLength(8);            // the name column + seven years
    expect(rowOf(revenue, "Retail").textContent).toContain("3,71,085");              // Reliance Retail, Mar 2026, Rs crore
    expect(rowOf(revenue, "Total of segments").textContent).toContain("13,14,033");

    const o2c = rowOf(revenue, "Oil to Chemicals (O2C)");                            // not filed under this name before FY21
    const gaps = within(o2c).getAllByText("—");
    expect(gaps).toHaveLength(2);
    expect(gaps[0].getAttribute("title")).toMatch(/nothing was filed under this name.*not treated as zero/);
    expect(within(o2c).queryByText("0")).toBeNull();

    expect(rowOf(screen.getByRole("table", { name: /^Segment margin/ }), "Digital Services").textContent).toContain("27.4%");
    const schedule = screen.getByRole("table", { name: /^Inside 'other expenses'/ });
    expect(rowOf(schedule, "Excise duty").textContent).toContain("18,456");
    expect(rowOf(schedule, "Total").textContent).toContain("1,77,745");

    const legend = screen.getByRole("list", { name: "Chart legend" });               // the stacked mix chart names every series
    expect(within(legend).getByText("Retail")).toBeInTheDocument();
    expect(within(legend).getByText(/Other segments, grouped \(Oil and Gas, Financial Services\)/)).toBeInTheDocument();

    expect(screen.getByText(/Segment revenue includes sales between segments/)).toBeInTheDocument();
    expect(screen.getByText(/Source: NSE results filings \(XBRL\) · Status: reported · Unit: Rs crore/)).toBeInTheDocument();
  });

  it("switches between value, mix and year-on-year growth, and between annual and quarterly", async () => {
    serve(SEGMENTS);
    mount(<SegmentsTab head={head} onBasis={() => {}} />);
    await screen.findByRole("table", { name: /^Segment revenue/ });

    fireEvent.click(screen.getByRole("radio", { name: "Mix %" }));
    let revenue = screen.getByRole("table", { name: /^Segment revenue/ });
    expect(rowOf(revenue, "Retail").textContent).toContain("28.2%");
    expect(rowOf(revenue, /^Total of segments/).textContent).toContain("13,14,033");   // the total stays in Rs crore, and says so
    expect(rowOf(revenue, /^Total of segments/).textContent).toContain("Rs crore");

    fireEvent.click(screen.getByRole("radio", { name: "Growth %" }));
    revenue = screen.getByRole("table", { name: /^Segment revenue/ });
    expect(rowOf(revenue, "Retail").textContent).toContain("▲+12.1%");               // direction has an arrow and a sign
    expect(rowOf(revenue, "Others").textContent).toContain("▼−30.6%");
    expect(within(rowOf(revenue, "Organized Retail")).getAllByText("—").length).toBe(7);

    fireEvent.click(screen.getByRole("radio", { name: "Value" }));
    fireEvent.click(screen.getByRole("radio", { name: "Quarterly" }));
    revenue = screen.getByRole("table", { name: /^Segment revenue/ });
    expect(within(revenue).getByRole("columnheader", { name: "Sep 2026" })).toBeInTheDocument();
    expect(rowOf(revenue, "Retail").textContent).toContain("91,717");
    expect(localStorage.getItem("ml.seg.view")).toBe(JSON.stringify("quarterly"));    // remembered
  });

  it("charts a segment when its row is picked, from the mouse or the keyboard-reachable button", async () => {
    serve(SEGMENTS);
    mount(<SegmentsTab head={head} onBasis={() => {}} />);
    const revenue = await screen.findByRole("table", { name: /^Segment revenue/ });
    const button = within(revenue).getByRole("button", { name: "Retail" });
    expect(button).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(button);
    expect(screen.getByText("Charted: Retail")).toBeInTheDocument();
    expect(screen.getByText(/Retail · Segment revenue, Rs crore/)).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: /^Segment revenue/ })).getByRole("button", { name: "Retail" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(rowOf(screen.getByRole("table", { name: /^Segment revenue/ }), "Retail"));
    expect(screen.queryByText("Charted: Retail")).toBeNull();
  });

  it("offers the basis switch only when both bases are filed, and asks the page for the other basis", async () => {
    serve(SEGMENTS);
    const onBasis = vi.fn();
    const first = mount(<SegmentsTab head={head} basis="S" onBasis={onBasis} />);
    await screen.findByRole("table", { name: /^Segment revenue/ });
    expect(calls[0].url).toBe(`/api/company/${ISIN}/segments?basis=S`);
    fireEvent.click(within(screen.getByRole("radiogroup", { name: "Basis" })).getByRole("radio", { name: "Standalone" }));
    expect(onBasis).toHaveBeenCalledWith("S");
    first.unmount();

    serve({ ...SEGMENTS, bases_available: ["C"] });
    mount(<SegmentsTab head={head} onBasis={onBasis} />);
    await screen.findByRole("table", { name: /^Segment revenue/ });
    expect(screen.queryByRole("radiogroup", { name: "Basis" })).toBeNull();
    expect(screen.getByText(/Consolidated only/)).toBeInTheDocument();
  });

  it("gives the backend's reason when there are no segments, and still offers my own KPI rows", async () => {
    serve({ available: false, kpis: NO_KPIS, bases_available: [], reason: "This company reports a single business segment in its filings." });
    mount(<SegmentsTab head={head} onBasis={() => {}} />);
    expect(await screen.findByText("This company reports a single business segment in its filings.")).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: /^Segment revenue/ })).toBeNull();
    expect(screen.getByText(NO_KPIS.label)).toBeInTheDocument();
    expect(screen.getByRole("form", { name: /my own KPI rows/ })).toBeInTheDocument();
  });

  it("shows a friendly error with a retry when the request fails", async () => {
    route = () => ({ status: 500, body: { detail: "The segment tables could not be read." } });
    mount(<SegmentsTab head={head} onBasis={() => {}} />);
    expect(await screen.findByText("This could not be loaded")).toBeInTheDocument();
    expect(screen.getByText("The segment tables could not be read.")).toBeInTheDocument();
    const before = sent("GET", "/segments").length;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(sent("GET", "/segments").length).toBeGreaterThan(before));
  });

  describe("my own KPI rows", () => {
    // Test input: rows a user might type in. They are user data by definition, not filed figures.
    const MINE: CustomKpis = {
      ...NO_KPIS,
      periods: ["2025-03-31", "2026-03-31"],
      rows: [{ name: "Retail stores", unit: "stores", values: { "2025-03-31": 19340, "2026-03-31": 19979 }, notes: { "2026-03-31": "Annual report" } }],
    };
    const fill = (label: RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

    it("labels my rows as mine, never as filed data", async () => {
      serve({ ...SEGMENTS, kpis: MINE });
      mount(<SegmentsTab head={head} onBasis={() => {}} />);
      const table = await screen.findByRole("table", { name: MINE.label });
      expect(screen.getAllByText(MINE.label).some((el) => el.tagName === "SPAN")).toBe(true);   // visible: "…typed in by me; not from a filing"
      expect(screen.getByText("imported · mine")).toBeInTheDocument();
      const row = rowOf(table, /^Retail stores/);
      expect(row.textContent).toContain("19,340");
      expect(row.textContent).toContain("19,979");
      expect(screen.getByText(/Retail stores, 31 Mar 2026: Annual report/)).toBeInTheDocument();
    });

    it("saves a value with the right PUT body and shows the row the server returns", async () => {
      let kpis = NO_KPIS;
      route = (c) => {
        if (!pathOf(c.url).includes(`/api/company/${ISIN}/`)) return undefined;
        if (c.method === "PUT" && pathOf(c.url).endsWith("/kpis")) {
          kpis = { ...NO_KPIS, periods: ["2026-03-31"], rows: [{ name: "Retail stores", unit: "stores", values: { "2026-03-31": 19979 }, notes: { "2026-03-31": "Annual report, page 12" } }] };
          return { body: kpis };
        }
        return { body: { ...SEGMENTS, kpis } };
      };
      mount(<SegmentsTab head={head} onBasis={() => {}} />);
      await screen.findByRole("form", { name: /my own KPI rows/ });
      expect(screen.getByText(/No rows yet/)).toBeInTheDocument();
      expect(screen.getByLabelText(/Period end/)).toHaveValue("2026-03-31");          // starts at the latest filed year end

      fireEvent.click(screen.getByRole("button", { name: "Save value" }));           // nothing typed yet: refused here, not sent
      expect(screen.getByRole("alert").textContent).toMatch(/Give the row a name/);
      expect(sent("PUT", "/kpis")).toHaveLength(0);

      fill(/Row name/, "Retail stores");
      fill(/^Unit/, "stores");
      fill(/Period end/, "2026-03-31");
      fill(/^Value/, "19,979");
      fill(/^Note/, "Annual report, page 12");
      fireEvent.click(screen.getByRole("button", { name: "Save value" }));

      await waitFor(() => expect(sent("PUT", "/kpis")).toHaveLength(1));
      const put = sent("PUT", "/kpis")[0];
      expect(put.url).toBe(`/api/company/${ISIN}/kpis`);
      expect(put.body).toEqual({ name: "Retail stores", period_end: "2026-03-31", value: 19979, unit: "stores", note: "Annual report, page 12" });

      const table = await screen.findByRole("table", { name: NO_KPIS.label });
      expect(rowOf(table, /^Retail stores/).textContent).toContain("19,979");
      expect(screen.getByRole("status").textContent).toBe("Saved Retail stores for 31 Mar 2026.");
      await waitFor(() => expect(sent("GET", "/segments").length).toBeGreaterThan(1));   // the tab's data was fetched again
    });

    it("shows the server's own message when a value is refused", async () => {
      let detail: unknown = "The period must be a real date (YYYY-MM-DD).";
      route = (c) => (c.method === "PUT" ? { status: 422, body: { detail } } : pathOf(c.url).endsWith("/segments") ? { body: SEGMENTS } : undefined);
      mount(<SegmentsTab head={head} onBasis={() => {}} />);
      await screen.findByRole("form", { name: /my own KPI rows/ });
      fill(/Row name/, "Retail stores");
      fill(/^Value/, "12.5");
      fireEvent.click(screen.getByRole("button", { name: "Save value" }));
      expect((await screen.findByRole("alert")).textContent).toBe("Not saved: The period must be a real date (YYYY-MM-DD).");
      expect(sent("PUT", "/kpis")[0].body).toEqual({ name: "Retail stores", period_end: "2026-03-31", value: 12.5, unit: null, note: null });

      detail = [{ type: "string_too_long", loc: ["body", "unit"], msg: "String should have at most 20 characters", input: "x" }];   // FastAPI's field errors
      fill(/^Value/, "13");
      fireEvent.click(screen.getByRole("button", { name: "Save value" }));
      await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("Not saved: unit: String should have at most 20 characters"));
    });

    it("loads a value into the form for editing, and removes a row only after a second click", async () => {
      let kpis = MINE;
      route = (c) => {
        if (c.method === "DELETE") {
          kpis = NO_KPIS;
          return { body: kpis };
        }
        if (c.method === "PUT") return { body: kpis };
        return pathOf(c.url).endsWith("/segments") ? { body: { ...SEGMENTS, kpis } } : undefined;
      };
      mount(<SegmentsTab head={head} onBasis={() => {}} />);
      await screen.findByRole("table", { name: MINE.label });

      fireEvent.click(screen.getByRole("button", { name: /Edit Retail stores, 31 Mar 2025: 19,340 stores/ }));
      expect(screen.getByLabelText(/Row name/)).toHaveValue("Retail stores");
      expect(screen.getByLabelText(/^Unit/)).toHaveValue("stores");
      expect(screen.getByLabelText(/Period end/)).toHaveValue("2025-03-31");
      expect(screen.getByLabelText(/^Value/)).toHaveValue("19340");
      expect(screen.getByRole("button", { name: "Update value" })).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Clear this value" }));     // one period only: a PUT with a null value
      await waitFor(() => expect(sent("PUT", "/kpis")).toHaveLength(1));
      expect(sent("PUT", "/kpis")[0].body).toEqual({ name: "Retail stores", period_end: "2025-03-31", value: null, unit: "stores", note: null });

      fireEvent.click(screen.getByRole("button", { name: "Remove Retail stores" }));
      expect(sent("DELETE", "/kpis")).toHaveLength(0);                               // asks first
      fireEvent.click(screen.getByRole("button", { name: "Remove 2 values" }));
      await waitFor(() => expect(sent("DELETE", "/kpis")).toHaveLength(1));
      const del = sent("DELETE", "/kpis")[0];
      expect(pathOf(del.url)).toBe(`/api/company/${ISIN}/kpis`);
      expect(param(del.url, "name")).toBe("Retail stores");
      expect(await screen.findByText(/No rows yet/)).toBeInTheDocument();
    });
  });
});

// ------------------------------------------------------------------------------------------------ Shareholding

describe("Shareholding tab", () => {
  const serve = (payload: unknown) => {
    route = (c) => (pathOf(c.url).endsWith("/shareholding") ? { body: payload } : undefined);
  };

  it("shows the pattern by quarter with changes in percentage points, and dashes with a reason for what is not filed", async () => {
    serve(HOLDING);
    mount(<ShareholdingTab head={head} />);
    const table = await screen.findByRole("table", { name: /^Shareholding pattern by category/ });
    expect(calls[0].url).toBe(`/api/company/${ISIN}/shareholding`);

    const promoter = rowOf(table, "Promoters and promoter group");
    expect(promoter.textContent).toContain("50.44%");                                // Sep 2026
    expect(promoter.textContent).toContain("50.48%");                                // Jun 2026: 50.480000000000004 in the payload
    expect(promoter.textContent).toContain("▼−0.04 pts");                            // quarter on quarter
    expect(promoter.textContent).toContain("▲+0.43 pts");                            // against a year earlier
    expect(promoter.textContent).not.toContain("NaN");

    expect(rowOf(table, "Government").textContent).toContain("0.00 pts");            // no change: no arrow, no sign
    expect(rowOf(table, "Government").textContent).not.toMatch(/[▲▼]/);

    const fii = rowOf(table, "Foreign institutions (FPI/FII)");                      // Oct 2024 has promoter and public only
    const gap = within(fii).getByText("—");
    expect(gap.getAttribute("title")).toMatch(/only the promoter and public totals are loaded for this date/);
    expect(fii.textContent).toContain("16.67%");

    expect(within(table).getByRole("columnheader", { name: /^Sep 2026\s*\(full breakdown\)$/ })).toBeInTheDocument();
    expect(within(table).getByRole("columnheader", { name: "Oct 2024" })).toBeInTheDocument();
    expect(screen.getByText(/A dot marks a quarter with the full category breakdown/)).toBeInTheDocument();

    expect(rowOf(table, "Number of shareholders").textContent).toContain("50,72,457");
    expect(screen.getAllByText(/Latest pattern filed 21 Oct 2026, 16:25 IST/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Source: NSE shareholding pattern filings \(XBRL\)/).length).toBeGreaterThan(0);
    expect(screen.getByText(/Named public holders are those the filing lists individually/)).toBeInTheDocument();

    const legend = screen.getByRole("list", { name: "Chart legend" });               // the chart's four lines are named
    for (const name of ["Promoters and promoter group", "Foreign institutions (FPI/FII)", "Domestic institutions", "Public (all non-promoter holders)"]) {
      expect(within(legend).getByText(name)).toBeInTheDocument();
    }
  });

  it("keeps promoter pledge and the depository-wide pledge figure apart", async () => {
    serve(BANK_HOLDING);                                                             // HDFC Bank: nothing pledged by promoters, 1.73% pledged in the depository
    const first = mount(<ShareholdingTab head={head} />);
    const promoter = within(await screen.findByRole("group", { name: "Promoter pledge" }));
    const depository = within(screen.getByRole("group", { name: "Pledged in the depository by any holder" }));
    expect(promoter.getAllByText("0.00%")).toHaveLength(2);                          // of promoter holding, of all shares
    expect(promoter.queryByText("1.73%")).toBeNull();
    expect(promoter.getByText(/As on 30 Sep 2026 · source: NSE pledge disclosure/)).toBeInTheDocument();
    expect(depository.getByText("1.73%")).toBeInTheDocument();
    expect(depository.getByText("not promoter pledge")).toBeInTheDocument();
    expect(depository.getByText(/says nothing about the promoters' own shares/)).toBeInTheDocument();
    expect(depository.queryByText("0.00%")).toBeNull();

    const history = screen.getByRole("table", { name: /^Pledge disclosures/ });      // every point names its source
    expect(rowOf(history, "30 Sep 2026").textContent).toContain("NSE pledge disclosure");
    const earlier = rowOf(history, "30 Jun 2026");
    expect(earlier.textContent).toContain("Shareholding pattern filing");
    expect(within(earlier).getAllByText("—").length).toBe(4);                        // promoter %, % of promoter holding, both depository columns
    first.unmount();

    serve(HOLDING);                                                                  // Reliance: a promoter figure, no depository figure
    mount(<ShareholdingTab head={head} />);
    const p2 = within(await screen.findByRole("group", { name: "Promoter pledge" }));
    const d2 = within(screen.getByRole("group", { name: "Pledged in the depository by any holder" }));
    expect(p2.getByText("3.26%")).toBeInTheDocument();                               // of promoter holding
    expect(p2.getByText("1.67%")).toBeInTheDocument();                               // of all shares
    expect(d2.getAllByText("—")).toHaveLength(2);
    expect(d2.getByText("Not in any loaded disclosure")).toBeInTheDocument();
    expect(d2.queryByText(/3\.26%|1\.67%/)).toBeNull();
  });

  it("says so when no pledge disclosure is loaded", async () => {
    serve({ ...HOLDING, pledge: [] });
    mount(<ShareholdingTab head={head} />);
    expect(await screen.findByText(/No pledge disclosure is loaded for this company/)).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Promoter pledge" })).toBeNull();
  });

  it("lists named holders against the earlier quarter, with new and no-longer-listed holders", async () => {
    const named = (HOLDING.named ?? []).map((h) => (h.name === "NPS Trust" ? { ...h, prev_pct: null, change: null, new: true } : h));
    // Test input: one holder marked new and one that dropped off; the real capture had neither.
    serve({ ...HOLDING, named, named_exited: [{ group: "public", name: "Dropped-off holder (test input)", prev_pct: 1.05 }] });
    mount(<ShareholdingTab head={head} />);
    expect(await screen.findByText("30 Sep 2026 compared with 30 Jun 2026")).toBeInTheDocument();

    const publicTable = screen.getByRole("table", { name: /^Public holders listed individually/ });
    const lic = rowOf(publicTable, "Life Insurance Corporation of India");
    expect(lic.textContent).toContain("7.11%");
    expect(lic.textContent).toContain("6.88%");
    expect(lic.textContent).toContain("▲+0.23 pts");
    const nps = rowOf(publicTable, /^NPS Trust/);
    expect(within(nps).getByText("new")).toBeInTheDocument();
    expect(within(nps).getAllByText("—")).toHaveLength(2);                            // no earlier figure, so no change either

    const promoters = screen.getByRole("table", { name: /^Promoters and promoter group/ });
    expect(within(promoters).getAllByRole("rowheader")).toHaveLength(8);             // 16 entities: collapsed to the largest 8
    expect(within(promoters).queryByRole("rowheader", { name: "Akash M Ambani" })).toBeNull();
    expect(rowOf(promoters, "Srichakra Commercials LLP").textContent).toContain("▼−0.01 pts");
    fireEvent.click(screen.getByRole("button", { name: "Show all 16 (8 more)" }));
    expect(within(screen.getByRole("table", { name: /^Promoters and promoter group/ })).getAllByRole("rowheader")).toHaveLength(16);
    expect(screen.getByRole("rowheader", { name: "Akash M Ambani" })).toBeInTheDocument();

    expect(screen.getByText("No longer listed individually")).toBeInTheDocument();
    const exited = screen.getByText(/Dropped-off holder \(test input\)/);
    expect(exited.textContent).toContain("1.05%");
    expect(exited.textContent).toContain("on 30 Jun 2026");
  });

  it("gives the backend's reason when no pattern is loaded", async () => {
    serve({ available: false, reason: "No shareholding pattern is loaded for this company yet. Press Refresh to fetch it from NSE." });
    mount(<ShareholdingTab head={head} />);
    expect(await screen.findByText("No shareholding pattern is loaded for this company yet. Press Refresh to fetch it from NSE.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Refresh this company/ })).toBeEnabled();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("shows a friendly error with a retry when the request fails", async () => {
    route = () => ({ status: 500, body: { detail: "The shareholding tables could not be read." } });
    mount(<ShareholdingTab head={head} />);
    expect(await screen.findByText("The shareholding tables could not be read.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

// ------------------------------------------------------------------------------------------------ Filings & news

describe("Filings & news tab", () => {
  // Test input: the backend had no news to capture, so these two headlines are made up for the test.
  const NEWS: NewsPayload = {
    available: true,
    query: "Reliance Industries",
    items: [
      { title: "Headline one (test input)", link: "https://example.com/news/one", publisher: "Example Wire", feed: "search", at: "2026-12-14T06:30:00Z" },
      { title: "Headline two (test input)", link: "https://example.com/news/two", publisher: "Example Times", feed: "search", at: null },
    ],
    error: null,
    source: "Google News search feed for the company name (headlines and links only)",
    note: "Headlines are matched by company name, so an item can occasionally be about a namesake. Open the link for the article; Market Lens stores no article text.",
  };
  const serve = (filings: FilingsPayload, news: NewsPayload = NEWS) => {
    route = (c) => {
      const path = pathOf(c.url);
      if (path.endsWith("/news")) return { body: news };
      if (!path.endsWith("/filings")) return undefined;
      const category = param(c.url, "category");
      return { body: category ? { ...filings, announcements: filings.announcements.filter((a) => a.category === category) } : filings };
    };
  };
  const open = (name: string) => fireEvent.click(screen.getByRole("radio", { name }));

  it("lists announcements in the exchange's words with their time, category and a link to the original", async () => {
    serve(FILINGS);
    const opened = vi.spyOn(window, "open").mockReturnValue(null);
    mount(<FilingsTab head={head} />);
    const list = await screen.findByRole("list", { name: /^Announcements/ });
    expect(calls[0].url).toBe(`/api/company/${ISIN}/filings`);
    expect(sent("GET", "/news")).toHaveLength(0);                                    // news is not fetched until asked for

    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(FILINGS.announcements.length);
    const first = within(items[0]);
    expect(first.getByText("Press Release")).toHaveClass("font-semibold");
    expect(first.getByText("11 Dec 2026, 12:09")).toBeInTheDocument();               // IST clock time, as the exchange broadcast it
    expect(first.getByText("Presentation / press release")).toBeInTheDocument();
    expect(items[0].querySelector("p")?.textContent).toBe(FILINGS.announcements[0].text);   // character for character, not reworded
    const link = first.getByRole("link", { name: "Open original: Press Release, 11 Dec 2026, 12:09" });
    expect(link).toHaveAttribute("href", "https://nsearchives.nseindia.in/corporate/kavinavora_11122026120916_SE_11122026MR_signed.pdf");
    fireEvent.click(link);                                                           // opens outside the app
    expect(opened).toHaveBeenCalledWith(FILINGS.announcements[0].link, "_blank", "noopener,noreferrer");

    expect(screen.getAllByText("Exchange broadcast time, IST.")).toHaveLength(1);    // said once, not on every row
    expect([...list.querySelectorAll("time")].every((t) => !/IST/.test(t.textContent ?? ""))).toBe(true);

    const noLink = within(items.find((li) => li.textContent?.includes("News Verification")) as HTMLElement);
    expect(noLink.getByText(/The exchange gave no document link/)).toBeInTheDocument();
    expect(noLink.queryByRole("link")).toBeNull();

    expect(screen.getByText(/Coverage: announcements from 20 Dec 2024 to 11 Dec 2026 · 328 loaded · last fetched 15 Dec 2026, 04:06 IST/)).toBeInTheDocument();
    expect(screen.getByText(/Showing the latest 8 of 328, newest first/)).toBeInTheDocument();
  });

  it("refetches one category when its chip is chosen", async () => {
    serve(FILINGS);
    mount(<FilingsTab head={head} />);
    await screen.findByRole("list", { name: /^Announcements/ });
    expect(screen.getByRole("button", { name: "All 328" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "Results 11" }));
    await waitFor(() => expect(calls.some((c) => param(c.url, "category") === "results")).toBe(true));
    await waitFor(() => expect(screen.queryByText("Press Release")).toBeNull());
    expect(screen.getByText("Outcome of Board Meeting")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Results 11" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText(/Showing the latest 1 of 11 · Results, newest first/)).toBeInTheDocument();
  });

  it("cuts long text to three lines only when it overflows, with a control to read all of it", async () => {
    const tall = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "scrollHeight");
    const short = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientHeight");
    const longText = FILINGS.announcements.reduce((a, b) => (b.text.length > a.length ? b.text : a), "");
    // jsdom has no layout: pretend only the longest announcement is taller than its three-line box.
    Object.defineProperty(HTMLElement.prototype, "scrollHeight", { configurable: true, get(this: HTMLElement) { return this.textContent === longText ? 160 : 40; } });
    Object.defineProperty(HTMLElement.prototype, "clientHeight", { configurable: true, get() { return 54; } });
    try {
      serve(FILINGS);
      mount(<FilingsTab head={head} />);
      await screen.findByRole("list", { name: /^Announcements/ });
      const toggles = screen.getAllByRole("button", { name: "Show the full text" });
      expect(toggles).toHaveLength(1);
      const text = screen.getByText(longText);
      expect(text).toHaveClass("line-clamp-3");
      expect(toggles[0]).toHaveAttribute("aria-expanded", "false");
      fireEvent.click(toggles[0]);
      expect(screen.getByText(longText)).not.toHaveClass("line-clamp-3");
      expect(screen.getByRole("button", { name: "Show less" })).toHaveAttribute("aria-expanded", "true");
    } finally {
      if (tall) Object.defineProperty(HTMLElement.prototype, "scrollHeight", tall);
      else Reflect.deleteProperty(HTMLElement.prototype, "scrollHeight");
      if (short) Object.defineProperty(HTMLElement.prototype, "clientHeight", short);
      else Reflect.deleteProperty(HTMLElement.prototype, "clientHeight");
    }
  });

  it("lists results filings with basis, audit status, filing time, whether they are loaded and the XBRL file", async () => {
    serve(FILINGS);
    mount(<FilingsTab head={head} />);
    await screen.findByRole("list", { name: /^Announcements/ });
    open("Results filings");
    const table = screen.getByRole("table", { name: /^Financial-results filings/ });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(FILINGS.results.length);
    expect(rows[0].textContent).toContain("30 Sep 2026");
    expect(rows[0].textContent).toContain("Quarter");
    expect(rows[0].textContent).toContain("Consolidated");
    expect(rows[0].textContent).toContain("Un-Audited");
    expect(rows[0].textContent).toContain("30 Oct 2026, 21:32");
    expect(rows[0].textContent).toContain("✓ Loaded");
    expect(within(rows[0]).getByRole("link", { name: /^XBRL file: consolidated results for the period ending 30 Sep 2026/ }))
      .toHaveAttribute("href", "https://nsearchives.nseindia.com/corporate/xbrl/INTEGRATED_FILING_INDAS_1750537_30102026093254_WEB.xml");
    expect(rows[1].textContent).toContain("Standalone");

    const old = rows[rows.length - 1];                                               // 2018: listed, not loaded, no file link
    expect(old.textContent).toContain("31 Mar 2018");
    expect(old.textContent).toContain("Not loaded");
    expect(within(old).queryByRole("link")).toBeNull();
    expect(within(old).getByText("—").getAttribute("title")).toMatch(/no XBRL file/);
    expect(screen.getByText(/Source: NSE financial results filings/)).toBeInTheDocument();
  });

  it("is plain about having no rating records, and shows them with their source when there are some", async () => {
    serve(FILINGS);                                                                  // the real capture has no rating rows
    const first = mount(<FilingsTab head={head} />);
    await screen.findByRole("list", { name: /^Announcements/ });
    open("Ratings");
    expect(screen.getByText("No credit-rating records loaded")).toBeInTheDocument();
    expect(screen.getByText(/That does not mean the company is unrated/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show the 15 credit-rating announcements" }));
    await waitFor(() => expect(calls.some((c) => param(c.url, "category") === "rating")).toBe(true));
    expect(screen.getByRole("radio", { name: "Announcements" })).toHaveAttribute("aria-checked", "true");
    first.unmount();

    // Test input: one made-up rating row and one with gaps, to exercise the table.
    serve({
      ...FILINGS,
      ratings: [
        { agency: "Agency (test input)", rating: "TEST AAA", action: "Reaffirmed", outlook: "Stable", rated_on: "2026-11-02", at: "2026-11-03T18:10:00+05:30", source: "NSE credit-rating disclosures" },
        { agency: null, rating: null, action: null, outlook: null, rated_on: null, at: null, source: "NSE credit-rating disclosures" },
      ],
    });
    mount(<FilingsTab head={head} />);
    await screen.findByRole("list", { name: /^Announcements/ });
    open("Ratings");
    const rows = within(screen.getByRole("table", { name: "Credit-rating disclosures" })).getAllByRole("row").slice(1);
    expect(rows[0].textContent).toContain("2 Nov 2026");
    expect(rows[0].textContent).toContain("TEST AAA");
    expect(rows[0].textContent).toContain("3 Nov 2026, 18:10");
    expect(rows[0].textContent).toContain("NSE credit-rating disclosures");
    expect(within(rows[1]).getAllByText("—")).toHaveLength(6);                       // every gap is a dash with a reason
    expect(within(rows[1]).getAllByText("—").every((el) => Boolean(el.getAttribute("title")))).toBe(true);
  });

  it("lists board meetings and corporate actions with their source", async () => {
    serve(FILINGS);
    mount(<FilingsTab head={head} />);
    await screen.findByRole("list", { name: /^Announcements/ });
    open("Board meetings and actions");
    const meetings = screen.getByRole("table", { name: /^Board meetings/ });
    const meeting = rowOf(meetings, "30 Oct 2026");
    expect(meeting.textContent).toContain("Financial Results/Fund Raising The meeting of the Board of Directors");
    expect(within(meetings).queryByRole("columnheader", { name: "Source" })).toBeNull();   // one source: named once, under the table

    const actions = screen.getByRole("table", { name: /^Dividends, bonuses, splits/ });
    const dividend = rowOf(actions, "5 Jun 2026");
    expect(dividend.textContent).toContain("DIV - RS 6 PER SH");
    expect(dividend.textContent).toContain("₹6.00");
    expect(screen.getAllByText(/^Source: NSE daily bundle\./)).toHaveLength(2);
    const bonus = rowOf(actions, "28 Oct 2024");
    expect(bonus.textContent).toContain("BONUS 1:1");
    expect(within(bonus).getByText("—").getAttribute("title")).toBe("Not a cash dividend");
  });

  it("fetches news only when the News section is opened, and links each headline to its publisher", async () => {
    serve(FILINGS, { ...NEWS, error: "The news feed did not answer just now (FetchError). Showing what was fetched earlier." });
    mount(<FilingsTab head={head} />);
    await screen.findByRole("list", { name: /^Announcements/ });
    open("Results filings");
    open("Board meetings and actions");
    expect(sent("GET", "/news")).toHaveLength(0);

    open("News");
    const list = await screen.findByRole("list", { name: /^News headlines/ });
    expect(sent("GET", "/news")).toHaveLength(1);
    expect(sent("GET", "/news")[0].url).toBe(`/api/company/${ISIN}/news`);
    const items = within(list).getAllByRole("listitem");
    expect(within(items[0]).getByRole("link", { name: "Headline one (test input)" })).toHaveAttribute("href", "https://example.com/news/one");
    expect(items[0].textContent).toContain("Example Wire");
    expect(items[0].textContent).toContain("14 Dec 2026, 12:00");                    // 06:30 UTC, shown in IST
    expect(screen.getAllByText("times in IST")).toHaveLength(1);                     // said once, in the card header
    expect(within(items[1]).getByText("—").getAttribute("title")).toMatch(/no publication time/);

    expect(screen.getByRole("status").textContent).toContain("The news feed did not answer just now (FetchError)");
    expect(screen.getByText(/Source: Google News search feed for the company name \(headlines and links only\) · searched for “Reliance Industries”/)).toBeInTheDocument();
    expect(screen.getByText(/an item can occasionally be about a namesake/)).toBeInTheDocument();

    open("Announcements");                                                           // coming back does not ask the feed again
    open("News");
    await screen.findByRole("list", { name: /^News headlines/ });
    expect(sent("GET", "/news")).toHaveLength(1);
  });

  it("shows the feed's note when there are no headlines", async () => {
    serve(FILINGS, { available: true, query: "Reliance Industries", items: [], error: null, source: NEWS.source, note: "No headlines were found for this company name in the last 120 days." });
    mount(<FilingsTab head={head} />);
    await screen.findByRole("list", { name: /^Announcements/ });
    open("News");
    expect(await screen.findByText("No headlines were found for this company name in the last 120 days.")).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: /^News headlines/ })).toBeNull();
  });

  it("shows the backend's note when no announcements are loaded", async () => {
    const note = "No announcements are loaded for this company yet. Press Refresh on this page to fetch its filings from NSE.";
    serve({ ...FILINGS, announcements: [], categories: [], results: [], board_meetings: [], actions: [], coverage: { first: null, last: null, retrieved_at: null, total: 0 }, note });
    mount(<FilingsTab head={head} />);
    expect(await screen.findByText(note)).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: /^Announcements/ })).toBeNull();
    open("Results filings");
    expect(screen.getByText("No results filings loaded")).toBeInTheDocument();
    open("Board meetings and actions");
    expect(screen.getByText("No board meetings are loaded for this company.")).toBeInTheDocument();
    expect(screen.getByText("No corporate actions are loaded for this company.")).toBeInTheDocument();
  });

  it("shows a friendly error with a retry when the request fails", async () => {
    route = () => ({ status: 500, body: { detail: "The announcements table could not be read." } });
    mount(<FilingsTab head={head} />);
    expect(await screen.findByText("The announcements table could not be read.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
