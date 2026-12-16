/**
 * Runtime smoke test for the price chart. jsdom has no canvas, so drawing calls go to a
 * do-nothing 2D context; everything else is the real charting library, fed a real payload
 * (ITC, 150 sessions, every indicator, Nifty 50 overlay, one dividend marker). This catches
 * wrong options, bad series data and pane or marker mistakes; it does not check pixels.
 * The P/E and P/B bands use ITC's real valuation history (valuation_itc.json).
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PriceChart } from "@/components/PriceChart";
import { TooltipProvider } from "@/components/ui/tooltip";
import prices from "./__fixtures__/prices.json";
import valuation from "./__fixtures__/valuation_itc.json";

vi.mock("@/lib/utils", async (original) => {
  const real = await original<typeof import("@/lib/utils")>();
  const colors: Record<string, string> = {
    "--surface": "#ffffff", "--text-muted": "#566070", "--text-faint": "#8791a0", "--grid": "#eceff3", "--border": "#e0e4ea",
    "--border-strong": "#c9d0da", "--up-fill": "#1ea457", "--down-fill": "#dc3c3d", "--accent": "#4252d6", "--text": "#141a22",
    "--s1": "#257de0", "--s2": "#f47230", "--s3": "#00b894", "--s4": "#f2a600", "--s5": "#ee7fac", "--s6": "#008a17", "--s7": "#6a4ce2", "--s8": "#ec4647",
  };
  return { ...real, cssVar: (name: string) => colors[name] ?? "#888888" };
});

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

let requested: string[] = [];
let valuationReply: unknown = valuation;
const errors: unknown[] = [];
const valuationCalls = () => requested.filter((u) => u.includes("/valuation"));

/** Open the Indicators menu and return its two band items. */
async function openBandMenu() {
  fireEvent.keyDown(screen.getByRole("button", { name: /^Indicators/ }), { key: "Enter" });
  const menu = await screen.findByRole("menu");
  return {
    menu,
    pe: within(menu).getByRole("menuitemcheckbox", { name: /P\/E band/ }),
    pb: within(menu).getByRole("menuitemcheckbox", { name: /P\/B band/ }),
  };
}

