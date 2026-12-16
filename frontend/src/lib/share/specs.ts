/**
 * What each share card shows. Every builder is a pure function from an API payload to a ShareSpec: no number
 * is worked out here beyond formatting (lib/format.ts), and anything missing is passed on as null so the card
 * draws "—".
 */
import { arrow, DASH, fmtCount, fmtCrore, fmtDate, fmtMoney, fmtNumber, fmtPct, fmtPrice, fmtQty, fmtRate, fmtUnit, isNum, statementUnit } from "@/lib/format";
import type {
  CompanyHeader, DcfResult, Metric, PeadScanner, PeadScannerRow, PortfolioSummary, PriceSeries, ScreenResult, ScreenerField, ValuationSummary,
} from "@/lib/types";
import type { Block, CardBadge, Cell, CardTone, Chip, ShareSpec, StatItem, TableColumn } from "./card";

const BASIS_BADGE: Record<string, CardBadge> = {
  C: { text: "C · Consolidated", tone: "neutral" },
  S: { text: "S · Standalone", tone: "warn" },
};

const metric = (m: Metric | null | undefined): string | null => (m && isNum(m.v) ? fmtUnit(m.v, m.unit) : null);

/** "+1.2%" / "−0.4%" with its tone; null when missing. */
function signedPct(v: number | null | undefined, decimals = 1): Cell {
  if (!isNum(v)) return null;
  return { text: `${v > 0 ? "+" : v < 0 ? "−" : ""}${fmtNumber(Math.abs(v), decimals, "international")}%`, tone: v > 0 ? "up" : v < 0 ? "down" : undefined };
}
const toneOf = (v: number | null | undefined): CardTone | undefined => (isNum(v) && v > 0 ? "up" : isNum(v) && v < 0 ? "down" : undefined);

/** Bars from the last twelve months of a daily series (dates are ISO, so text comparison is enough). */
export function lastYear(prices: PriceSeries | null | undefined): { t: string; v: number | null }[] {
  if (!prices || prices.t.length === 0) return [];
  const last = prices.t[prices.t.length - 1];
  const d = new Date(`${last}T00:00:00Z`);
  d.setUTCFullYear(d.getUTCFullYear() - 1);
  const from = d.toISOString().slice(0, 10);
  const out: { t: string; v: number | null }[] = [];
  prices.t.forEach((t, i) => {
    if (t >= from) out.push({ t, v: isNum(prices.c[i]) ? (prices.c[i] as number) : null });
  });
  return out;
}

// ----------------------------------------------------------------------------- company snapshot

