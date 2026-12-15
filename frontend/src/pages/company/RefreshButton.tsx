import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, RefreshCw } from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Tip } from "@/components/ui/tooltip";
import { post } from "@/lib/api";
import { fmtDate, fmtDateTime, isNum } from "@/lib/format";
import type { CompanyHeader, RefreshResult } from "@/lib/types";
import { cn } from "@/lib/utils";

const DEFAULT_SOURCE = "NSE filings (XBRL); Yahoo Finance as the fallback";
/** Lists rebuilt in the background after a refresh (the screener snapshot and everything scored from it). */
const REBUILT_LATER = ["peers", "watchlist-table", "movers", "meta", "company", "scorecard", "valuation", "pros-cons"];

function summary(r: RefreshResult): string {
  if (r.status !== "ok") return r.message ?? "Nothing was loaded.";
  const parts: string[] = [];
  const added = r.new ?? 0;
  const revised = r.changed ?? 0;
  if (added || revised) {
    parts.push([added ? `${added.toLocaleString("en-IN")} new figure${added === 1 ? "" : "s"}` : "", revised ? `${revised.toLocaleString("en-IN")} revised` : ""].filter(Boolean).join(", "));
  } else {
    parts.push("Already up to date");
  }
  if (r.latest_quarter && r.latest_quarter !== r.previous_latest_quarter) parts.push(`new quarter: ${fmtDate(r.latest_quarter)}`);
  else if (r.latest_quarter) parts.push(`latest quarter ${fmtDate(r.latest_quarter)}`);
  else if (r.latest_annual) parts.push(`latest year ${fmtDate(r.latest_annual)}`);
  if (r.prices_updating) parts.push("the latest end-of-day prices are being fetched too");
  // The exchange's own message is shown word for word on its own line below.
  if (!r.fetched && r.message && r.message !== r.exchange?.message) parts.push(r.message.replace(/\.$/, "").toLowerCase());
  if (r.yahoo_error) parts.push("the Yahoo Finance fallback did not answer (not needed: exchange filings are loaded)");
  return `${parts.join(" · ")}.`;
}

/** What the exchange refresh did, in plain words, using only the counts that were sent. */
function exchangeSummary(x: NonNullable<RefreshResult["exchange"]>): string | null {
  const n = (v: number, one: string) => `${v.toLocaleString("en-IN")} ${one}${v === 1 ? "" : "s"}`;
  const filings: string[] = [];
  if (isNum(x.files_loaded) && x.files_loaded > 0) filings.push(`${n(x.files_loaded, "filing")} parsed`);
  else if (x.files_loaded === 0) filings.push(isNum(x.files) && x.files > 0 ? `no new results filings among the ${x.files.toLocaleString("en-IN")} listed` : "no new results filings");
  if (isNum(x.files_rejected) && x.files_rejected > 0) filings.push(`${n(x.files_rejected, "filing")} could not be read`);
  if (isNum(x.earlier_years) && x.earlier_years > 0) filings.push(`${n(x.earlier_years, "earlier year")} added`);
  if (isNum(x.quarantined) && x.quarantined > 0) filings.push(`${n(x.quarantined, "figure")} held back for review`);
  const other: string[] = [];
  if (isNum(x.shareholding_quarters) && x.shareholding_quarters > 0) other.push(`shareholding for ${n(x.shareholding_quarters, "quarter")}`);
  if (isNum(x.announcements_new)) other.push(x.announcements_new > 0 ? n(x.announcements_new, "new announcement") : "no new announcements");
  if (isNum(x.pledge_rows) && x.pledge_rows > 0) other.push(n(x.pledge_rows, "pledge record"));
  if (x.status !== "ok") {
    const text = [x.message ?? null, other.length ? `Also from NSE: ${other.join(", ")}.` : null].filter(Boolean).join(" ");
    return text || null;
  }
  const parts = [...filings, ...other];
  return parts.length ? `NSE: ${parts.join(", ")}.` : null;
}

