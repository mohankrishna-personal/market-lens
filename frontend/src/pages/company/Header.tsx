import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { Bell, Briefcase, Check, CircleCheck, Download, GitCompareArrows, NotebookPen, Share2, TriangleAlert } from "lucide-react";
import { type RefObject, useState } from "react";
import { BasisBadge, Change, Num } from "@/components/Num";
import { FreshnessChip } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Tip } from "@/components/ui/tooltip";
import { WatchlistButton } from "@/components/WatchlistButton";
import { download } from "@/lib/api";
import { arrow, DASH, fmtCrore, fmtDate, fmtNumber, fmtPrice, fmtUnit, isNum } from "@/lib/format";
import { useFormulas } from "@/lib/hooks";
import { isNative, native } from "@/lib/native";
import type { CompanyHeader, HeaderFlag, Metric } from "@/lib/types";
import { cn } from "@/lib/utils";
import { AlertDialog } from "@/pages/alerts/AlertDialog";
import { RefreshButton } from "./RefreshButton";
import { LightDot, lightWord, prettyPeriod } from "./ScorecardTab";
import { explain, LaterButton } from "./shared";

const SEVERITY: Record<HeaderFlag["severity"], { word: string; pill: string }> = {
  high: { word: "High severity", pill: "border-down/40 bg-down-soft text-down" },
  medium: { word: "Medium severity", pill: "border-warn/40 bg-warn-soft text-warn" },
  low: { word: "Low severity", pill: "border-line-strong bg-surface-3 text-muted" },
};

/** Composite score, the six pillars and any red flags that fired. Every chip opens the Scorecard tab. */
function ScoreStrip({ head, open }: { head: CompanyHeader; open: () => void }) {
  const sc = head.scorecard;
  if (!sc) return null;
  const flags = head.red_flags;
  const chip = "inline-flex items-center gap-1.5 rounded-md border border-line bg-surface-2 px-2 py-1 text-[12px] hover:border-line-strong hover:bg-surface-3";
  return (
    <div className="mt-2 flex flex-wrap items-center gap-1.5" role="group" aria-label="Scorecard and red flags">
      <Tip content={
        <div className="space-y-1">
          <div className="font-semibold">Composite score: {isNum(sc.composite) ? `${fmtUnit(sc.composite, "score")} of 100` : "not available"}</div>
          <div className="text-muted">One 0-100 number combining durability, valuation and momentum; 100 is best. Market Lens's own transparent model.</div>
          {isNum(sc.composite) ? null : <div className="text-warn">Too few parts of the scorecard could be scored. The Scorecard tab says which.</div>}
          <div className="text-faint">Click to open the scorecard.</div>
        </div>
      }>
        <button type="button" onClick={open} className={cn(chip, "border-line-strong")}>
          <span className="text-muted">Composite score</span>
          <span className={cn("num font-semibold", isNum(sc.composite) ? "text-ink" : "dash")}>{isNum(sc.composite) ? fmtUnit(sc.composite, "score") : DASH}</span>
          <span className="text-faint">/ 100</span>
        </button>
      </Tip>
      {sc.pillars.map((p) => (
        <Tip key={p.key} content={
          <div className="space-y-1">
            <div className="font-semibold">{p.title}: {isNum(p.score) ? `${fmtUnit(p.score, "score")} of 10 · ${lightWord(p.light)}` : "not scored"}</div>
            <div className="text-muted">Ranked against peers on this theme, from 0 (worst) to 10 (best). Green from 7, amber from 4, red below.</div>
            {isNum(p.score) ? null : <div className="text-warn">Too few of its inputs are available. The Scorecard tab says which.</div>}
            <div className="text-faint">Click to see the inputs.</div>
          </div>
        }>
          <button type="button" onClick={open} className={chip}>
            <LightDot light={p.light} />
            <span className="text-muted">{p.title}</span>
            <span className={cn("num font-semibold", isNum(p.score) ? "text-ink" : "dash")}>{isNum(p.score) ? fmtUnit(p.score, "score") : DASH}</span>
            <span className="sr-only">of 10, {lightWord(p.light)}</span>
          </button>
        </Tip>
      ))}
      {(flags ?? []).map((f) => (
        <Tip key={f.id} content={
          <div className="space-y-1">
            <div className="font-semibold">Red flag: {f.title}</div>
            <div>{SEVERITY[f.severity].word}</div>
            <div className="text-muted">{f.why}</div>
            {f.period ? <div className="text-faint">{prettyPeriod(f.period)}</div> : null}
            <div className="text-faint">Click for the evidence and every other check.</div>
          </div>
        }>
          <button type="button" onClick={open} aria-label={`Red flag: ${f.title}. ${SEVERITY[f.severity].word}.`}
            className={cn("inline-flex items-center gap-1 rounded-full border px-2 py-1 text-[11.5px] font-medium", SEVERITY[f.severity].pill)}>
            <TriangleAlert className="size-3" aria-hidden />
            {f.title}
          </button>
        </Tip>
      ))}
      {flags && flags.length === 0 ? (
        <Tip content="None of the red-flag checks that could be run has fired. Some checks may not have been run: the Scorecard tab lists them.">
          <button type="button" onClick={open} className="inline-flex items-center gap-1 rounded-full border border-line px-2 py-1 text-[11.5px] text-muted hover:bg-surface-2">
            <CircleCheck className="size-3" aria-hidden />
            No red flag fired
          </button>
        </Tip>
      ) : null}
    </div>
  );
}