export function companySnapshotSpec(h: CompanyHeader, names: Record<string, string>, prices?: PriceSeries | null, pricesError?: string | null): ShareSpec {
  const codes = [h.nse_symbol ? `NSE ${h.nse_symbol}` : null, h.bse_code ? `BSE ${h.bse_code}` : null, h.isin].filter(Boolean).join("  ·  ");
  const sector = [h.sector, h.industry].filter(Boolean).join(" › ") || `Sector ${DASH}`;
  const badges: CardBadge[] = [];
  if (h.basis && BASIS_BADGE[h.basis]) badges.push(BASIS_BADGE[h.basis]);
  if (h.is_financial) badges.push({ text: h.financial_kind === "bank" ? "Bank" : h.financial_kind === "nbfc" ? "NBFC" : "Insurer", tone: "accent" });
  if (h.status !== "active") badges.push({ text: "Not trading recently", tone: "warn" });

  const chg = h.change?.v;
  const pct = h.change_pct?.v;
  const change = isNum(pct)
    ? { text: `${arrow(pct)} ${isNum(chg) ? `${chg < 0 ? "−" : chg > 0 ? "+" : ""}${fmtNumber(Math.abs(chg), 2)}  ` : ""}(${fmtPct(pct, 2, true)})`.trim(), tone: toneOf(pct) }
    : null;

  const low = h.low_52w?.v;
  const high = h.high_52w?.v;
  const price = h.price.v;
  const belowHigh = isNum(high) && isNum(price) && high > 0 ? (price / high - 1) * 100 : null;
  const year = lastYear(prices);
  const ratios: StatItem[] = Object.entries(h.key_ratios ?? {}).map(([k, m]) => ({ label: names[k] ?? k, value: metric(m) }));

  const blocks: Block[] = [
    {
      type: "row", weights: [1, 1.5],
      blocks: [
        { type: "hero", label: "Last close", value: isNum(price) ? fmtPrice(price) : null, change, note: h.as_of_label ?? "No prices loaded" },
        {
          type: "stats", columns: 4,
          items: [
            { label: "Market cap", value: metric(h.market_cap) },
            { label: "Enterprise value", value: metric(h.enterprise_value) },
            { label: "Volume", value: metric(h.volume) },
            { label: "Delivery %", value: metric(h.delivery_pct) },
          ],
        },
      ],
    },
    {
      type: "range", title: "52-week range", low, high, value: price,
      lowText: `Low ${isNum(low) ? fmtPrice(low) : DASH}`, highText: `High ${isNum(high) ? fmtPrice(high) : DASH}`,
      note: isNum(belowHigh) ? (belowHigh >= -0.05 ? "at the high" : `${fmtNumber(Math.abs(belowHigh), 1)}% below the high`) : null,
      reason: h.high_52w?.reason ?? h.low_52w?.reason ?? null,
    },
    {
      type: "line", title: "Price, last 12 months", points: year, height: 220, format: (v) => fmtNumber(v, v >= 1000 ? 0 : 2),
      empty: pricesError ? `The price history could not be loaded for this picture: ${pricesError}` : undefined,
      caption: year.length ? `Daily close, adjusted for splits and bonuses (price return; dividends are not added back). ${prices?.meta.source ?? ""}`.trim() : undefined,
    },
  ];
  if (ratios.length) blocks.push({ type: "stats", title: "Key ratios", items: ratios });
  else blocks.push({ type: "text", title: "Key ratios", text: "No financial statements are loaded for this company, so no ratios are shown." });

  if (h.scorecard) {
    const sc = h.scorecard;
    const chips: Chip[] = [
      { label: "Composite", value: isNum(sc.composite) ? `${fmtUnit(sc.composite, "score")} / 100` : null, tone: "accent" },
      ...sc.pillars.map((p) => ({ label: p.title, value: isNum(p.score) ? fmtUnit(p.score, "score") : null, light: p.light })),
    ];
    blocks.push({ type: "chips", title: "Scorecard · Market Lens's own model · pillars 0 to 10, composite 0 to 100", chips });
  }
  if (h.red_flags) {
    const flags = h.red_flags;
    blocks.push({
      type: "chips",
      title: flags.length === 0 ? "Red flags" : `Red flags · ${flags.length} fired`,
      chips: flags.length === 0
        ? [{ label: "No red flag fired among the checks that could be run" }]
        : flags.map((f) => ({ label: f.title, tone: f.severity === "high" ? "down" : f.severity === "medium" ? "warn" : "neutral" })),
    });
  } else if (h.red_flags_note) blocks.push({ type: "text", title: "Red flags", text: h.red_flags_note });

  const source = [
    h.price.source ? `prices ${h.price.source}` : null,
    h.fundamentals_source ? `fundamentals ${h.fundamentals_source}${h.fundamentals_status && h.fundamentals_status !== "reported" ? ` (${h.fundamentals_status})` : ""}` : null,
  ].filter(Boolean).join("; ");
  return {
    title: h.name, subtitle: `${codes}  ·  ${sector}`, badges, blocks,
    footer: { source: source || "not recorded", asOf: h.as_of ? fmtDate(h.as_of) : null, basis: h.fundamentals_source ? h.basis ?? null : null },
  };
}

// ----------------------------------------------------------------------------- screener results

export interface ScreenerShare {
  title: string;
  query: string;
  result: ScreenResult;
  fields: Record<string, ScreenerField>;
  /** Columns whose sign is coloured in the table on screen. */
  isSigned?: (f: ScreenerField) => boolean;
  sortName?: string;
}