/** Fetch this one company's latest filings now and recalculate everything shown for it. */
export function RefreshButton({ head, variant = "outline", label = "Refresh", showStatus = true, layout = "inline", className }: {
  head: CompanyHeader; variant?: "outline" | "primary" | "ghost"; label?: string; showStatus?: boolean;
  layout?: "inline" | "toast"; className?: string;
}) {
  const qc = useQueryClient();
  const [result, setResult] = useState<RefreshResult | null>(null);
  const refresh = useMutation({
    mutationFn: () => post<RefreshResult>(`/api/company/${head.isin}/refresh`),
    onSuccess: (r) => {
      setResult(r);
      // Everything computed for this company is stale now: header, statements, ratios, scores, valuation.
      qc.invalidateQueries({ predicate: (q) => q.queryKey[0] === "company" || q.queryKey.includes(head.isin) });
      // The screener snapshot and the scores are rebuilt in the background; refresh what reads them shortly after.
      setTimeout(() => qc.invalidateQueries({ predicate: (q) => REBUILT_LATER.includes(String(q.queryKey[0])) }), 9000);
    },
    onError: () => setResult(null),
  });
  useEffect(() => {
    setResult(null);
    refresh.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [head.isin]);
  useEffect(() => {
    if (!result) return;
    const t = setTimeout(() => setResult(null), 30000);
    return () => clearTimeout(t);
  }, [result]);

  const source = head.refresh_source ?? DEFAULT_SOURCE;
  const disabled = head.refreshable === false || refresh.isPending;
  const ok = result?.status === "ok";
  const exchange = result?.exchange ? exchangeSummary(result.exchange) : null;
  const toast = layout === "toast";
  // The floating status opens towards whichever side has room, so it is never cut off by the edge of the page.
  const wrap = useRef<HTMLSpanElement>(null);
  const [openRight, setOpenRight] = useState(false);
  const showing = refresh.isPending || refresh.isError || result !== null;
  useLayoutEffect(() => {
    if (!toast || !showing || !wrap.current) return;
    setOpenRight(wrap.current.getBoundingClientRect().left + 460 <= document.documentElement.clientWidth);
  }, [toast, showing]);
  const statusBox = toast
    ? cn("absolute top-full z-40 mt-1.5 w-max max-w-[440px] rounded-lg border border-line-strong bg-surface px-2.5 py-1.5 shadow-pop", openRight ? "left-0" : "right-0")
    : "";
  return (
    <span ref={wrap} className={cn("inline-flex flex-wrap items-center gap-2", toast && "relative", className)}>
      <Tip
        content={
          <div className="space-y-1">
            <div className="font-semibold">Fetch the latest data for this company</div>
            <div className="text-muted">
              Reads its results, shareholding, pledge disclosures and announcements now and recalculates everything on this page.
              Works for any listed company, including ones that have no statements loaded yet.
            </div>
            <div className="text-faint">
              Source: {source}. The exchange's own filings come first; the fallback is used only where the exchange has none, and is
              labelled. Figures you imported yourself keep priority. Prices are end-of-day; if the latest session is not loaded yet it
              is fetched as well.
            </div>
            <div className="text-faint">A full refresh can take one to two minutes for a company with years of filings.</div>
            {head.fundamentals_retrieved_at ? <div className="text-faint">Statements last checked {fmtDateTime(head.fundamentals_retrieved_at)}.</div> : null}
            {head.refreshable === false ? <div className="text-warn">Not available for this kind of security.</div> : null}
          </div>
        }
      >
        <Button variant={variant} disabled={disabled} aria-busy={refresh.isPending} onClick={() => refresh.mutate()}>
          <RefreshCw className={refresh.isPending ? "animate-spin" : ""} />
          {refresh.isPending ? "Fetching…" : label}
        </Button>
      </Tip>
      {showStatus && refresh.isPending ? (
        <span className={cn("text-[11.5px] leading-snug text-muted", statusBox)} role="status">
          Reading this company's filings. A full refresh can take one to two minutes for a company with years of filings.
        </span>
      ) : null}
      {showStatus && refresh.isError ? (
        <span className={cn("inline-flex items-center gap-1 text-[11.5px] text-down", statusBox)} role="status">
          <AlertTriangle className="size-3.5" /> {(refresh.error as Error).message}
        </span>
      ) : null}
      {showStatus && result ? (
        <span className={cn("text-[11.5px] leading-snug", ok ? "text-muted" : "text-warn", statusBox)} role="status">
          {ok ? <CheckCircle2 className="mr-1 inline size-3.5 align-[-3px] text-up" /> : <AlertTriangle className="mr-1 inline size-3.5 align-[-3px]" />}
          {ok ? `Updated from ${result.source}: ` : ""}{summary(result)}
          {exchange && exchange !== summary(result) ? (
            <span className={cn(toast ? "mt-0.5 block" : "ml-1", result.exchange?.status === "ok" ? "text-muted" : "text-warn")}>{exchange}</span>
          ) : null}
        </span>
      ) : null}
    </span>
  );
}
