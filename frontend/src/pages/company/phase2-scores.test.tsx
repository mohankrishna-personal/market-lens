/**
 * Scorecard, red flags, valuation, pros and cons, header chips, the refresh summary and the
 * score-weight settings, rendered against payloads captured from the real backend
 * (Reliance Industries and HDFC Bank, trimmed in __fixtures__). They check that scores, peer
 * ranks and estimates are shown as sent, that missing values are "—" with their reason, and
 * that nothing a bank cannot have (Altman Z, a free-cash-flow DCF) is shown as a number.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRootRoute, createRoute, createRouter, Outlet, RouterProvider } from "@tanstack/react-router";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ScoreWeightsCard } from "@/pages/Settings";
import events from "./__fixtures__/events.json";
import headerBank from "./__fixtures__/header_bank.json";
import headerReliance from "./__fixtures__/header_reliance.json";
import prosCons from "./__fixtures__/pros_cons_reliance.json";
import scoreWeights from "./__fixtures__/score_weights.json";
import scorecardBank from "./__fixtures__/scorecard_bank.json";
import scorecardReliance from "./__fixtures__/scorecard_reliance.json";
import valuationBank from "./__fixtures__/valuation_bank.json";
import valuationReliance from "./__fixtures__/valuation_reliance.json";
import { Company } from "./Company";

vi.mock("@/components/PriceChart", () => ({ PriceChart: ({ minimal }: { minimal?: boolean }) => <div data-testid={minimal ? "mini-chart" : "chart"} /> }));

const RELIANCE = headerReliance.isin;
const BANK = headerBank.isin;
const NODATA = "INE000000000";
const NO_SCORES = "No statements are loaded for this company yet, so nothing can be scored.";

class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}

interface Call {
  url: string;
  method: string;
  body: Record<string, unknown> | null;
}
let calls: Call[] = [];
let refreshBody: unknown = {};
let refreshGate: Promise<void> = Promise.resolve();

function respond(url: string, method: string, body: Record<string, unknown> | null): unknown {
  const path = url.split("?")[0];
  if (path.endsWith("/api/scores/weights")) {
    if (method === "PUT") return { weights: body, rescored: 1987 };
    if (method === "DELETE") return { weights: scoreWeights.defaults, rescored: 1987 };
    return scoreWeights;
  }
  if (path.endsWith("/refresh") && method === "POST") return refreshBody;
  if (path.endsWith("/scorecard")) return path.includes(BANK) ? scorecardBank : path.includes(RELIANCE) ? scorecardReliance : { available: false, reason: NO_SCORES };
  if (path.endsWith("/valuation")) return path.includes(BANK) ? valuationBank : valuationReliance;
  if (path.endsWith("/pros-cons")) return path.includes(RELIANCE) ? prosCons : { available: true, pros: [], cons: [], note: prosCons.note };
  if (path.endsWith("/events")) return events;
  if (path.includes("/api/watchlists/membership")) return { isin: RELIANCE, watchlist_ids: [] };
  if (path.endsWith("/api/watchlists")) return { watchlists: [] };
  if (path.endsWith("/api/formulas")) {
    return { formulas: [{ id: "scorecard_pillar", name: "Scorecard pillar", meaning: "How the company ranks among its peers on one theme.",
      formula: "Weighted average of the pillar's inputs' percentile ranks among peers / 10", unit: "score", category: "scores", higher_is_better: true, notes: "" }] };
  }
  if (path.endsWith("/api/company/HDFCBANK")) return headerBank;
  if (path.endsWith("/api/company/NODATA")) {
    return { ...headerReliance, isin: NODATA, nse_symbol: "NODATA", name: "No Data Limited", scorecard: null, red_flags: null,
      red_flags_note: "Scores appear once statements are loaded.", business_from_filings: null };
  }
  if (/\/api\/company\/[^/]+$/.test(path)) return headerReliance;
  return {};
}

function providers(children: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={client}>
      <TooltipProvider>{children}</TooltipProvider>
    </QueryClientProvider>
  );
}

function mount(path: string) {
  const root = createRootRoute({ component: () => <Outlet /> });
  const company = createRoute({
    getParentRoute: () => root, path: "/company/$id", component: Company,
    validateSearch: (s: Record<string, unknown>) => ({ tab: typeof s.tab === "string" ? s.tab : undefined }),
  });
  const lab = createRoute({
    getParentRoute: () => root, path: "/valuation", component: () => <div>Valuation Lab page</div>,
    validateSearch: (s: Record<string, unknown>) => ({ id: typeof s.id === "string" ? s.id : undefined }),
  });
  const others = ["/", "/data", "/formulas", "/settings"].map((p) => createRoute({ getParentRoute: () => root, path: p, component: () => null }));
  const router = createRouter({ routeTree: root.addChildren([company, lab, ...others]), history: createMemoryHistory({ initialEntries: [path] }) });
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  render(providers(<RouterProvider router={router as any} />));
  return router;
}

const region = (name: string) => screen.getByRole("region", { name });
const card = (title: string) => screen.getByText(title).closest("section") as HTMLElement;
const band = (title: string) => screen.queryByRole("group", { name: `${title} band` });

beforeEach(() => {
  calls = [];
  refreshBody = {};
  refreshGate = Promise.resolve();
  vi.stubGlobal("ResizeObserver", RO);
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? (JSON.parse(init.body) as Record<string, unknown>) : null;
    calls.push({ url: String(input), method, body });
    if (String(input).split("?")[0].endsWith("/refresh")) await refreshGate;
    return new Response(JSON.stringify(respond(String(input), method, body)), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
  localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Scorecard tab", () => {
  it("shows the composite score, its three groups and each pillar with a word beside the light", async () => {
    mount("/company/RELIANCE?tab=scorecard");
    const composite = await screen.findByRole("region", { name: "Composite score" });
    expect(within(composite).getByText("44")).toBeInTheDocument();                   // 43.5 of 100
    expect(within(composite).getByText("Average")).toBeInTheDocument();              // amber, in a word
    expect(within(composite).getByText("Durability")).toBeInTheDocument();
    expect(within(composite).getByText("weight 40")).toBeInTheDocument();
    expect(within(composite).getAllByText("weight 30")).toHaveLength(2);
    expect(within(composite).getByText("Relative strength rank")).toBeInTheDocument();
    expect(within(composite).getByText("51")).toBeInTheDocument();

    const perf = region("Performance pillar");
    expect(within(perf).getByText("3.9")).toBeInTheDocument();                       // out of 10
    expect(within(perf).getByText("Weak")).toBeInTheDocument();
    expect(within(perf).queryByText("Profit growth, 3 years")).toBeNull();           // inputs start collapsed
    fireEvent.click(within(perf).getByRole("button", { name: /Show the 4 inputs/ }));
    expect(within(perf).getByText("Profit growth, 3 years")).toBeInTheDocument();
    expect(within(perf).getByRole("img", { name: "Percentile 57 of 100; 100 is best" })).toBeInTheDocument();
    expect(within(perf).getByText("Ranked among 8 peers · Oil & Gas Refining & Marketing")).toBeInTheDocument();
    expect(within(perf).getAllByText("weight 1")).toHaveLength(4);
    expect(within(perf).getByText("−16.7%")).toBeInTheDocument();                    // 1-year return, formatted by its unit

    const entry = region("Entry point pillar");
    fireEvent.click(within(entry).getByRole("button", { name: /Show the 4 inputs/ }));
    expect(within(entry).getByText("Fixed 0-100 scale, not a peer rank")).toBeInTheDocument();
    expect(within(entry).getByRole("img", { name: "Score 48 of 100; 100 is best" })).toBeInTheDocument();

    const health = region("Financial health pillar");
    fireEvent.click(within(health).getByRole("button", { name: /Show the 3 inputs/ }));
    expect(within(health).getByText("Not ranked: too few peers have this figure to rank it.")).toBeInTheDocument();
    expect(within(health).getByText("2.28")).toBeInTheDocument();                    // the value is still shown; only the rank is missing

    expect(screen.getByRole("link", { name: /Change the weights in Settings/ })).toHaveAttribute("href", "/settings");
    expect(screen.getByText(/Scores are Market Lens's own transparent model/)).toBeInTheDocument();
    expect(screen.getAllByText(/Source: nse_results, nse_xbrl, yahoo/).length).toBeGreaterThan(0);
  });

  it("lists the standard models with their components, formula and period", async () => {
    mount("/company/RELIANCE?tab=scorecard");
    const piotroski = await screen.findByRole("region", { name: "Piotroski F-score" });
    expect(within(piotroski).getByText("7")).toBeInTheDocument();
    expect(within(piotroski).getByText("7 of 9 tests passed")).toBeInTheDocument();
    expect(within(piotroski).getAllByText("Pass")).toHaveLength(7);
    expect(within(piotroski).getAllByText("Fail")).toHaveLength(2);
    expect(within(piotroski).getByText("Liquidity improved")).toBeInTheDocument();
    expect(within(piotroski).getByText("Current ratio higher than the year before")).toBeInTheDocument();
    expect(within(piotroski).getByText(/One point each for: profit > 0/)).toBeInTheDocument();
    expect(within(piotroski).getByText(/FY to Mar 2026/)).toBeInTheDocument();

    const altman = region("Altman Z-score");
    expect(within(altman).getByText("2.28")).toBeInTheDocument();
    expect(within(altman).getByText("Grey zone")).toBeInTheDocument();
    const wc = within(altman).getByRole("row", { name: /Working capital \/ total assets/ });
    expect(wc).toHaveTextContent("0.024");
    expect(wc).toHaveTextContent("1.2");
    expect(within(altman).getAllByRole("row")).toHaveLength(6);                      // header + five components

    const beneish = region("Beneish M-score");
    expect(within(beneish).getByText("−2.44")).toBeInTheDocument();
    expect(within(beneish).getByText("Below −1.78: nothing unusual")).toBeInTheDocument();
    expect(within(beneish).getAllByRole("row")).toHaveLength(9);                     // header + eight components
    expect(within(beneish).getByRole("row", { name: /Leverage index/ })).toHaveTextContent("−0.327");
  });

  it("puts fired, clean and unchecked red flags in three separate lists and never hides the unchecked", async () => {
    mount("/company/RELIANCE?tab=scorecard");
    const fired = await screen.findByRole("region", { name: "Fired" });
    expect(within(fired).getByText("Fired (1)")).toBeInTheDocument();
    expect(within(fired).getByText("Receivables or inventory outgrowing sales")).toBeInTheDocument();
    expect(within(fired).getByText("Medium severity")).toBeInTheDocument();
    expect(within(fired).getByText("Receivables grew 39% while sales grew 10%.")).toBeInTheDocument();
    expect(within(fired).getByText("Receivables growth:")).toBeInTheDocument();
    expect(within(fired).getByText("38.86%")).toBeInTheDocument();
    expect(within(fired).getByText("FY to Mar 2026")).toBeInTheDocument();
    expect(within(fired).queryByText("Promoter shares pledged")).toBeNull();

    const clean = region("Checked, nothing found");
    expect(within(clean).getByText("Checked, nothing found (12)")).toBeInTheDocument();
    expect(within(clean).getByText("Promoter shares pledged")).toBeInTheDocument();  // named even while collapsed
    expect(within(clean).queryByText("Pledged % of promoter holding:")).toBeNull();
    fireEvent.click(within(clean).getByRole("button", { name: /Show the evidence/ }));
    expect(within(clean).getByText("Pledged % of promoter holding:")).toBeInTheDocument();
    expect(within(clean).getAllByText("3.26%").length).toBeGreaterThan(0);
    expect(within(clean).getByText("as of 30 Sep 2026")).toBeInTheDocument();
    expect(within(clean).queryByText("Receivables or inventory outgrowing sales")).toBeNull();

    const unchecked = region("Could not be checked");
    expect(within(unchecked).getByText("Could not be checked (3)")).toBeInTheDocument();
    expect(within(unchecked).getByText("On an exchange surveillance list (ASM/GSM)")).toBeInTheDocument();
    expect(within(unchecked).getByText("Not checked: surveillance lists are loaded in Phase 4.")).toBeInTheDocument();
    expect(within(unchecked).getByText("Contingent liabilities")).toBeInTheDocument();

    const forensics = region("Forensics score");
    expect(within(forensics).getAllByText("90").length).toBeGreaterThan(0);
    expect(within(forensics).getByText("13 of 16 checks evaluated, 1 fired.")).toBeInTheDocument();
    expect(within(forensics).getByText(/The yearly trend uses the statement-based checks only/)).toBeInTheDocument();
    expect(within(forensics).getByTitle(/No score for the year to Mar 2021: only 3 checks could be evaluated/)).toHaveTextContent("—");
  });

  it("shows a dash with the reason for a bank's Altman Z and for a pillar that cannot be scored", async () => {
    mount("/company/HDFCBANK?tab=scorecard");
    const altman = await screen.findByRole("region", { name: "Altman Z-score" });
    expect(within(altman).getByText("—")).toBeInTheDocument();                       // null score: a dash, never 0
    expect(within(altman).getByText("Not available: not meaningful for banks, NBFCs and insurers.")).toBeInTheDocument();
    expect(within(altman).queryByText("Grey zone")).toBeNull();
    expect(within(region("Piotroski F-score")).getByText(/not meaningful for banks/)).toBeInTheDocument();

    const health = region("Financial health pillar");
    expect(within(health).getByText("—")).toBeInTheDocument();
    expect(within(health).getByText("Not scored")).toBeInTheDocument();
    expect(within(health).getByText("Not scored: only 1 of 3 inputs are available.")).toBeInTheDocument();
    fireEvent.click(within(health).getByRole("button", { name: /Show the 3 inputs/ }));
    expect(within(health).getByText("Net NPA %")).toBeInTheDocument();               // a lender's inputs, not debt to equity
    expect(within(health).queryByText("Debt to equity")).toBeNull();

    const fired = region("Fired");
    expect(within(fired).getByText("Frequent equity dilution")).toBeInTheDocument();
    expect(within(fired).getByText("Large exceptional items")).toBeInTheDocument();
    const unchecked = region("Could not be checked");
    expect(within(unchecked).getByText("Low interest coverage")).toBeInTheDocument();
    expect(within(unchecked).getAllByText(/not applied to banks and NBFCs/).length).toBeGreaterThan(0);
    expect(within(region("Forensics score")).getByText("7 of 17 checks evaluated, 2 fired.")).toBeInTheDocument();
  });

  it("says why when there is no scorecard, and the header shows only the note", async () => {
    mount("/company/NODATA?tab=scorecard");
    expect(await screen.findByText("No scorecard to show")).toBeInTheDocument();
    expect(screen.getByText(NO_SCORES)).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Scorecard and red flags" })).toBeNull();
    expect(screen.getByText(/Scores appear once statements are loaded\./)).toBeInTheDocument();
  });
});

describe("Valuation tab", () => {
  it("shows the disclaimer, each band's statistics, the quick models and comparable companies", async () => {
    const router = mount("/company/RELIANCE?tab=valuation");
    expect(await screen.findByRole("note")).toHaveTextContent(valuationReliance.disclaimer);
    expect(screen.getAllByText("14 Dec 2026").length).toBeGreaterThan(0);            // data as of
    expect(screen.getAllByText(/Source: nse_results, nse_xbrl, yahoo/).length).toBeGreaterThan(0);
    expect(screen.getByText(/Each month uses only results that had been filed by then/)).toBeInTheDocument();

    const pe = band("P/E") as HTMLElement;
    expect(within(pe).getByText("P/E")).toBeInTheDocument();
    expect(within(pe).getByText("26.10")).toBeInTheDocument();                       // mean
    expect(within(pe).getByText("25.15")).toBeInTheDocument();                       // median
    expect(within(pe).getByText("21.16")).toBeInTheDocument();                       // today
    expect(within(pe).getByText("22.21")).toBeInTheDocument();                       // mean − 1 SD
    expect(within(pe).getByText(/Today's P\/E is below its average \(more than 1 SD\)\. It is lower than 96% of the 51 months shown\./)).toBeInTheDocument();
    expect(within(pe).getByText(/historically cheap/)).toBeInTheDocument();
    expect(band("EV/EBITDA")).toBeInTheDocument();

    const quick = card("Quick models");
    const graham = within(quick).getByRole("row", { name: /Graham number/ });
    expect(within(graham).getByText("₹976.09")).toBeInTheDocument();
    expect(graham).toHaveTextContent("▼ −31.5%");                                    // price above the estimate
    expect(graham).toHaveTextContent("sqrt(22.5 x EPS x book value per share)");
    const ownPe = within(quick).getByRole("row", { name: /EPS x own 5-year median P\/E/ });
    expect(ownPe).toHaveTextContent("▲ +12.6%");
    expect(within(quick).getByText("3.21")).toBeInTheDocument();                     // PEG

    const comps = card("Comparable companies");
    const row = within(comps).getByRole("row", { name: /^P\/E/ });
    expect(row).toHaveTextContent("9.76");                                           // peer median
    expect(row).toHaveTextContent("₹592.06");                                        // implied value per share
    expect(within(comps).getByText(/Peer medians are for the industry 'Oil & Gas Refining & Marketing'/)).toBeInTheDocument();

    const dcf = card("Discounted cash flow (DCF)");
    expect(within(dcf).getByText(/No usable base case: the history-based starting assumptions leave no free cash flow/)).toBeInTheDocument();
    expect(dcf).not.toHaveTextContent("93.35");                                      // an unusable negative value is not shown as an estimate
    fireEvent.click(within(dcf).getByRole("button", { name: /Open in Valuation Lab/ }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/valuation"));
    expect(router.state.location.search).toEqual({ id: RELIANCE });
  });

  it("explains why a bank has no DCF, shows no DCF figure and still offers the Lab", async () => {
    mount("/company/HDFCBANK?tab=valuation");
    const dcf = (await screen.findByText("Discounted cash flow (DCF)")).closest("section") as HTMLElement;
    expect(within(dcf).getByText(/No free-cash-flow DCF is offered for banks, NBFCs and insurers/)).toBeInTheDocument();
    expect(within(dcf).queryByText(/Base case/)).toBeNull();
    expect(dcf).not.toHaveTextContent("₹");
    expect(within(dcf).getByRole("button", { name: /Open in Valuation Lab/ })).toBeEnabled();
    expect(band("EV/EBITDA")).toBeNull();                                            // not a lender's multiple
    expect(band("P/B")).toBeInTheDocument();
    expect(within(card("Quick models")).getByRole("row", { name: /P\/B justified by ROE/ })).toHaveTextContent("₹441.39");
    expect(screen.getByRole("note")).toHaveTextContent("An estimate from the assumptions shown, not a target price.");
  });
});

describe("Header and overview", () => {
  it("renders scorecard chips and red-flag pills, and a click opens the scorecard tab", async () => {
    const router = mount("/company/RELIANCE");
    const pill = await screen.findByRole("button", { name: "Red flag: Receivables or inventory outgrowing sales. Medium severity." });
    const strip = screen.getByRole("group", { name: "Scorecard and red flags" });
    expect(within(strip).getByRole("button", { name: /Composite score/ })).toHaveTextContent("44");
    expect(within(strip).getByRole("button", { name: /Performance/ })).toHaveTextContent("3.9");
    expect(within(strip).getByRole("button", { name: /Performance/ })).toHaveTextContent("Weak");
    expect(within(strip).getAllByRole("button")).toHaveLength(8);                    // composite + six pillars + one flag
    expect(screen.queryByText(/arrive in Phase 2/)).toBeNull();

    fireEvent.click(pill);
    expect(await screen.findByRole("region", { name: "Composite score" })).toBeInTheDocument();
    expect(router.state.location.search).toEqual({ tab: "scorecard" });
  });

  it("shows a bank's unscored pillar as a dash in the header", async () => {
    mount("/company/HDFCBANK");
    const strip = await screen.findByRole("group", { name: "Scorecard and red flags" });
    const health = within(strip).getByRole("button", { name: /Financial health/ });
    expect(health).toHaveTextContent("—");
    expect(health).toHaveTextContent("Not scored");
    expect(within(strip).getAllByRole("button", { name: /^Red flag:/ })).toHaveLength(2);
  });

  it("lists pros and cons with the rule behind each, and the business as described in filings", async () => {
    mount("/company/RELIANCE");
    const pros = await screen.findByRole("list", { name: "Pros" });
    const pro = within(pros).getByText("Profit is backed by cash: cash from operations is 2.34 times net profit.");
    expect(within(screen.getByRole("list", { name: "Cons" })).getByText("Receivables grew 39% while sales grew 10%.")).toBeInTheDocument();
    expect(screen.getByText(/Each point comes from a fixed rule/)).toBeInTheDocument();
    fireEvent.focus(pro);                                                            // the rule, period and numbers appear on focus
    expect((await screen.findAllByText("Operating cash flow at least 90% of profit")).length).toBeGreaterThan(0);
    expect(screen.getAllByText("TTM to Sep 2026").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Operating cash flow to net profit:").length).toBeGreaterThan(0);

    expect(screen.getByText(/Reports 5 business segments/)).toBeInTheDocument();
    expect(screen.getByText(/From the company's own results filings, FY26\. Source: NSE results filings \(XBRL\)\./)).toBeInTheDocument();
    expect(screen.getByText(/Source: Yahoo Finance company profile/)).toBeInTheDocument();   // the attributed profile stays beside it
  });

  it("says plainly when no pros-and-cons rule fired", async () => {
    mount("/company/HDFCBANK");
    expect(await screen.findByText("No rule fired.")).toBeInTheDocument();
    expect(screen.getByText(/Each point comes from a fixed rule/)).toBeInTheDocument();
  });
});

describe("Refresh from the exchange", () => {
  it("warns that a full refresh takes a while and then says what NSE returned", async () => {
    let release = () => {};
    refreshGate = new Promise<void>((resolve) => { release = resolve; });
    refreshBody = {
      status: "ok", source: "NSE filings (XBRL)", fetched: true, new: 420, changed: 0, unchanged: 0, latest_quarter: "2026-09-30",
      previous_latest_quarter: "2026-09-30", prices_updating: false, yahoo_error: null, message: null,
      exchange: { status: "ok", files: 40, files_loaded: 12, files_rejected: 0, earlier_years: 0, new: 420, changed: 0, quarantined: 2,
        shareholding_quarters: 12, shareholding_detailed: 12, announcements_new: 34, pledge_rows: null, message: null },
    };
    mount("/company/RELIANCE?tab=scorecard");
    fireEvent.click(await screen.findByRole("button", { name: /Refresh scores/ }));
    expect(await screen.findByText(/A full refresh can take one to two minutes/)).toBeInTheDocument();
    release();
    expect(await screen.findByText("NSE: 12 filings parsed, 2 figures held back for review, shareholding for 12 quarters, 34 new announcements.")).toBeInTheDocument();
    expect(screen.getByText(/Updated from NSE filings \(XBRL\): 420 new figures/)).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST" && c.url.includes(`/api/company/${RELIANCE}/refresh`))).toHaveLength(1);
  });

  it("shows the exchange's own message when NSE could not be read", async () => {
    const message = "NSE refused the request (403). Nothing was worked around.";
    refreshBody = { status: "ok", source: "Yahoo Finance (fallback)", fetched: true, new: 5, changed: 0, prices_updating: false, message, exchange: { status: "blocked", message } };
    mount("/company/RELIANCE?tab=scorecard");
    fireEvent.click(await screen.findByRole("button", { name: /Refresh scores/ }));
    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(screen.getByText(/Updated from Yahoo Finance \(fallback\): 5 new figures/)).toBeInTheDocument();
  });
});

describe("Score weights in Settings", () => {
  it("saves every weight as a number in one PUT, reports the recalculation and can reset", async () => {
    render(providers(<ScoreWeightsCard />));
    const roe = await screen.findByLabelText("Profitability: ROE weight");
    expect(screen.getByText(/Weights are relative within a pillar/)).toBeInTheDocument();
    expect(screen.getAllByText("lenders only").length).toBeGreaterThan(0);           // who each input applies to
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();                                                     // nothing changed yet

    fireEvent.change(roe, { target: { value: "-1" } });
    expect(screen.getByText("Enter 0 or more")).toBeInTheDocument();
    expect(save).toBeDisabled();                                                     // a negative weight is refused

    fireEvent.change(roe, { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("Composite: Momentum weight"), { target: { value: "20" } });
    expect(save).toBeEnabled();
    fireEvent.click(save);
    expect(await screen.findByText(/Weights saved\. Scores recalculated for 1,987 companies\./)).toBeInTheDocument();

    const put = calls.find((c) => c.method === "PUT");
    expect(put?.url).toBe("/api/scores/weights");
    const body = put?.body as { pillars: Record<string, Record<string, number>>; composite: Record<string, number> };
    expect(Object.keys(body).sort()).toEqual(["composite", "pillars"]);
    expect(body.composite).toEqual({ durability: 40, valuation: 30, momentum: 20 });
    expect(body.pillars.profitability).toEqual({ roe: 2, npm: 1, cfo_margin: 1, roa: 1 });
    expect(body.pillars.health).toEqual(scoreWeights.weights.pillars.health);        // untouched weights are sent as they were
    expect(Object.keys(body.pillars).sort()).toEqual(Object.keys(scoreWeights.weights.pillars).sort());
    expect(screen.getByLabelText("Composite: Momentum weight")).toHaveValue(20);     // the saved weights are what is shown

    fireEvent.click(screen.getByRole("button", { name: /Reset to defaults/ }));
    expect(await screen.findByText(/Weights reset to the defaults\. Scores recalculated for 1,987 companies\./)).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "DELETE" && c.url === "/api/scores/weights")).toHaveLength(1);
    expect(screen.getByLabelText("Composite: Momentum weight")).toHaveValue(30);
    expect(screen.getByLabelText("Profitability: ROE weight")).toHaveValue(1);
  });
});