export function screenerSpec({ title, query, result, fields, isSigned, sortName }: ScreenerShare): ShareSpec {
  const shownFields = result.columns.map((k) => fields[k]).filter((f): f is ScreenerField => Boolean(f));
  const columns: TableColumn[] = [
    { header: "Symbol", minWidth: 96 },
    { header: "Name", maxWidth: 250, minWidth: 130 },
    ...shownFields.map((f) => ({ header: f.name, align: f.kind === "text" ? ("left" as const) : ("right" as const), maxWidth: f.kind === "text" ? 220 : undefined })),
    ...result.custom_columns.map((name) => ({ header: name, align: "right" as const })),
  ];
  let standalone = 0;
  const rows: Cell[][] = result.rows.map((r) => {
    const isS = r.basis === "S";
    if (isS) standalone++;
    return [
      { text: `${r.symbol}${isS ? " (S)" : ""}`, bold: true },
      r.name,
      ...shownFields.map((f): Cell => {
        const raw = r[f.key];
        if (f.kind === "text") return raw === null || raw === undefined || raw === "" ? null : String(raw);
        if (!isNum(raw)) return null;
        const signed = isSigned?.(f) ?? false;
        return { text: `${signed && raw > 0 ? "+" : ""}${fmtUnit(raw, f.unit)}`, tone: signed ? toneOf(raw) : undefined };
      }),
      ...result.custom_columns.map((name): Cell => {
        const raw = r[`custom:${name}`];
        return isNum(raw) ? fmtUnit(raw, "x") : null;
      }),
    ];
  });
  return {
    title,
    subtitle: query,
    badges: [{ text: `${fmtNumber(result.total, 0)} ${result.total === 1 ? "match" : "matches"}`, tone: "accent" }],
    blocks: [
      {
        type: "stats", columns: 3,
        items: [
          { label: "Matches", value: fmtNumber(result.total, 0) },
          { label: "Securities searched", value: fmtNumber(result.universe, 0) },
          { label: "Sorted by", value: `${sortName ?? fields[result.sort]?.name ?? result.sort} ${result.descending ? "↓" : "↑"}` },
        ],
      },
      {
        type: "table", columns, rows, total: result.total, unit: result.total === 1 ? "match" : "matches",
        note: [
          "Amounts are in " + statementUnit() + " unless the column says otherwise",
          standalone ? "(S) marks standalone figures; the others are consolidated" : null,
          "“—” means the figure is not available for that company",
        ].filter(Boolean).join(". "),
      },
    ],
    footer: { source: "Market Lens screener on NSE and BSE end-of-day prices and company filings", asOf: result.as_of ? fmtDate(result.as_of) : null },
  };
}

// ----------------------------------------------------------------------------- PEAD scanner

const STAGE_WORDS: Record<string, string> = { base: "Base", day0: "Day-0 trigger", drift: "Active drift", extended: "Extended" };