function mount(minimal = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <PriceChart id="INE154A01025" isin="INE154A01025" minimal={minimal} />
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  requested = [];
  valuationReply = valuation;
  errors.length = 0;
  localStorage.clear();
  vi.stubGlobal("ResizeObserver", RO);
  vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }));
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => noopContext as unknown as CanvasRenderingContext2D);
  vi.spyOn(console, "error").mockImplementation((...args) => { errors.push(args); });
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    requested.push(String(input));
    const body = String(input).includes("/valuation") ? valuationReply : prices;
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("PriceChart", () => {
  it("builds the full chart with panes, indicators, the index overlay and markers without errors", async () => {
    localStorage.setItem("ml.chart.prefs", JSON.stringify({
      type: "candles", tf: "D", log: false, adjusted: true, volume: true, delivery: true, compare: true, range: "3M",
      indicators: ["sma20", "sma50", "ema20", "bb", "supertrend", "vwap", "rsi", "macd", "atr", "adx"],
    }));
    localStorage.setItem("ml.draw.INE154A01025", JSON.stringify({
      levels: [{ id: "a", price: 300, adjusted: true }],
      trends: [{ id: "b", t1: prices.t[10], p1: 280, t2: prices.t[100], p2: 310, adjusted: true }],
    }));
    mount();
    expect(await screen.findByRole("img", { name: /Daily price chart/ })).toBeInTheDocument();
    await waitFor(() => expect(document.querySelector("canvas")).not.toBeNull());
    expect(requested[0]).toContain("ind=adx%2Catr%2Cbb%2Cema20%2Cmacd%2Crsi%2Csma20%2Csma50%2Csupertrend%2Cvwap");
    expect(requested[0]).toContain("benchmark=Nifty+50");
    // The legend shows the latest bar with every active series named (identity is never colour alone).
    for (const label of ["SMA 20", "SMA 50", "EMA 20", "BB", "RSI", "MACD", "Signal", "ATR", "ADX", "Nifty 50", "Vol", "Deliv"]) {
      expect(screen.getAllByText(label).length, label).toBeGreaterThan(0);
    }
    expect(screen.getByText(/\(latest\)/)).toBeInTheDocument();
    expect(screen.getByText(/percent change from the first visible bar, on one axis/)).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Intraday" })).toBeDisabled();           // needs a licensed feed
    expect(screen.getByRole("radio", { name: /Level/ })).toBeDisabled();              // no drawing while comparing
    expect(screen.getByText(/Delivery % is published by NSE from 2020/)).toBeInTheDocument();
    expect(errors).toEqual([]);
  });

  it("rebuilds for line and area types, log scale and unadjusted prices", async () => {
    mount();
    await screen.findByRole("img", { name: /Daily price chart/ });
    fireEvent.click(screen.getByRole("radio", { name: "Line" }));
    fireEvent.click(screen.getByRole("button", { name: "Log" }));
    fireEvent.click(screen.getByRole("radio", { name: "Area" }));
    fireEvent.click(screen.getByRole("radio", { name: "All" }));
    fireEvent.click(screen.getByRole("button", { name: "Adjusted" }));
    await waitFor(() => expect(requested.some((u) => u.includes("adjusted=false"))).toBe(true));
    fireEvent.click(screen.getByRole("radio", { name: "Weekly" }));
    await waitFor(() => expect(requested.some((u) => u.includes("tf=W"))).toBe(true));
    fireEvent.click(screen.getByRole("radio", { name: /Measure/ }));
    expect(screen.getByText(/Drag across the chart/)).toBeInTheDocument();
    expect(document.querySelector("canvas")).not.toBeNull();
    expect(errors).toEqual([]);
  });

  it("renders the compact one-year chart without controls", async () => {
    mount(true);
    expect(await screen.findByRole("img", { name: /One-year price chart/ })).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: "Candles" })).toBeNull();
    expect(screen.getByText(/Adjusted close, 1 year/)).toBeInTheDocument();
    expect(requested[0]).not.toContain("ind=");
    expect(errors).toEqual([]);
  });

  it("draws the P/E and P/B bands only when switched on, and asks for the valuation history only then", async () => {
    mount();
    await screen.findByRole("img", { name: /Daily price chart/ });
    expect(valuationCalls()).toEqual([]);                                             // nothing is fetched while both are off
    expect(screen.queryByText(/P\/E band/)).toBeNull();

    const { menu, pe, pb } = await openBandMenu();
    expect(within(menu).queryByText(/arrives in Phase 2/)).toBeNull();
    expect(pe).toHaveAttribute("aria-checked", "false");
    expect(pe).not.toHaveAttribute("aria-disabled");
    expect(pe).toHaveTextContent("Price at the share's own average P/E, with 1 and 2 SD either side.");
    fireEvent.click(pe);
    await waitFor(() => expect(valuationCalls()).toEqual(["/api/company/INE154A01025/valuation"]));
    // The legend names the band with its mean and SD in multiples, and says which statements it rests on.
    expect(await screen.findByText("mean 22.4×, ±1 SD 6.9")).toBeInTheDocument();
    expect(screen.getByText("P/E band:")).toBeInTheDocument();
    expect(screen.getByText("(consolidated)")).toBeInTheDocument();
    expect(screen.getByText(
      "P/E band: the price the share would trade at if valued at its own average multiple (and 1 or 2 standard deviations either side), on the earnings reported by then.",
    )).toBeInTheDocument();
    expect(screen.getByText(/Each month uses only results that had been filed by then/)).toBeInTheDocument();
    expect(within(menu).getByRole("menuitemcheckbox", { name: /P\/E band/ })).toHaveAttribute("aria-checked", "true");
    expect(JSON.parse(localStorage.getItem("ml.chart.prefs") ?? "{}").bands).toEqual(["pe"]);

    fireEvent.click(pb);
    expect(await screen.findByText("mean 6.96×, ±1 SD 1.25")).toBeInTheDocument();     // a small multiple keeps two decimals
    expect(screen.getByText(/P\/B band: the price the share would trade at .* on the book value reported by then\./)).toBeInTheDocument();
    expect(valuationCalls()).toHaveLength(1);                                          // one request serves both bands
    expect(JSON.parse(localStorage.getItem("ml.chart.prefs") ?? "{}").bands).toEqual(["pe", "pb"]);
    // The open menu hides the toolbar from the accessibility tree (its buttons then have no accessible name), so find it by its text.
    expect(screen.getByText("Indicators (4)", { selector: "button" })).toBeInTheDocument();   // SMA 50, SMA 200 and the two bands
    expect(document.body.textContent).not.toMatch(/\b(buy|sell|target)\b/i);
    expect(document.body.textContent).not.toMatch(/NaN|Infinity/);

    // Switching one off removes its legend entry and leaves the other.
    fireEvent.click(within(menu).getByRole("menuitemcheckbox", { name: /P\/E band/ }));
    await waitFor(() => expect(screen.queryByText("mean 22.4×, ±1 SD 6.9")).toBeNull());
    expect(screen.getByText("mean 6.96×, ±1 SD 1.25")).toBeInTheDocument();
    expect(errors).toEqual([]);
  });

  it("keeps a band's toggle disabled, with the reason as its hint, when its history is too short", async () => {
    const short = "needs at least 12 observations, 5 available";
    valuationReply = {
      ...valuation,
      bands: valuation.bands.map((b) => (b.key === "pb"
        ? { ...b, points: b.points.slice(-5), count: 5, mean: null, median: null, sd: null, low2: null, low1: null, high1: null, high2: null, percentile: null, zone: null, reason: short }
        : b)),
    };
    localStorage.setItem("ml.chart.prefs", JSON.stringify({ bands: ["pe", "pb"] }));
    mount();
    await screen.findByRole("img", { name: /Daily price chart/ });
    expect(await screen.findByText("mean 22.4×, ±1 SD 6.9")).toBeInTheDocument();     // the P/E band is still drawn
    expect(screen.getByText(`P/B band: not available for this company (${short})`)).toBeInTheDocument();
    expect(screen.queryByText(/on the book value reported by then/)).toBeNull();

    const { pe, pb } = await openBandMenu();
    expect(pb).toHaveAttribute("aria-disabled", "true");
    expect(pb).toHaveTextContent(`Not available: ${short}`);
    expect(pe).not.toHaveAttribute("aria-disabled");
    // The preference can still be switched off from the legend.
    fireEvent.click(screen.getByRole("button", { name: "Turn off the P/B band", hidden: true }));
    await waitFor(() => expect(screen.queryByText(/P\/B band: not available/)).toBeNull());
    expect(JSON.parse(localStorage.getItem("ml.chart.prefs") ?? "{}").bands).toEqual(["pe"]);
    expect(errors).toEqual([]);
  });

  it("disables both band toggles with the API's reason when the company has no statements", async () => {
    const reason = "No statements are loaded for this company yet, so nothing can be valued.";
    valuationReply = { available: false, reason };
    localStorage.setItem("ml.chart.prefs", JSON.stringify({ bands: ["pe"] }));
    mount();
    await screen.findByRole("img", { name: /Daily price chart/ });
    expect(await screen.findByText(`P/E band: not available for this company (${reason.replace(/\.$/, "")})`)).toBeInTheDocument();
    const { pe, pb } = await openBandMenu();
    for (const item of [pe, pb]) {
      expect(item).toHaveAttribute("aria-disabled", "true");
      expect(item).toHaveTextContent(`Not available: ${reason}`);
    }
    expect(screen.queryByText(/reported by then/)).toBeNull();
    expect(errors).toEqual([]);
  });

  it("hides the bands while comparing with the index and never loads them for the compact chart", async () => {
    localStorage.setItem("ml.chart.prefs", JSON.stringify({ compare: true, bands: ["pe"] }));
    const full = mount();
    await screen.findByRole("img", { name: /Daily price chart/ });
    expect(await screen.findByText("P/E band: hidden while comparing with the index")).toBeInTheDocument();
    expect(screen.queryByText(/reported by then/)).toBeNull();
    full.unmount();

    requested = [];
    mount(true);
    await screen.findByRole("img", { name: /One-year price chart/ });
    expect(valuationCalls()).toEqual([]);
    expect(screen.queryByText(/P\/E band/)).toBeNull();
    expect(errors).toEqual([]);
  });
});