function shareText(h: CompanyHeader, names: Record<string, string>): string {
  const symbol = h.nse_symbol ?? h.bse_code ?? h.isin;
  const lines = [`${h.name} (${symbol})`];
  if (isNum(h.price.v)) {
    const chg = h.change_pct?.v;
    lines.push(`Price: ${fmtPrice(h.price.v)}${isNum(chg) ? ` (${arrow(chg)} ${chg > 0 ? "+" : ""}${fmtNumber(chg, 2)}%)` : ""} · ${h.as_of_label ?? ""}`);
  }
  if (isNum(h.market_cap?.v)) lines.push(`Market cap: ${fmtCrore(h.market_cap?.v)}`);
  const ratios = Object.entries(h.key_ratios ?? {}).filter(([, m]) => isNum(m.v)).slice(0, 6)
    .map(([k, m]) => `${names[k] ?? k} ${fmtUnit(m.v, m.unit)}`);
  if (ratios.length) lines.push(ratios.join(" · "));
  if (h.fundamentals_source) lines.push(`Fundamentals: ${h.basis === "S" ? "standalone" : "consolidated"}, source ${h.fundamentals_source}`);
  lines.push("From Market Lens (NSE/BSE end-of-day data). For education and research only. Not investment advice.");
  return lines.join("\n");
}

function RangeBar({ h }: { h: CompanyHeader }) {
  const low = h.low_52w;
  const high = h.high_52w;
  const price = h.price.v;
  if (!isNum(low?.v) || !isNum(high?.v) || !isNum(price)) {
    return (
      <div className="min-w-[220px]">
        <div className="text-[10.5px] font-medium uppercase tracking-wide text-faint">52-week range</div>
        <div className="mt-1 text-[12px] text-muted" title={high?.reason ?? undefined}>
          Not available: {high?.reason ?? low?.reason ?? "a full year of prices is not loaded"}.
        </div>
      </div>
    );
  }
  const span = high.v - low.v;
  const pos = span > 0 ? Math.min(1, Math.max(0, (price - low.v) / span)) : 0.5;
  const belowHigh = high.v > 0 ? (price / high.v - 1) * 100 : null;
  const lowM = explain(low, { name: "52-week low", meaning: "Lowest traded price of the last 365 days, adjusted for splits and bonuses.", source: h.price.source });
  const highM = explain(high, { name: "52-week high", meaning: "Highest traded price of the last 365 days, adjusted for splits and bonuses.", source: h.price.source });
  return (
    <div className="min-w-[240px] max-w-[320px] flex-1">
      <div className="flex items-baseline justify-between text-[10.5px] font-medium uppercase tracking-wide text-faint">
        <span>52-week range</span>
        {isNum(belowHigh) ? <span className="normal-case tracking-normal text-muted">{belowHigh >= -0.05 ? "at the high" : `${fmtNumber(Math.abs(belowHigh), 1)}% below high`}</span> : null}
      </div>
      <div className="relative mt-2 h-1.5 rounded-full bg-surface-3" role="img"
        aria-label={`Price is ${Math.round(pos * 100)}% of the way from the 52-week low to the 52-week high`}>
        <div className="absolute inset-y-0 left-0 rounded-full bg-accent/35" style={{ width: `${pos * 100}%` }} />
        <div className="absolute top-1/2 size-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-surface bg-accent" style={{ left: `${pos * 100}%` }} />
      </div>
      <div className="mt-1 flex justify-between text-[11.5px]">
        <Num m={lowM} />
        <Num m={highM} />
      </div>
    </div>
  );
}