export function peadScannerSpec(data: PeadScanner, opts: { screen: string; sessions: number; watchlist?: string | null; rows?: PeadScannerRow[] }): ShareSpec {
  const screen = data.screens[opts.screen];
  const rows = opts.rows ?? data.rows;
  const ar = (v: number | null | undefined): Cell => (isNum(v) ? signedPct(v * 100, 2) : null);
  // Most important first: when the card is too narrow for every column, the ones on the right are left out (and counted).
  const columns: TableColumn[] = [
    { header: "Company", minWidth: 110 }, { header: "Quarter" }, { header: "Day 0" }, { header: "Stage" }, { header: "Score", align: "right" },
    { header: "SUE", align: "right" }, { header: "Gap", align: "right" }, { header: "Vol ×", align: "right" }, { header: "AR Day 0", align: "right" },
    { header: "CAR so far", align: "right" }, { header: "Sales YoY", align: "right" }, { header: "PAT YoY", align: "right" },
    { header: "Margin Δ", align: "right" }, { header: "M-cap", align: "right" },
  ];
  const table: Cell[][] = rows.map((r) => [
    { text: `${r.symbol ?? r.isin}${r.basis === "S" ? " (S)" : ""}`, bold: true },
    r.fiscal_label,
    r.day0 ? fmtDate(r.day0) : null,
    STAGE_WORDS[r.stage] ?? r.stage,
    isNum(r.pead_score) ? { text: fmtNumber(r.pead_score, 0), bold: true } : null,
    isNum(r.sue) ? { text: `${r.sue > 0 ? "+" : r.sue < 0 ? "−" : ""}${fmtNumber(Math.abs(r.sue), 2, "international")}`, tone: toneOf(r.sue) } : null,
    r.gap_meaningful === false ? null : signedPct(r.gap_pct),
    isNum(r.vol_ratio) ? `${fmtNumber(r.vol_ratio, 1)}×` : null,
    ar(r.ar0),
    ar(r.car_so_far),
    signedPct(r.rev_yoy),
    signedPct(r.pat_yoy),
    isNum(r.margin_yoy_bps) ? { text: `${r.margin_yoy_bps > 0 ? "+" : r.margin_yoy_bps < 0 ? "−" : ""}${fmtNumber(Math.abs(r.margin_yoy_bps), 0, "international")} bps`, tone: toneOf(r.margin_yoy_bps) } : null,
    isNum(r.mcap_cr) ? fmtCrore(r.mcap_cr) : null,
  ]);
  return {
    title: `PEAD scanner: ${screen?.name ?? "Latest results"}`,
    subtitle: [screen?.rule, `Results of the last ${opts.sessions} sessions`, opts.watchlist ? `Watchlist: ${opts.watchlist}` : "All loaded companies"].filter(Boolean).join("  ·  "),
    badges: [{ text: `${fmtNumber(rows.length, 0)} ${rows.length === 1 ? "company" : "companies"}`, tone: "accent" }],
    blocks: [
      {
        type: "table", columns, rows: table, unit: "companies",
        note: "SUE compares this quarter's EPS with the same quarter last year, against its own history. AR and CAR are returns above the Nifty 500. "
          + "Surprise against analyst estimates is not shown: no licensed estimates provider is configured. (S) marks standalone figures",
      },
      { type: "text", text: "PEAD Score is Market Lens's own transparent model (0 to 100). A past drift after results does not promise a future one." },
    ],
    footer: { source: "NSE results filings and end-of-day prices, as loaded in Market Lens", asOf: data.as_of ? fmtDate(data.as_of) : null },
  };
}

// ----------------------------------------------------------------------------- valuation (DCF)

const fracPct = (v: number | null | undefined, decimals = 1, signed = false): string | null => {
  if (!isNum(v)) return null;
  const p = v * 100;
  return `${p < 0 ? "−" : signed && p > 0 ? "+" : ""}${fmtNumber(Math.abs(p), decimals, "international")}%`;
};
const rupees = (v: number | null | undefined): string | null => (isNum(v) ? `${v < 0 ? "−" : ""}₹${fmtNumber(Math.abs(v), 2)}` : null);

export const NOT_A_TARGET = "An estimate under these assumptions, not a target price.";

