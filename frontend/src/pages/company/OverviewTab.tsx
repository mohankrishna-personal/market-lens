import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { CircleMinus, CirclePlus, ExternalLink } from "lucide-react";
import { BasisBadge, Num } from "@/components/Num";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api } from "@/lib/api";
import { DASH, fmtDate, fmtPrice, isNum } from "@/lib/format";
import { useFormulas } from "@/lib/hooks";
import { native } from "@/lib/native";
import type { CompanyEvents, CompanyHeader, ProCon, ProsConsPayload } from "@/lib/types";
import { RefreshButton } from "./RefreshButton";
import { Evidence, prettyPeriod } from "./ScorecardTab";
import { BASIS_NAME } from "./shared";

const SUMMARY_LIMIT = 450;
const ACTION_NAME: Record<string, string> = {
  dividend: "Dividend", split: "Split", bonus: "Bonus", bonus_non_equity: "Bonus debt/pref.", consolidation: "Consolidation",
  rights: "Rights", buyback: "Buyback", demerger: "Demerger", other: "Other",
};

function shorten(text: string): string {
  if (text.length <= SUMMARY_LIMIT) return text;
  const cut = text.slice(0, SUMMARY_LIMIT);
  const stop = Math.max(cut.lastIndexOf(". "), cut.lastIndexOf("; "), cut.lastIndexOf(", "));
  return `${cut.slice(0, stop > 200 ? stop : SUMMARY_LIMIT).trimEnd()}…`;
}

function ActionTip({ a }: { a: CompanyEvents["actions"][number] }) {
  const derived = a.status === "estimated";
  return (
    <div className="max-w-[340px]">
      <div className="font-semibold">{derived ? "Derived, not listed by the exchange" : "Exchange text"}</div>
      <div className="num">{a.purpose_raw}</div>
      {a.adj_ex_date && isNum(a.factor) ? (
        <div className="mt-1 text-muted">Prices before {fmtDate(a.adj_ex_date)} are multiplied by {a.factor.toFixed(4)} on adjusted charts.</div>
      ) : (
        <div className="mt-1 text-muted">Shown as a marker; does not adjust prices.</div>
      )}
      {a.adj_note ? <div className="mt-1 text-muted">{a.adj_note}</div> : null}
    </div>
  );
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-line/70 py-1.5 last:border-0">
      <dt className="shrink-0 text-muted">{label}</dt>
      <dd className="min-w-0 text-right text-ink">{children}</dd>
    </div>
  );
}

function ProConList({ title, items, kind }: { title: string; items: ProCon[]; kind: "pro" | "con" }) {
  return (
    <div>
      <h4 className="text-[11px] font-semibold uppercase tracking-wide text-faint">{title} ({items.length})</h4>
      {items.length ? (
        <ul className="mt-1.5 space-y-1.5" aria-label={title}>
          {items.map((it) => (
            <li key={`${it.rule}-${it.text}`} className="flex items-start gap-1.5 text-[12.5px] leading-snug">
              {kind === "pro"
                ? <CirclePlus className="mt-[2px] size-3.5 shrink-0 text-up" aria-hidden />
                : <CircleMinus className="mt-[2px] size-3.5 shrink-0 text-down" aria-hidden />}
              <Tip side="left" content={
                <div className="space-y-1.5">
                  <div><span className="text-faint">Rule: </span><span className="font-semibold">{it.rule}</span></div>
                  {it.period ? <div><span className="text-faint">Period: </span>{prettyPeriod(it.period)}</div> : null}
                  <Evidence numbers={it.numbers} context={prettyPeriod(it.period) || undefined} className="flex-col border-t border-line pt-1.5 text-[12px]" />
                </div>
              }>
                <span tabIndex={0} className="cursor-help rounded-sm text-ink decoration-dotted underline-offset-4 hover:underline">{it.text}</span>
              </Tip>
            </li>
          ))}
        </ul>
      ) : <p className="mt-1.5 text-[12px] text-muted">No rule fired.</p>}
    </div>
  );
}

