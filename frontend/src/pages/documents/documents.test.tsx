/**
 * Render tests for Documents & AI. The library, page, search, summary and AI-status fixtures were captured from the real
 * backend on a copy of the real database (three RELIANCE filings fetched from NSE on 16 Dec 2026). The answer below is
 * hand-made in the exact shape `services/assistant.answer` returns after `services/grounding` has checked it.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRootRoute, createRoute, createRouter, Outlet, RouterProvider } from "@tanstack/react-router";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import aiStatusFx from "./__fixtures__/ai_status.json";
import gridFx from "./__fixtures__/guidance_grid.json";
import guidanceFx from "./__fixtures__/guidance_laurus.json";
import listingFx from "./__fixtures__/listing.json";
import pageFx from "./__fixtures__/page5.json";
import searchFx from "./__fixtures__/search.json";
import summaryFx from "./__fixtures__/summary_q2.json";
import { AnswerView, ScreenProposal } from "./Assistant";
import { termMarks } from "./DocumentView";
import { Documents } from "./Documents";
import { ConcallGuidance } from "./Guidance";
import type { AnswerResult } from "./types";
import { NAV } from "@/lib/nav";

interface Call { url: string; path: string; method: string; body: any }
let calls: Call[] = [];
let override: ((c: Call) => unknown) | null = null;

const ANSWER: AnswerResult = {
  kind: "answer", question: "What did management say about capex?", disclaimer: "For education and research only. Not investment advice.",
  intent: "company", isin: "INE002A01018", doc_id: null, companies: [],
  sources: [
    { id: "S1", kind: "data", label: "Reliance Industries Limited: quarterly results, C (Q3 FY25 to Q2 FY27)", text: "Sales Q2 FY27: 3,32,861", doc_id: null, page: null, isin: "INE002A01018", link: { path: "/company/INE002A01018", tab: "financials" }, snippet: null, highlights: null },
    { id: "S2", kind: "document", label: "Reliance Industries Limited: Concall transcript, Q2 FY27, page 5", text: "So, the capex has started tapering down.", doc_id: "075c98ba6154dbb2", page: 5, isin: "INE002A01018", link: null, snippet: "the capex has started tapering down", highlights: [[9, 14]] },
  ],
  statements: [
    { text: "Sales for Q2 FY27 were Rs 3,32,861 crore.", sources: ["S1"], kind: "fact", status: "ok", reason: null, added_sources: [] },
    { text: "Management said the capex has started tapering down.", sources: ["S2"], kind: "fact", status: "ok", reason: null, added_sources: [] },
    { text: "Lower capex may leave more cash for the business.", sources: ["S2"], kind: "interpretation", status: "weak", reason: "Few of this statement's words appear in the cited source", added_sources: [] },
  ],
  unsourced: [{ text: "The company is a market leader.", sources: [], kind: "fact", status: "ok", reason: null, added_sources: [] }],
  withheld: [{ reason: "It contained a figure not found in the sources: 75,000.", missing: ["75,000"] }],
  not_found: ["The sources do not give next year's capex in rupees."],
  notes: [], engine: { name: "ollama", model: "qwen3:8b", seconds: 41.2, location: "on this Mac" },
};

function respond(c: Call): unknown {
  const custom = override?.(c);
  if (custom !== undefined) return custom;
  const { path } = c;
  if (path.endsWith("/api/formulas")) return { formulas: [] };
  if (path.endsWith("/api/ai/status")) return aiStatusFx;
  if (path.endsWith("/api/ai/history")) return { items: [] };
  if (path.endsWith("/api/documents")) return listingFx;
  if (path.endsWith("/api/documents/search")) return searchFx;
  if (/\/api\/documents\/[^/]+\/pages\/\d+$/.test(path)) return pageFx;
  if (/\/api\/documents\/[^/]+\/summary$/.test(path)) return summaryFx;
  if (/\/api\/documents\/[0-9a-f]+$/.test(path)) return listingFx.documents[1];
  if (path.endsWith("/api/guidance/grid")) return gridFx;
  if (path.endsWith("/api/guidance/LAURUSLABS")) return { ...guidanceFx, job: null };
  if (path.endsWith("/api/search")) return { securities: [] };
  return {};
}

function wrap(children: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}><TooltipProvider>{children}</TooltipProvider></QueryClientProvider>;
}

function mount(path: string, element?: ReactNode) {
  const root = createRootRoute({ component: () => <Outlet /> });
  const str = (v: unknown) => (typeof v === "string" ? v : undefined);
  const routes = [
    createRoute({ getParentRoute: () => root, path: "/documents", component: element ? () => <>{element}</> : Documents,
      validateSearch: (s: Record<string, unknown>) => ({ tab: str(s.tab), q: str(s.q), doc: str(s.doc), page: s.page === undefined ? undefined : Number(s.page), company: str(s.company), ask: str(s.ask), from: str(s.from) }) }),
    createRoute({ getParentRoute: () => root, path: "/guidance", component: ConcallGuidance, validateSearch: (s: Record<string, unknown>) => ({ company: str(s.company) }) }),
    createRoute({ getParentRoute: () => root, path: "/company/$id", component: () => <div>company page</div> }),
    createRoute({ getParentRoute: () => root, path: "/screener", component: () => <div>screener page</div>, validateSearch: (s: Record<string, unknown>) => ({ draft: str(s.draft) }) }),
  ];
  const router = createRouter({ routeTree: root.addChildren(routes), history: createMemoryHistory({ initialEntries: [path] }) });
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  render(wrap(<RouterProvider router={router as any} />));
  return router;
}

function noBadNumbers() {
  expect(document.body.textContent).not.toMatch(/NaN|Infinity|undefined/);
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) expect(n.textContent ?? "").not.toMatch(/\d\.\d{5,}/);
}

beforeEach(() => {
  localStorage.clear();
  calls = [];
  override = null;
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const call: Call = { url, path: url.split("?")[0], method: init?.method ?? "GET", body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined };
    calls.push(call);
    return new Response(JSON.stringify(respond(call)), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("Documents & AI: library, search and a document", () => {
  it("lists the library with company, type, period, pages and status", async () => {
    mount("/documents");
    expect(await screen.findByText("Reliance Industries Limited: Concall transcript, Q2 FY27")).toBeInTheDocument();
    expect(screen.getByText("Reliance Industries Limited: Investor presentation, Q2 FY27")).toBeInTheDocument();
    expect(screen.getAllByText("Searchable")).toHaveLength(3);
    expect(screen.getByText(/3 documents · 130 pages/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add PDF documents" })).toBeInTheDocument();
    expect(screen.queryByText(/arrives in Phase/)).toBeNull();
    noBadNumbers();
  });

  it("searches across documents and marks the matched words", async () => {
    mount("/documents?tab=search&q=subscribers");
    expect(await screen.findByText(/3 passages, best match first/)).toBeInTheDocument();
    expect(calls.some((c) => c.url.startsWith("/api/documents/search?q=subscribers"))).toBe(true);
    expect(document.querySelectorAll("mark").length).toBeGreaterThan(0);
    expect(screen.getAllByText(/page \d+/).length).toBeGreaterThanOrEqual(3);
  });

  it("opens a transcript page with its tone and the filed results, and offers a checked summary", async () => {
    mount("/documents?doc=075c98ba6154dbb2&page=5&q=subscribers");
    expect(await screen.findByText("Page 5 of 29")).toBeInTheDocument();
    expect(await screen.findByText("Tone of the call")).toBeInTheDocument();
    expect(screen.getByText("+0.63")).toBeInTheDocument();
    expect(screen.getByText("clearly positive wording")).toBeInTheDocument();
    expect(screen.getByText("Reported results for this quarter")).toBeInTheDocument();
    expect(screen.getByText("₹25,548 Cr")).toBeInTheDocument();                          // net profit, from the filed results
    expect(screen.getAllByText("+40.6%")).toHaveLength(2);                                  // net profit and EPS, year on year
    expect(screen.getByRole("button", { name: /Summarise with the local AI/ })).toBeInTheDocument();
    expect(screen.getByText(/has not been summarised yet/)).toBeInTheDocument();          // last quarter's call is in the library
    expect(document.querySelectorAll("mark").length).toBeGreaterThan(0);                  // the searched word is marked on the page
    noBadNumbers();
  });

  it("starts a summary as a background job and shows its progress", async () => {
    let polled = 0;
    override = (c) => {
      if (c.method === "POST" && c.path.endsWith("/summary")) return { id: "j1", kind: "concall", status: "running", progress: "Starting…", partial: null, result: null, error: null, seconds: null, doc_id: "075c98ba6154dbb2", isin: null, elapsed: 0 };
      if (c.path.endsWith("/api/ai/jobs/j1")) {
        polled++;
        return { id: "j1", kind: "concall", status: "running", progress: "Reading pages 1 to 6 (part 1 of 4)…", partial: null, result: null, error: null, seconds: null, doc_id: "075c98ba6154dbb2", isin: null, elapsed: 12 };
      }
      return undefined;
    };
    mount("/documents?doc=075c98ba6154dbb2");
    fireEvent.click(await screen.findByRole("button", { name: /Summarise with the local AI/ }));
    expect(await screen.findByText("Reading pages 1 to 6 (part 1 of 4)…")).toBeInTheDocument();
    expect(screen.getByText(/You can leave this page/)).toBeInTheDocument();
    expect(polled).toBeGreaterThan(0);
  });

  it("marks searched words on a page, including a quoted phrase", () => {
    expect(termMarks("Capex has started tapering down. capex", "capex")).toEqual([[0, 5], [33, 38]]);
    expect(termMarks("the order book grew", '"order book"')).toEqual([[4, 14]]);
    expect(termMarks("anything", undefined)).toEqual([]);
  });
});

describe("Documents & AI: answers", () => {
  it("shows each statement with its sources, sets apart withheld and unsourced ones, and says what is missing", async () => {
    mount("/documents", <AnswerView result={ANSWER} />);
    expect(await screen.findByText("Sales for Q2 FY27 were Rs 3,32,861 crore.")).toBeInTheDocument();
    expect(screen.getByText("reading")).toBeInTheDocument();                              // the interpretation is marked
    expect(screen.getByText("check the source")).toBeInTheDocument();                     // the weak one is flagged
    expect(screen.getByText(/1 statement was withheld/)).toBeInTheDocument();
    expect(screen.queryByText(/75,000/)).toBeNull();                                      // the invented figure is not shown…
    fireEvent.click(screen.getByRole("button", { name: "Which figures" }));
    expect(screen.getByText(/not found in the sources: 75,000/)).toBeInTheDocument();     // …until I ask which figure it was
    expect(screen.queryByText("The company is a market leader.")).toBeNull();             // unsourced: hidden by default
    fireEvent.click(screen.getByRole("button", { name: /Show, marked as unsourced/ }));
    expect(screen.getByText("The company is a market leader.")).toBeInTheDocument();
    expect(screen.getByText("no source")).toBeInTheDocument();
    expect(screen.getByText("The sources do not give next year's capex in rupees.")).toBeInTheDocument();
    expect(screen.getByText(/qwen3:8b · 41 s · on this Mac/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/\b(buy|sell|target price)\b/i);
  });

  it("opens a source from its chip, with a link to check the page", async () => {
    mount("/documents", <AnswerView result={ANSWER} />);
    const s2 = (await screen.findAllByRole("button", { name: "S2" }))[0];
    fireEvent.click(s2);
    const panel = screen.getByText(/Concall transcript, Q2 FY27, page 5/).closest("[data-source]") as HTMLElement;
    expect(within(panel).getByText("Open page 5 to check it")).toBeInTheDocument();
    expect(within(panel).getByText(/started tapering down/)).toBeInTheDocument();
  });

  it("a plain-English screen is shown with its assumptions and only put in the box on request", () => {
    const onUse = vi.fn();
    render(wrap(<ScreenProposal onUse={onUse} tr={{
      ok: true, request: "profitable companies with low debt", query: "Profit after tax > 0 AND Debt to equity < 0.5",
      explanation: "Companies that made a profit with debt below half of equity.", assumptions: ["Debt to equity < 0.5"], not_possible: [],
      fields_used: ["pat", "debt_to_equity"], attempts: 1, engine: { name: "ollama", model: "qwen3:8b", seconds: 9 },
      note: "Check the query, then press Run. The AI only wrote the query; the results come from the screener.",
    }} />));
    expect(screen.getByText("Profit after tax > 0 AND Debt to equity < 0.5")).toBeInTheDocument();
    expect(screen.getByText(/Thresholds the AI chose because you did not give a number/)).toBeInTheDocument();
    expect(onUse).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /Put it in the query box/ }));
    expect(onUse).toHaveBeenCalledWith("Profit after tax > 0 AND Debt to equity < 0.5");
  });

  it("asks through a background job and shows the answer when it is done", async () => {
    let polls = 0;
    override = (c) => {
      if (c.method === "POST" && c.path.endsWith("/api/ai/ask")) return { id: "a1", kind: "ask", status: "running", progress: "Starting…", partial: null, result: null, error: null, seconds: null, doc_id: null, isin: null, elapsed: 0 };
      if (c.path.endsWith("/api/ai/jobs/a1")) {
        polls++;
        return polls < 2
          ? { id: "a1", kind: "ask", status: "running", progress: "Reading the sources and writing…", partial: { sources: ANSWER.sources }, result: null, error: null, seconds: null, doc_id: null, isin: null, elapsed: 3 }
          : { id: "a1", kind: "ask", status: "done", progress: "", partial: null, result: ANSWER, error: null, seconds: 5, doc_id: null, isin: null, elapsed: 5 };
      }
      return undefined;
    };
    mount("/documents?tab=assistant&company=RELIANCE");
    fireEvent.change(await screen.findByLabelText("Your question"), { target: { value: "What did management say about capex?" } });
    fireEvent.click(screen.getByRole("button", { name: /^Ask/ }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path.endsWith("/api/ai/ask"))).toBe(true));
    const sent = calls.find((c) => c.method === "POST" && c.path.endsWith("/api/ai/ask"))!.body;
    expect(sent).toMatchObject({ question: "What did management say about capex?", isin: "RELIANCE", mode: "auto" });
    expect(await screen.findByText("Sales for Q2 FY27 were Rs 3,32,861 crore.", {}, { timeout: 4000 })).toBeInTheDocument();
    noBadNumbers();
  });
});

describe("Concall Guidance: one company", () => {
  // The fixture is the backend's own table for Laurus Labs' five real calls (Q2 FY26 to Q2 FY27), read on 26 Dec 2026.
  it("lines the calls up, marks the changes and links every quotation to its page", async () => {
    mount("/guidance?company=LAURUSLABS");
    const table = await screen.findByRole("table", { name: /Guidance by quarter: Laurus Labs/ });
    expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(
      expect.arrayContaining([expect.stringContaining("Q2 FY26 call"), expect.stringContaining("Q2 FY27 call")]));
    expect(within(table).getAllByText(/^= Maintained vs Q\d FY\d\d$/).length).toBeGreaterThan(0);
    // The newest call comes first.
    expect(within(table).getAllByRole("columnheader")[1]).toHaveTextContent("Q2 FY27 call");
    const capex = within(table).getByRole("rowheader", { name: /Capex/ }).closest("tr") as HTMLElement;
    expect(within(capex).getAllByText(/INR3,000 crores/).length).toBeGreaterThan(0);
    // April's rise from one year's figure to two years' cannot be worked out from the numbers: management said it.
    expect(within(capex).getByText("▲ Raised, they said")).toBeInTheDocument();
    const link = within(capex).getAllByRole("link")[0];
    expect(link).toHaveAttribute("href", expect.stringMatching(/^\/documents\?doc=[0-9a-f]+&page=\d+/));
    // Only rows seen in two or more calls at first; everything on request.
    const before = within(table).getAllByRole("rowheader").length;
    fireEvent.click(screen.getByRole("radio", { name: /Everything/ }));
    expect(within(screen.getByRole("table")).getAllByRole("rowheader").length).toBe(guidanceFx.rows.length);
    expect(guidanceFx.rows.length).toBeGreaterThan(before);
    noBadNumbers();
  });

  it("offers to read a company's calls, follows the job and shows what went wrong", async () => {
    const empty = { ...guidanceFx, columns: [], rows: [], pending: 0, job: null };
    override = (c) => {
      if (c.path.endsWith("/api/guidance/LAURUSLABS")) return c.method === "POST" ? { id: "j1", kind: "guidance", status: "running", progress: "Looking for transcripts on NSE", elapsed: 1 } : empty;
      if (c.path.endsWith("/api/ai/jobs/j1")) return { id: "j1", kind: "guidance", status: "unavailable", progress: "", elapsed: 2, error: "Ollama is not installed or could not be started." };
      return undefined;
    };
    mount("/guidance?company=LAURUSLABS");
    fireEvent.click(await screen.findByRole("button", { name: "Read the last five calls" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Ollama is not installed");
    expect(calls.filter((c) => c.method === "POST").map((c) => c.path)).toEqual(["/api/guidance/LAURUSLABS"]);
    expect(screen.getByRole("button", { name: "Read the last five calls" })).toBeEnabled();
  });
});

describe("Concall Guidance: its place in the app", () => {
  it("sits right under the Dashboard in the menu, and is no longer a tab of Documents & AI", async () => {
    expect(NAV.slice(0, 2).map((n) => [n.title, n.path])).toEqual([["Dashboard", "/"], ["Concall Guidance", "/guidance"]]);
    mount("/documents");
    expect((await screen.findAllByRole("tab")).map((t) => t.textContent)).toEqual(["Library", "Search", "AI assistant"]);
    cleanup();
    mount("/guidance");
    expect(await screen.findByRole("heading", { name: "Concall Guidance", level: 1 })).toBeInTheDocument();
  });

  it("leads back from a transcript to the company it was opened from, also after turning a page", async () => {
    const router = mount("/documents?doc=075c98ba6154dbb2&page=5&from=guidance&company=LAURUSLABS");
    fireEvent.click(await screen.findByRole("button", { name: "Next page" }));
    await waitFor(() => expect(router.state.location.search).toMatchObject({ page: 6, from: "guidance", company: "LAURUSLABS" }));
    fireEvent.click(await screen.findByRole("button", { name: "Back to Concall Guidance" }));
    expect(await screen.findByRole("table", { name: /Guidance by quarter: Laurus Labs/ })).toBeInTheDocument();
  });
});

describe("Concall Guidance: the grid", () => {
  // The fixture is the backend's own grid for real calls: Arisinfra, Emcure and Laurus Labs, Q2 FY26 to Q2 FY27, read on 26 Dec 2026.
  const row = (metric: string, company = "Emcure") => within((screen.getByRole("link", { name: new RegExp(company) }).closest("tbody") as HTMLElement).querySelectorAll("tr")[["Sales", "Margin", "Profit"].indexOf(metric)] as HTMLElement);
  const grid = async () => { mount("/guidance"); return screen.findByRole("table", { name: "Guidance by company and quarter" }); };

  it("shows Emcure's guidance as its management gave it, one short figure a cell", async () => {
    await grid();
    const sales = row("Sales").getAllByRole("button", { name: /call:/ }).map((b) => b.getAttribute("aria-label"));
    expect(sales).toEqual([
      "EMCURE sales, Q3 FY26 call: mid-teens, new. Show what was said", "EMCURE sales, Q4 FY26 call: low to mid-teen, maintained. Show what was said",
      "EMCURE sales, Q1 FY27 call: low to mid-teen, maintained. Show what was said", "EMCURE sales, Q2 FY27 call: >20%, raised. Show what was said"]);
    const margin = row("Margin").getAllByRole("button").map((b) => b.getAttribute("aria-label"));
    expect(margin[0]).toMatch(/\+300-400 bps EBITDA, new/);
    expect(margin[3]).toMatch(/\+75-100 bps EBITDA, upper end, raised/);
    expect(row("Profit").queryAllByRole("button")).toHaveLength(0);
    // The long quotation is not on the page until asked for.
    expect(screen.queryByText(/We now expect revenue growth to exceed 20%/)).toBeNull();
    noBadNumbers();
  });

  it("opens every statement behind a figure, with its page, on click", async () => {
    await grid();
    fireEvent.click(row("Sales").getByRole("button", { name: /Q2 FY27 call: >20%/ }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getAllByText(/We now expect revenue growth to exceed 20% compared to mid-teens mentioned earlier/)[0]).toBeInTheDocument();
    expect(within(dialog).getByText("Q1 FY27: low to mid-teen, now >20%.")).toBeInTheDocument();
    expect(within(dialog).getAllByRole("link", { name: /page 5 of the transcript/ })[0]).toHaveAttribute("href", expect.stringMatching(/doc=5f042349b496b44e&page=5/));
  });

  it("keeps this year's guidance apart from next year's", async () => {
    // Arisinfra, Q2 FY27: "35-40% for the year" stood, and "30-35%" answered a question about FY28.
    await grid();
    const cell = row("Sales", "Arisinfra").getByRole("button", { name: /Q2 FY27 call:/ });
    expect(cell).toHaveAttribute("aria-label", "ARIS sales, Q2 FY27 call: 35-40%, maintained. Show what was said");
    fireEvent.click(cell);
    expect(within(await screen.findByRole("dialog")).getByText(/Yes, we expect to grow around 30-35% YoY/)).toBeInTheDocument();
  });

  it("filters, sorts, shortlists and moves between quarters", async () => {
    await grid();
    const companies = () => screen.getAllByRole("rowheader").filter((h) => h.getAttribute("scope") === "rowgroup").map((h) => within(h).getByRole("link").textContent);
    expect(companies()).toEqual(["Arisinfra Solutions", "Emcure Pharmaceuticals", "Laurus Labs"]);
    fireEvent.click(screen.getByRole("button", { name: "Filters" }));
    fireEvent.click(await screen.findByRole("button", { name: /Raised/, pressed: false }));
    expect(companies()).toEqual(["Arisinfra Solutions", "Emcure Pharmaceuticals"]);
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Filter list" }), { target: { value: "laurus" } });
    expect(companies()).toEqual(["Laurus Labs"]);
    fireEvent.change(screen.getByRole("textbox", { name: "Filter list" }), { target: { value: "" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Sort" }), { target: { value: "za" } });
    expect(companies()).toEqual(["Laurus Labs", "Emcure Pharmaceuticals", "Arisinfra Solutions"]);
    expect(screen.getByLabelText("Quarters in view")).toHaveTextContent("Q3 FY26 → Q2 FY27");
    fireEvent.click(screen.getByRole("button", { name: "Earlier quarters" }));
    expect(screen.getByLabelText("Quarters in view")).toHaveTextContent("Q2 FY26 → Q1 FY27");
    fireEvent.click(screen.getByRole("button", { name: /Add Emcure/ }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT" && c.path.endsWith("/api/guidance/shortlist/INE168P01015"))).toBe(true));
  });

  it("has a dashboard that leads back to the grid, and a guide", async () => {
    await grid();
    fireEvent.click(screen.getByRole("button", { name: "Dashboard" }));
    expect(screen.getByText("Raised on the Q2 FY27 call")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Changes by metric" })).getAllByRole("button").length).toBeGreaterThan(0);
    noBadNumbers();
    fireEvent.click(within(within(screen.getByRole("table", { name: "Changes by metric" })).getByRole("row", { name: /Sales/ })).getAllByRole("button")[0]);
    expect(await screen.findByRole("table", { name: "Guidance by company and quarter" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Filters (2)" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "How to use" }));
    expect(await screen.findByRole("dialog", { name: "How to use Concall guidance" })).toBeInTheDocument();
  });

  it("offers to read a list that has not been read, and can stop", async () => {
    const waiting = { ...gridFx, companies: gridFx.companies.map((c) => ({ ...c, read: 0, unread: 0, calls: c.calls.map(() => null), rows: { sales: c.calls.map(() => null), margin: c.calls.map(() => null), profit: c.calls.map(() => null) } })) };
    const job = { id: "q1", kind: "guidance-queue", status: "running", progress: "EMCURE (1 of 3). Looking for transcripts on NSE", elapsed: 61 };
    override = (c) => {
      if (c.path.endsWith("/api/guidance/grid")) return waiting;
      if (c.path.endsWith("/api/guidance/queue") || c.path.endsWith("/api/ai/jobs/q1")) return job;
      if (c.path.endsWith("/api/guidance/queue/stop")) return { stopping: true };
      return undefined;
    };
    mount("/guidance");
    fireEvent.click(await screen.findByRole("button", { name: "Read them" }));
    expect(await screen.findByText(/EMCURE \(1 of 3\)/)).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ source: "read", quarters: 5 });
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/queue/stop"))).toBe(true));
  });
});