export function dcfSpec(summary: ValuationSummary, r: DcfResult): ShareSpec {
  const firm = r.method === "fcff";
  const rateName = firm ? "WACC (discount rate)" : "Cost of equity (discount rate)";
  const i = r.inputs;
  const mos = r.margin_of_safety;
  let from = 1;
  const stages: Chip[] = i.stages.map(([years, growth]) => {
    const to = from + years - 1;
    const chip = { label: years === 1 ? `Year ${from}` : `Years ${from} to ${to}`, value: `${fracPct(growth, 1, true) ?? DASH} a year` };
    from = to + 1;
    return chip;
  });
  const assumptions: StatItem[] = [
    { label: "Starting sales", value: fmtCrore(i.base_revenue) },
    { label: "EBITDA margin", value: fracPct(i.ebitda_margin) },
    { label: "Tax rate", value: fracPct(i.tax_rate) },
    { label: "Depreciation, % of sales", value: fracPct(i.depreciation_pct) },
    { label: "Capital expenditure, % of sales", value: fracPct(i.capex_pct) },
    { label: "Working capital, % of extra sales", value: fracPct(i.wc_pct) },
    { label: rateName, value: fracPct(i.discount_rate) },
    { label: "Terminal growth", value: fracPct(i.terminal_growth) },
    ...(firm
      ? [{ label: "Net debt", value: fmtCrore(i.net_debt) }, { label: "Minority interest", value: fmtCrore(i.minority_interest) }]
      : [{ label: "Interest a year", value: fmtCrore(i.interest) }, { label: "Reinvestment funded by debt", value: fracPct(i.debt_funding) }]),
    { label: "Shares outstanding", value: fmtCount(i.shares) },
    { label: "Value from the terminal value", value: fracPct(r.terminal_share, 0) },
  ];
  const s = r.sensitivity;
  const midRow = Math.floor(s.discount_rates.length / 2);
  const midCol = Math.floor(s.terminal_growths.length / 2);
  const price = r.price;
  const sensRows: Cell[][] = s.discount_rates.map((rate, a) => [
    { text: fracPct(rate), bold: a === midRow },
    ...s.terminal_growths.map((_, b): Cell => {
      const v = s.values[a]?.[b];
      if (!isNum(v)) return null;
      const above = isNum(price) && v >= price;
      return { text: `${above ? "▲ " : ""}${rupees(v)}`, fill: above ? "up" : undefined, outline: a === midRow && b === midCol, bold: a === midRow && b === midCol };
    }),
  ]);
  const scen = r.scenarios;
  const blocks: Block[] = [
    {
      type: "stats", columns: 3,
      items: [
        { label: "Estimated value per share", value: rupees(r.value_per_share), note: "from the assumptions below" },
        { label: "Price, last close", value: rupees(price), note: r.data_as_of ? fmtDate(r.data_as_of) : null },
        {
          label: "Margin of safety",
          value: isNum(mos) ? `${arrow(mos)} ${mos > 0 ? "+" : mos < 0 ? "−" : ""}${fmtNumber(Math.abs(mos), Math.abs(mos) >= 100 ? 0 : 1, "international")}%` : null,
          tone: toneOf(mos),
          note: isNum(mos) ? (mos > 0 ? "today's price is below this estimate" : mos < 0 ? "today's price is above this estimate" : "today's price equals this estimate")
            : r.value_per_share > 0 ? "needs the latest price" : "not measured when the estimate is zero or negative",
        },
      ],
    },
    { type: "text", boxed: true, text: `${NOT_A_TARGET} Change any assumption and the value changes with it; the table below shows by how much. ${r.disclaimer ?? ""}`.trim(), maxLines: 4 },
  ];
  if (r.warning) blocks.push({ type: "text", boxed: true, tone: "warn", text: r.warning, maxLines: 3 });
  blocks.push({ type: "chips", title: "Sales growth, in stages", chips: stages });
  blocks.push({ type: "stats", title: "Assumptions", items: assumptions, columns: 4 });
  blocks.push({
    type: "table", title: "Sensitivity: estimated value per share",
    columns: [
      { header: `${firm ? "WACC" : "Cost of equity"} ↓  /  Terminal growth →`, minWidth: 230 },
      ...s.terminal_growths.map((g) => ({ header: fracPct(g) ?? DASH, align: "right" as const })),
    ],
    rows: sensRows,
    note: `The outlined cell uses the assumptions above${isNum(price) ? `; ▲ and shading mark estimates at or above the last close of ${rupees(price)}` : ""}. `
      + "“—” means the combination has no value (the discount rate is not above the terminal growth)",
  });
  blocks.push({
    type: "chips", title: "Bear, base and bull · growth, margin and discount rate shifted together",
    chips: [
      { label: "Bear case", value: rupees(scen.bear?.value_per_share) },
      { label: "Base case", value: rupees(scen.base?.value_per_share), tone: "accent" },
      { label: "Bull case", value: rupees(scen.bull?.value_per_share) },
    ],
  });
  return {
    title: `${summary.name}: ${firm ? "DCF, free cash flow to the firm" : "DCF, free cash flow to equity"}`,
    subtitle: `${summary.symbol}  ·  ${r.rows.length}-year forecast  ·  ${NOT_A_TARGET}`,
    badges: [BASIS_BADGE[r.basis] ?? BASIS_BADGE.C, { text: "Estimate, not a target", tone: "warn" }],
    blocks,
    footer: {
      source: `statements ${r.source ?? summary.source ?? "not recorded"}; price from exchange end-of-day data; assumptions entered in the Valuation Lab`,
      asOf: r.data_as_of ? fmtDate(r.data_as_of) : null, basis: r.basis,
    },
  };
}

// ----------------------------------------------------------------------------- portfolio holdings (personal data)