/** Pros and cons: each one comes from a fixed rule and quotes the numbers and period it used. */
function ProsCons({ isin, onOpenTab }: { isin: string; onOpenTab: (tab: string) => void }) {
  const q = useQuery({ queryKey: ["pros-cons", isin], queryFn: () => api<ProsConsPayload>(`/api/company/${isin}/pros-cons`) });
  const d = q.data;
  const empty = d ? !d.pros?.length && !d.cons?.length : false;
  return (
    <Card title="Pros and cons"
      right={d?.available && d.source ? <span className="inline-flex items-center gap-1.5"><BasisBadge basis={d.basis} /> source: {d.source}</span> : undefined}>
      {q.isLoading ? <SkeletonRows rows={4} className="p-0" /> : q.error ? <ErrorState className="py-6" error={q.error} retry={() => q.refetch()} /> : !d ? null : (
        <>
          {!d.available || empty ? (
            <p className="text-[12.5px] leading-relaxed text-muted">{d.reason ?? "No rule fired."}</p>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2">
              <ProConList title="Pros" items={d.pros ?? []} kind="pro" />
              <ProConList title="Cons" items={d.cons ?? []} kind="con" />
            </div>
          )}
          {d.note ? <p className="mt-3 border-t border-line pt-2 text-[11.5px] leading-relaxed text-faint">{d.note}</p> : null}
          <div className="mt-2">
            <Button variant="ghost" onClick={() => onOpenTab("scorecard")}>Scorecard and every red-flag check</Button>
          </div>
        </>
      )}
    </Card>
  );
}