function Stat({ label, m }: { label: string; m: Metric | undefined }) {
  return (
    <div className="min-w-[92px]">
      <div className="text-[10.5px] font-medium uppercase tracking-wide text-faint">{label}</div>
      <div className="mt-0.5 text-[13.5px] font-semibold"><Num m={m} title={label} /></div>
    </div>
  );
}

export function Header({ head, watchRef }: { head: CompanyHeader; watchRef: RefObject<HTMLDivElement | null> }) {
  const formulas = useFormulas();
  const navigate = useNavigate();
  const params = useParams({ strict: false }) as { id?: string };
  const openScorecard = () => navigate({ to: "/company/$id", params: { id: params.id ?? head.isin }, search: { tab: "scorecard" }, replace: true });
  const [shared, setShared] = useState<"idle" | "done" | "failed">("idle");
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const [alertOpen, setAlertOpen] = useState(false);
  const symbol = head.nse_symbol ?? head.bse_symbol ?? head.bse_code ?? head.isin;
  const names = Object.fromEntries(Object.values(formulas).map((f) => [f.id, f.name]));

  const onShare = async () => {
    const text = shareText(head, names);
    try {
      if (isNative()) await native.shareBlob(new Blob([text], { type: "text/plain" }), `${symbol}_summary.txt`);
      else await navigator.clipboard.writeText(text);
      setShared("done");
    } catch {
      setShared("failed");
    }
    setTimeout(() => setShared("idle"), 2500);
  };
  const onExport = async () => {
    setExporting(true);
    setExportError(null);
    try {
      await download(`/api/company/${head.isin}/export.xlsx`, `${symbol}_financials.xlsx`);
    } catch (e) {
      setExportError(e instanceof Error ? e.message : "Export failed.");
    } finally {
      setExporting(false);
    }
  };

  const price = explain(head.price, { name: "Last close", meaning: "Closing price of the latest session loaded from the exchange's end-of-day file." });
  const change = explain(head.change, {
    name: "Change", meaning: "Change from the previous session's close.", formula: "Close − previous close",
    inputs: { close: head.price.v, previous_close: head.prev_close?.v ?? null }, source: head.price.source,
  });
  const volume = explain(head.volume, { name: "Volume", meaning: "Shares traded in the latest session." });
  const delivery = explain(head.delivery_pct, { name: "Delivery %" });
  const mcap = explain(head.market_cap, { name: "Market cap" });
  const ev = explain(head.enterprise_value, { name: "Enterprise value" });

  return (
    <div className="rounded-xl border border-line bg-surface p-3.5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="truncate text-[19px] font-semibold tracking-tight text-ink">{head.name}</h1>
            <BasisBadge basis={head.basis} />
            {head.status !== "active" ? <Badge tone="warn">Not trading recently</Badge> : null}
            {head.instrument !== "equity" ? <Badge tone="outline">{head.instrument.toUpperCase()}</Badge> : null}
            {head.is_financial ? (
              <Tip content="Banks, NBFCs and insurers use their own statements and metrics. Free-cash-flow measures are not applied to them.">
                <span><Badge tone="info">{head.financial_kind === "bank" ? "Bank" : head.financial_kind === "nbfc" ? "NBFC" : "Insurer"}</Badge></span>
              </Tip>
            ) : null}
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[12px] text-muted">
            {head.nse_symbol ? <span>NSE <span className="num font-semibold text-ink">{head.nse_symbol}</span></span> : null}
            {head.bse_code ? <span>BSE <span className="num font-semibold text-ink">{head.bse_code}</span></span> : null}
            {head.series ? <span>Series {head.series}</span> : null}
            <span className="num text-faint">{head.isin}</span>
            {head.sector || head.industry ? (
              <Tip content={head.classification_source ? `Classification source: ${head.classification_source}` : "No classification source recorded."}>
                <span className="cursor-help">{[head.sector, head.industry].filter(Boolean).join(" › ")}</span>
              </Tip>
            ) : (
              <span className="dash" title="No industry classification is loaded for this company yet">Sector —</span>
            )}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <div ref={watchRef}><WatchlistButton isin={head.isin} /></div>
          <RefreshButton head={head} layout="toast" />
          <Button onClick={onExport} disabled={exporting} title="Download annual, quarterly and ratio history as an Excel workbook">
            <Download />{exporting ? "Exporting…" : "Export"}
          </Button>
          <Button onClick={onShare} title={isNative() ? "Share a short text summary" : "Copy a short text summary to the clipboard"}>
            {shared === "done" ? <Check /> : <Share2 />}
            {shared === "done" ? (isNative() ? "Shared" : "Copied") : shared === "failed" ? "Could not share" : "Share"}
          </Button>
          <Button asChild title="Compare this company with up to three others, side by side">
            <Link to="/compare" search={{ ids: head.isin }}><GitCompareArrows />Compare</Link>
          </Button>
          <Button onClick={() => setAlertOpen(true)} title="Create a price, technical, results, ownership or deal alert for this company"><Bell />Alert</Button>
          <AlertDialog open={alertOpen} onOpenChange={setAlertOpen} stock={{ isin: head.isin, symbol: head.nse_symbol ?? null }} />
          <LaterButton icon={<Briefcase />} label="Portfolio" phase={5} what="Add this holding to a portfolio." />
          <LaterButton icon={<NotebookPen />} label="Notes" phase={5} what="Investment thesis notes with review reminders." />
        </div>
      </div>
      {exportError ? <div className="mt-1.5 text-[12px] text-down">Export failed: {exportError}</div> : null}

      <div className="mt-3 flex flex-wrap items-end gap-x-7 gap-y-3">
        <div>
          <div className="flex items-baseline gap-2.5">
            <Num m={price} format={(v) => fmtPrice(v)} className="text-[26px] font-semibold leading-none text-ink" />
            <span className="text-[13.5px] font-semibold">
              <Num m={change} signed colored format={(v) => `${v < 0 ? "−" : ""}${fmtNumber(Math.abs(v), 2)}`} />
            </span>
            <span className="text-[13.5px] font-semibold"><Change v={head.change_pct?.v} /></span>
          </div>
          <div className="mt-1.5 flex items-center gap-1.5 text-[11.5px] text-muted">
            <FreshnessChip label={head.freshness} />
            <span>{head.as_of_label ?? "No prices loaded"}</span>
          </div>
        </div>
        <Stat label="Market cap" m={mcap} />
        <Stat label="Enterprise value" m={ev} />
        <Stat label="Volume" m={volume} />
        <Stat label="Delivery %" m={delivery} />
        <RangeBar h={head} />
      </div>

      {Object.keys(head.key_ratios ?? {}).length ? (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {Object.entries(head.key_ratios ?? {}).map(([k, m]) => (
            <div key={k} className={cn("flex items-baseline gap-1.5 rounded-md border border-line bg-surface-2 px-2 py-1 text-[12px]")}>
              <span className="text-muted">{formulas[k]?.name ?? k}</span>
              <Num m={m} className="font-semibold" />
            </div>
          ))}
        </div>
      ) : (
        <div className="mt-3 text-[12px] text-muted">
          Ratios appear once financial statements are loaded for this company (import a file or run the fundamentals job in Data Management).
        </div>
      )}
      <ScoreStrip head={head} open={openScorecard} />
      {head.red_flags_note || head.listing_date ? (
        <div className="mt-2 text-[11.5px] text-muted">
          {[head.red_flags_note, head.listing_date ? `Listed ${fmtDate(head.listing_date)}` : null].filter(Boolean).join(" · ")}
        </div>
      ) : null}
    </div>
  );
}