export function portfolioSpec(s: PortfolioSummary): ShareSpec {
  const t = s.totals;
  const money = (v: number | null | undefined, signed = false) => (isNum(v) ? fmtMoney(v, { signed }) : null);
  const rate = (v: number | null | undefined) => (isNum(v) ? fmtRate(v, 1) : null);
  const holdings = [...s.holdings].sort((a, b) => (b.value ?? -Infinity) - (a.value ?? -Infinity));
  return {
    title: s.portfolio.name,
    subtitle: `Holdings  ·  ${holdings.length} ${holdings.length === 1 ? "security" : "securities"}${t.since ? `  ·  since ${fmtDate(t.since)}` : ""}`,
    badges: [{ text: "Personal data", tone: "warn" }],
    blocks: [
      {
        type: "stats", columns: 4,
        items: [
          { label: "Value", value: money(t.value), note: t.value_incomplete ? "some holdings have no price yet" : null },
          { label: "Invested", value: money(t.invested), note: isNum(t.value_cost_unknown) ? "excludes holdings whose cost is not recorded" : null },
          { label: "Unrealised", value: money(t.unrealised, true), tone: toneOf(t.unrealised), note: isNum(t.unrealised_pct) ? fmtPct(t.unrealised_pct, 2, true) : null },
          { label: "Day", value: money(t.day_change, true), tone: toneOf(t.day_change), note: isNum(t.day_change_pct) ? fmtPct(t.day_change_pct, 2, true) : null },
          { label: "Realised", value: money(t.realised, true), tone: toneOf(t.realised) },
          { label: "Dividends", value: money(t.dividends) },
          { label: "XIRR", value: rate(t.xirr), tone: toneOf(t.xirr), note: t.xirr_note },
          { label: `Same money in ${s.benchmark.name}`, value: money(s.benchmark.value), note: isNum(s.benchmark.xirr) ? `XIRR ${fmtRate(s.benchmark.xirr, 1)}` : s.benchmark.reason ?? null },
        ],
      },
      {
        type: "table", title: "Holdings", unit: "holdings",
        columns: [
          { header: "Holding", maxWidth: 260, minWidth: 120 }, { header: "Qty", align: "right" }, { header: "Avg cost", align: "right" }, { header: "Price", align: "right" },
          { header: "Value", align: "right" }, { header: "Weight", align: "right" }, { header: "Unrealised", align: "right" }, { header: "Unrl. %", align: "right" },
          { header: "XIRR", align: "right" },
        ],
        rows: holdings.map((h): Cell[] => [
          { text: h.isin.startsWith("INF") && h.symbol === h.name ? h.name : h.symbol, bold: true },
          fmtQty(h.qty),
          isNum(h.avg_cost) ? fmtMoney(h.avg_cost, { paise: true }) : null,
          isNum(h.price) ? fmtMoney(h.price, { paise: true }) : null,
          money(h.value),
          isNum(h.weight) ? fmtPct(h.weight, 1) : null,
          isNum(h.unrealised) ? { text: fmtMoney(h.unrealised, { signed: true }), tone: toneOf(h.unrealised) } : null,
          signedPct(h.unrealised_pct),
          isNum(h.xirr) ? { text: fmtRate(h.xirr, 1), tone: toneOf(h.xirr) } : null,
        ]),
        note: "“—” means the figure is missing (for example a purchase price that was never recorded), not zero",
      },
    ],
    footer: { source: [s.sources.prices, "trades as entered or imported by you"].filter(Boolean).join(" "), asOf: s.as_of ? fmtDate(s.as_of) : null },
  };
}

// ----------------------------------------------------------------------------- charts

export interface ChartShare {
  title: string;
  subtitle?: string;
  badges?: CardBadge[];
  source: string;
  asOf?: string | null;
  basis?: "C" | "S" | null;
  caption?: string;
  legend?: { label: string; color: string; dashed?: boolean }[];
  note?: string;
}

/** A card around a chart that is already drawn (a canvas from the price chart, or a Recharts chart as an image). */
export function chartSpec(picture: { source: CanvasImageSource | null; width: number; height: number }, info: ChartShare): ShareSpec {
  const blocks: Block[] = [{ type: "image", source: picture.source, width: picture.width, height: picture.height, legend: info.legend, caption: info.caption }];
  if (info.note) blocks.push({ type: "text", text: info.note });
  return { title: info.title, subtitle: info.subtitle, badges: info.badges, blocks, footer: { source: info.source, asOf: info.asOf ?? null, basis: info.basis ?? null } };
}