export function OverviewTab({ head, onOpenTab }: { head: CompanyHeader; onOpenTab: (tab: string) => void }) {
  const formulas = useFormulas();
  const events = useQuery({ queryKey: ["company-events", head.isin], queryFn: () => api<CompanyEvents>(`/api/company/${head.isin}/events`) });
  const today = new Date().toISOString().slice(0, 10);
  const ratios = Object.entries(head.key_ratios ?? {});
  const upcoming = (events.data?.board_meetings ?? []).filter((m) => m.meeting_date >= today).reverse();
  const pastMeetings = (events.data?.board_meetings ?? []).filter((m) => m.meeting_date < today).slice(0, 6);

  return (
    <div className="grid gap-3 xl:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
      <div className="space-y-3">
        <Card title="About the business">
          {head.summary ? (
            <>
              <p className="text-[13px] leading-relaxed text-ink">{shorten(head.summary)}</p>
              <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11.5px] text-faint">
                <span>Source: {head.summary_source ?? "company profile"} (shortened).</span>
                {head.website ? (
                  <button type="button" className="inline-flex items-center gap-1 text-accent hover:underline" onClick={() => native.openExternal(head.website as string)}>
                    Company website <ExternalLink className="size-3" />
                  </button>
                ) : null}
              </div>
            </>
          ) : null}
          {head.business_from_filings ? (
            <div className={head.summary ? "mt-3 border-t border-line pt-3" : undefined}>
              <p className="text-[13px] leading-relaxed text-ink">{head.business_from_filings.text}</p>
              <div className="mt-1.5 text-[11.5px] text-faint">
                From the company's own results filings{head.business_from_filings.period ? `, ${head.business_from_filings.period}` : ""}.
                Source: {head.business_from_filings.source}
                {head.business_from_filings.status !== "reported" ? ` (${head.business_from_filings.status})` : ""}.
              </div>
            </div>
          ) : null}
          {!head.summary && !head.business_from_filings ? (
            <p className="text-[12.5px] text-muted">
              No business description is loaded for this company. Its segments are read from its results filings: use Refresh above to fetch them.
            </p>
          ) : null}
        </Card>

        <div className="grid gap-3 lg:grid-cols-2">
          <Card title="Corporate actions" right={<span>ex-dates, from NSE</span>} bodyClassName="p-0">
            {events.isLoading ? <SkeletonRows rows={5} /> : events.error ? <ErrorState error={events.error} retry={() => events.refetch()} /> : (
              events.data && events.data.actions.length ? (
                <ul className="max-h-[260px] divide-y divide-line/70 overflow-auto text-[12.5px]">
                  {events.data.actions.slice(0, 25).map((a) => (
                    <li key={`${a.ex_date}-${a.purpose_raw}`} className="flex items-center gap-2.5 px-3.5 py-1.5">
                      <span className="num w-[86px] shrink-0 text-muted">{fmtDate(a.ex_date)}</span>
                      <Badge tone={a.adj_ex_date ? "accent" : "neutral"}>{ACTION_NAME[a.action_type] ?? a.action_type}</Badge>
                      <Tip content={<ActionTip a={a} />}>
                        <span className="min-w-0 flex-1 cursor-help truncate text-ink">{a.purpose_raw}</span>
                      </Tip>
                      {isNum(a.dividend_amount) ? <span className="num shrink-0 text-ink">{fmtPrice(a.dividend_amount)}</span> : null}
                    </li>
                  ))}
                </ul>
              ) : <EmptyState className="py-8" title="No corporate actions on record">Actions appear here as the daily exchange files are loaded.</EmptyState>
            )}
          </Card>

          <Card title="Board meetings" right={<span>notices from NSE</span>} bodyClassName="p-0">
            {events.isLoading ? <SkeletonRows rows={5} /> : events.error ? <ErrorState error={events.error} retry={() => events.refetch()} /> : (
              upcoming.length + pastMeetings.length ? (
                <ul className="max-h-[260px] divide-y divide-line/70 overflow-auto text-[12.5px]">
                  {[...upcoming, ...pastMeetings].map((m, i) => (
                    <li key={`${m.meeting_date}-${i}`} className="flex items-start gap-2.5 px-3.5 py-1.5">
                      <span className="num w-[86px] shrink-0 text-muted">{fmtDate(m.meeting_date)}</span>
                      {m.meeting_date >= today ? <Badge tone="accent">Upcoming</Badge> : null}
                      <Tip content={m.purpose}><span className="line-clamp-2 min-w-0 flex-1 cursor-help text-ink">{m.purpose}</span></Tip>
                    </li>
                  ))}
                </ul>
              ) : <EmptyState className="py-8" title="No board meetings on record" />
            )}
            {events.data?.note ? <div className="border-t border-line px-3.5 py-1.5 text-[11px] text-faint">{events.data.note}</div> : null}
          </Card>
        </div>
      </div>

      <div className="space-y-3">
        <Card title="Key ratios" right={head.fundamentals_source ? <span className="inline-flex items-center gap-1.5"><BasisBadge basis={head.basis} /> source: {head.fundamentals_source}</span> : undefined}>
          {ratios.length ? (
            <div className="grid grid-cols-2 gap-x-6 text-[12.5px]">
              {ratios.map(([k, m]) => (
                <div key={k} className="flex items-baseline justify-between gap-3 border-b border-line/70 py-1.5">
                  <span className="text-muted">{formulas[k]?.name ?? k}</span>
                  <Num m={m} className="font-semibold" />
                </div>
              ))}
            </div>
          ) : (
            <EmptyState className="py-6" title="No financial statements loaded"
              action={
                <div className="flex flex-wrap items-center justify-center gap-2">
                  <RefreshButton head={head} variant="primary" label="Fetch statements now" />
                  <Button asChild><Link to="/data">Import a file instead</Link></Button>
                </div>
              }>
              Ratios need the company's statements. Fetch them now for this company, or import a file (for example an export from
              your own Screener.in account).
            </EmptyState>
          )}
          {ratios.length ? (
            <div className="mt-2 flex gap-2">
              <Button variant="ghost" onClick={() => onOpenTab("ratios")}>All ratios and history</Button>
              <Button variant="ghost" onClick={() => onOpenTab("financials")}>Statements</Button>
            </div>
          ) : null}
        </Card>

        <Card title="Key facts">
          <dl className="text-[12.5px]">
            <Fact label="ISIN"><span className="num">{head.isin}</span></Fact>
            <Fact label="NSE symbol / BSE code"><span className="num">{head.nse_symbol ?? DASH} / {head.bse_code ?? DASH}</span></Fact>
            <Fact label="Listed on NSE"><span title={head.listing_date ? undefined : "Listing date is not in the NSE equity list"}>{head.listing_date ? fmtDate(head.listing_date) : DASH}</span></Fact>
            <Fact label="Face value">{isNum(head.face_value) ? <span className="num">{fmtPrice(head.face_value)}</span> : <span className="dash" title="Not in the NSE equity list">{DASH}</span>}</Fact>
            <Fact label="Shares outstanding"><Num m={head.shares ? { ...head.shares, name: "Shares outstanding", meaning: "Number of equity shares in issue." } : undefined} /></Fact>
            <Fact label="Sector">{head.sector ?? DASH}</Fact>
            <Fact label="Industry (for peers)">{head.industry ?? DASH}</Fact>
            <Fact label="NSE industry">{head.nse_industry ?? DASH}</Fact>
            <Fact label="Classification source">{head.classification_source ?? DASH}</Fact>
            <Fact label="Statements">
              {head.fundamentals_source
                ? `${BASIS_NAME[head.basis ?? "C"] ?? ""} · ${head.fundamentals_status ?? ""} · ${head.fundamentals_source}`
                : <span className="dash" title="No statements are loaded for this company">{DASH}</span>}
            </Fact>
            <Fact label="Prices">{head.as_of_label ?? DASH}</Fact>
          </dl>
        </Card>

        <ProsCons isin={head.isin} onOpenTab={onOpenTab} />
      </div>
    </div>
  );
}
