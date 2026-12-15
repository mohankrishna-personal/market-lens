import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, ExternalLink, RefreshCw } from "lucide-react";
import { type ReactNode, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { BasisBadge } from "@/components/Num";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api, qs } from "@/lib/api";
import { DASH, fmtDate, fmtDateTime, fmtNumber, fmtPrice, isNum } from "@/lib/format";
import { native } from "@/lib/native";
import { useSettings } from "@/lib/settings";
import type { Announcement, CompanyHeader, FilingsPayload, NewsPayload } from "@/lib/types";
import { cn } from "@/lib/utils";
import { RefreshButton } from "./RefreshButton";
import { tdBase, thBase } from "./shared";

type Section = "announcements" | "results" | "ratings" | "events" | "news";

const SECTIONS: { value: Section; label: string; title: string }[] = [
  { value: "announcements", label: "Announcements", title: "What the company told the exchange, in the exchange's own words" },
  { value: "results", label: "Results filings", title: "Each financial-results filing, when it was filed and whether its figures are in the statements" },
  { value: "ratings", label: "Ratings", title: "Credit-rating disclosures" },
  { value: "events", label: "Board meetings and actions", title: "Board meetings, dividends, bonuses and splits" },
  { value: "news", label: "News", title: "Headlines from a news search feed. Opening this section fetches the feed." },
];

const isWebLink = (url: string | null | undefined): url is string => typeof url === "string" && /^https?:\/\//i.test(url);

/** Exchange times arrive as IST with +05:30. Shown as that clock time; the section says "IST" once. */
function istStamp(iso: string | null | undefined): string {
  return iso ? fmtDateTime(iso).replace(/\s*IST$/, "") : DASH;
}

/** A link to the original document. It opens outside the app (the Mac shell hands it to the default browser). */
function ExtLink({ href, children, label, className }: { href: string; children: ReactNode; label?: string; className?: string }) {
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" aria-label={label} title={href}
      className={cn("inline-flex items-center gap-1 text-accent hover:underline", className)}
      onClick={(e) => {
        e.preventDefault();
        void native.openExternal(href);
      }}>
      {children}
      <ExternalLink className="size-3 shrink-0" aria-hidden />
    </a>
  );
}

function Missing({ why }: { why: string }) {
  return <span className="num dash" title={why}>{DASH}</span>;
}

/** The exchange's text, untouched. Long text is cut off after three lines with a control to read all of it. */
function ClampedText({ text }: { text: string }) {
  const id = useId();
  const ref = useRef<HTMLParagraphElement>(null);
  const [open, setOpen] = useState(false);
  const [overflows, setOverflows] = useState(false);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || open) return;
    const measure = () => setOverflows(el.scrollHeight > el.clientHeight + 1);
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [text, open]);
  return (
    <div className="mt-1">
      <p ref={ref} id={id} className={cn("whitespace-pre-line text-[12.5px] leading-relaxed text-muted", !open && "line-clamp-3")}>{text}</p>
      {overflows || open ? (
        <button type="button" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)} className="mt-0.5 rounded-sm text-[11.5px] font-medium text-accent hover:underline">
          {open ? "Show less" : "Show the full text"}
        </button>
      ) : null}
    </div>
  );
}

function Chip({ on, onClick, children }: { on: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <Button variant={on ? "soft" : "outline"} aria-pressed={on} onClick={onClick} className="h-6 px-2 text-[11.5px]">
      {children}
    </Button>
  );
}

function AnnouncementItem({ a }: { a: Announcement }) {
  const when = istStamp(a.at);
  return (
    <li className="grid gap-x-3 gap-y-1 border-b border-line/70 px-3.5 py-2.5 last:border-0 sm:grid-cols-[132px_minmax(0,1fr)]">
      <time dateTime={a.at} className="num pt-0.5 text-[11.5px] text-muted">{when}</time>
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <Badge>{a.category_label}</Badge>
          <span className="text-[13px] font-semibold text-ink">{a.subject}</span>
        </div>
        {a.text ? <ClampedText text={a.text} /> : null}
        <div className="mt-1 flex flex-wrap items-center gap-x-2 text-[11.5px]">
          {isWebLink(a.link) ? (
            <ExtLink href={a.link} label={`Open original: ${a.subject}, ${when}`}>Open original</ExtLink>
          ) : (
            <span className="text-faint">The exchange gave no document link for this announcement.</span>
          )}
          {a.source ? <span className="text-faint">· {a.source}</span> : null}
        </div>
      </div>
    </li>
  );
}

function Announcements({ head, data, category, onCategory, stale }: {
  head: CompanyHeader; data: FilingsPayload; category: string | undefined; onCategory: (c: string | undefined) => void; stale: boolean;
}) {
  const { coverage, categories, announcements } = data;
  const picked = categories.find((c) => c.key === category);
  const expected = picked ? picked.count : coverage.total;

  if (coverage.total === 0 && announcements.length === 0) {
    return (
      <div className="rounded-xl border border-line bg-surface">
        <EmptyState title="No announcements loaded" action={<RefreshButton head={head} variant="primary" label="Refresh this company" />}>
          {data.note ?? "No announcements are loaded for this company."}
        </EmptyState>
      </div>
    );
  }
  return (
    <Card title="Exchange announcements" right={<span>{data.times}</span>} bodyClassName="p-0">
      <div className="space-y-2 border-b border-line px-3.5 py-2.5">
        <div role="group" aria-label="Show one kind of announcement" className="flex flex-wrap gap-1.5">
          <Chip on={!category} onClick={() => onCategory(undefined)}>All <span className="num">{fmtNumber(coverage.total, 0)}</span></Chip>
          {categories.map((c) => (
            <Chip key={c.key} on={category === c.key} onClick={() => onCategory(c.key)}>{c.label} <span className="num">{fmtNumber(c.count, 0)}</span></Chip>
          ))}
        </div>
        <div className="text-[11.5px] text-faint">
          {announcements.length < expected
            ? `Showing the latest ${fmtNumber(announcements.length, 0)} of ${fmtNumber(expected, 0)}`
            : `Showing ${fmtNumber(announcements.length, 0)}`}
          {picked ? ` · ${picked.label}` : ""}, newest first. The wording is the exchange's own; nothing is summarised or reworded.
        </div>
      </div>
      {announcements.length ? (
        <ol aria-label="Announcements, newest first" className={cn("m-0 list-none p-0", stale && "opacity-60")}>
          {announcements.map((a) => <AnnouncementItem key={a.id} a={a} />)}
        </ol>
      ) : (
        <div className="px-3.5 py-6 text-center text-[12.5px] text-muted">No announcements of this kind are loaded.</div>
      )}
      <div className="border-t border-line px-3.5 py-2 text-[11.5px] text-faint">
        Coverage: announcements from {coverage.first ? fmtDate(coverage.first) : <Missing why="No announcement is loaded" />} to{" "}
        {coverage.last ? fmtDate(coverage.last) : <Missing why="No announcement is loaded" />} · {fmtNumber(coverage.total, 0)} loaded · last fetched{" "}
        {coverage.retrieved_at ? fmtDateTime(coverage.retrieved_at) : <Missing why="The fetch time was not recorded" />}.
        {data.note ? ` ${data.note}` : ""}
      </div>
    </Card>
  );
}

function ResultsFilings({ head, rows }: { head: CompanyHeader; rows: FilingsPayload["results"] }) {
  if (!rows.length) {
    return (
      <div className="rounded-xl border border-line bg-surface">
        <EmptyState title="No results filings loaded" action={<RefreshButton head={head} variant="primary" label="Refresh this company" />}>
          No financial-results filing with a filing time is loaded for this company yet.
        </EmptyState>
      </div>
    );
  }
  const sources = [...new Set(rows.map((r) => r.source))];
  return (
    <Card title="Financial-results filings" right={<span>{rows.length} filings, newest first · times in IST</span>} bodyClassName="p-0">
      <div className="max-h-[72vh] overflow-auto">
        <table className="w-full border-separate border-spacing-0">
          <caption className="sr-only">Financial-results filings with the time each was filed and whether its figures are loaded into the statements</caption>
          <thead className="sticky top-0 z-10">
            <tr>
              <th scope="col" className={cn(thBase, "text-left")}>Period end</th>
              <th scope="col" className={cn(thBase, "text-left")}>Period</th>
              <th scope="col" className={cn(thBase, "text-left")}>Basis</th>
              <th scope="col" className={cn(thBase, "text-left")}>Audited</th>
              <th scope="col" className={cn(thBase, "text-right")}>Filed (IST)</th>
              <th scope="col" className={cn(thBase, "text-left")}>In the statements</th>
              <th scope="col" className={cn(thBase, "text-left")}>Original</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={`${r.period_end}|${r.period_type}|${r.basis}|${r.at ?? i}`} className="hover:bg-surface-2">
                <th scope="row" className={cn(tdBase, "num text-left font-normal text-ink")}>{fmtDate(r.period_end)}</th>
                <td className={cn(tdBase, "text-left text-muted")}>{r.period_type === "Q" ? "Quarter" : "Year"}</td>
                <td className={cn(tdBase, "text-left")}>
                  <span className="inline-flex items-center gap-1.5 text-muted"><BasisBadge basis={r.basis} />{r.basis === "C" ? "Consolidated" : "Standalone"}</span>
                </td>
                <td className={cn(tdBase, "text-left text-muted")}>{r.audited ?? <Missing why="The filing list does not say whether these results were audited" />}</td>
                <td className={cn(tdBase, "num text-right")}>
                  {r.at ? <time dateTime={r.at}>{istStamp(r.at)}</time> : <Missing why="The filing time is not loaded" />}
                </td>
                <td className={cn(tdBase, "text-left")}>
                  {r.loaded ? (
                    <Badge tone="up" title="The figures in this filing are in the Financials tab">✓ Loaded</Badge>
                  ) : (
                    <Badge tone="outline" title="The exchange lists this filing, but its figures have not been loaded into the statements">Not loaded</Badge>
                  )}
                </td>
                <td className={cn(tdBase, "text-left")}>
                  {isWebLink(r.link)
                    ? <ExtLink href={r.link} label={`XBRL file: ${r.basis === "C" ? "consolidated" : "standalone"} results for the period ending ${fmtDate(r.period_end)}`}>XBRL file</ExtLink>
                    : <Missing why="The exchange lists no XBRL file for this filing" />}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="border-t border-line px-3.5 py-2 text-[11.5px] text-faint">
        Source: {sources.join(", ")}. “Filed” is the time the exchange recorded the filing.
      </div>
    </Card>
  );
}

function Ratings({ data, onShowAnnouncements }: { data: FilingsPayload; onShowAnnouncements: (category: string) => void }) {
  const rows = data.ratings;
  const related = data.categories.find((c) => c.key === "rating");
  if (!rows.length) {
    return (
      <div className="rounded-xl border border-line bg-surface">
        <EmptyState title="No credit-rating records loaded"
          action={related ? <Button onClick={() => onShowAnnouncements("rating")}>Show the {related.count} credit-rating announcement{related.count === 1 ? "" : "s"}</Button> : undefined}>
          No structured credit-rating disclosure (agency, rating, outlook) is loaded for this company. That does not mean the company is unrated.
          {related ? " Its rating-related announcements to the exchange are listed under Announcements." : ""}
        </EmptyState>
      </div>
    );
  }
  const sources = [...new Set(rows.map((r) => r.source))];
  const text = (v: string | null, why: string) => v ?? <Missing why={why} />;
  return (
    <Card title="Credit ratings" right={<span>{rows.length} disclosures, newest first</span>} bodyClassName="p-0">
      <div className="max-h-[72vh] overflow-auto">
        <table className="w-full border-separate border-spacing-0">
          <caption className="sr-only">Credit-rating disclosures</caption>
          <thead className="sticky top-0 z-10">
            <tr>
              <th scope="col" className={cn(thBase, "text-left")}>Rated on</th>
              <th scope="col" className={cn(thBase, "text-left")}>Agency</th>
              <th scope="col" className={cn(thBase, "text-left")}>Rating</th>
              <th scope="col" className={cn(thBase, "text-left")}>Action</th>
              <th scope="col" className={cn(thBase, "text-left")}>Outlook</th>
              <th scope="col" className={cn(thBase, "text-right")}>Disclosed (IST)</th>
              <th scope="col" className={cn(thBase, "text-left")}>Source</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={`${r.agency}|${r.rated_on}|${r.at}|${i}`} className="hover:bg-surface-2">
                <th scope="row" className={cn(tdBase, "num text-left font-normal text-ink")}>{r.rated_on ? fmtDate(r.rated_on) : <Missing why="The rating date is not given" />}</th>
                <td className={cn(tdBase, "text-left")}>{text(r.agency, "The agency is not given")}</td>
                <td className={cn(tdBase, "max-w-[280px] whitespace-normal text-left font-semibold text-ink")}>{text(r.rating, "The rating is not given")}</td>
                <td className={cn(tdBase, "max-w-[240px] whitespace-normal text-left text-muted")}>{text(r.action, "The rating action is not given")}</td>
                <td className={cn(tdBase, "text-left text-muted")}>{text(r.outlook, "The outlook is not given")}</td>
                <td className={cn(tdBase, "num text-right")}>{r.at ? <time dateTime={r.at}>{istStamp(r.at)}</time> : <Missing why="The disclosure time is not loaded" />}</td>
                <td className={cn(tdBase, "text-left text-muted")}>{r.source}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="border-t border-line px-3.5 py-2 text-[11.5px] text-faint">Source: {sources.join(", ")}. Shown as disclosed; nothing is interpreted.</div>
    </Card>
  );
}

function Events({ data }: { data: FilingsPayload }) {
  const meetings = data.board_meetings;
  const actions = data.actions;
  // Name the source once under the table; give it a column only when rows come from different sources.
  const meetingSources = [...new Set(meetings.map((m) => m.source))];
  const actionSources = [...new Set(actions.map((a) => a.source))];
  const sourceLine = (sources: string[]) => (
    <div className="border-t border-line px-3.5 py-2 text-[11.5px] text-faint">Source: {sources.join(", ")}. Wording as notified to the exchange.</div>
  );
  return (
    <div className="grid gap-3 xl:grid-cols-2">
      <Card title="Board meetings" right={<span>{meetings.length ? `${meetings.length}, newest first` : ""}</span>} bodyClassName="p-0">
        {meetings.length ? (
          <div className="max-h-[70vh] overflow-auto">
            <table className="w-full border-separate border-spacing-0">
              <caption className="sr-only">Board meetings with their stated purpose</caption>
              <thead className="sticky top-0 z-10">
                <tr>
                  <th scope="col" className={cn(thBase, "text-left")}>Meeting date</th>
                  <th scope="col" className={cn(thBase, "text-left")}>Purpose, as notified</th>
                  {meetingSources.length > 1 ? <th scope="col" className={cn(thBase, "text-left")}>Source</th> : null}
                </tr>
              </thead>
              <tbody>
                {meetings.map((m, i) => (
                  <tr key={`${m.date}|${i}`} className="hover:bg-surface-2">
                    <th scope="row" className={cn(tdBase, "num text-left align-top font-normal text-ink")}>{fmtDate(m.date)}</th>
                    <td className={cn(tdBase, "whitespace-normal text-left leading-relaxed text-muted")}>{m.purpose}</td>
                    {meetingSources.length > 1 ? <td className={cn(tdBase, "text-left align-top text-faint")}>{m.source}</td> : null}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="px-3.5 py-4 text-[12.5px] text-muted">No board meetings are loaded for this company.</p>
        )}
        {meetings.length ? sourceLine(meetingSources) : null}
      </Card>
      <Card title="Corporate actions" right={<span>{actions.length ? `${actions.length}, newest first` : ""}</span>} bodyClassName="p-0">
        {actions.length ? (
          <div className="max-h-[70vh] overflow-auto">
            <table className="w-full border-separate border-spacing-0">
              <caption className="sr-only">Dividends, bonuses, splits and other corporate actions</caption>
              <thead className="sticky top-0 z-10">
                <tr>
                  <th scope="col" className={cn(thBase, "text-left")}>Ex-date</th>
                  <th scope="col" className={cn(thBase, "text-left")}>Record date</th>
                  <th scope="col" className={cn(thBase, "text-left")}>Type</th>
                  <th scope="col" className={cn(thBase, "text-left")}>As announced</th>
                  <th scope="col" className={cn(thBase, "text-right")} title="Dividend per share, in rupees">Dividend / share</th>
                  {actionSources.length > 1 ? <th scope="col" className={cn(thBase, "text-left")}>Source</th> : null}
                </tr>
              </thead>
              <tbody>
                {actions.map((a, i) => (
                  <tr key={`${a.ex_date}|${a.type}|${i}`} className="hover:bg-surface-2">
                    <th scope="row" className={cn(tdBase, "num text-left font-normal text-ink")}>{fmtDate(a.ex_date)}</th>
                    <td className={cn(tdBase, "num text-left text-muted")}>{a.record_date ? fmtDate(a.record_date) : <Missing why="No record date is given" />}</td>
                    <td className={cn(tdBase, "text-left")}><Badge>{a.type.replace(/_/g, " ")}</Badge></td>
                    <td className={cn(tdBase, "min-w-[150px] whitespace-normal text-left text-muted")}>{a.purpose}</td>
                    <td className={cn(tdBase, "num text-right")}>
                      {isNum(a.dividend) ? fmtPrice(a.dividend) : <Missing why={a.type === "dividend" ? "The dividend amount is not given" : "Not a cash dividend"} />}
                    </td>
                    {actionSources.length > 1 ? <td className={cn(tdBase, "text-left text-faint")}>{a.source}</td> : null}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="px-3.5 py-4 text-[12.5px] text-muted">No corporate actions are loaded for this company.</p>
        )}
        {actions.length ? sourceLine(actionSources) : null}
      </Card>
    </div>
  );
}

/** Mounted only while the News section is open, so the outbound feed request is never made before the user asks for it. */
function NewsSection({ head }: { head: CompanyHeader }) {
  const q = useQuery({
    queryKey: ["company-news", head.isin],
    queryFn: () => api<NewsPayload>(`/api/company/${head.isin}/news`),
    staleTime: 10 * 60_000,
    refetchOnWindowFocus: false,
  });
  const news = q.data;
  if (q.isLoading) return <div className="rounded-xl border border-line bg-surface"><SkeletonRows rows={10} /></div>;
  if (q.error) return <div className="rounded-xl border border-line bg-surface"><ErrorState error={q.error} retry={() => q.refetch()} /></div>;
  if (!news) return null;
  if (news.available === false) {
    return (
      <div className="rounded-xl border border-line bg-surface">
        <EmptyState title="News is not available for this company">{news.reason ?? news.note ?? "The news feed gave nothing for this company."}</EmptyState>
      </div>
    );
  }
  const items = news.items ?? [];
  const problems = [news.error, ...(news.errors ?? [])].filter((e): e is string => Boolean(e));
  return (
    <Card title="News headlines"
      right={
        <>
          <span>times in IST</span>
          <Button variant="ghost" disabled={q.isFetching} onClick={() => q.refetch()} title="Ask the feed again"><RefreshCw className={q.isFetching ? "animate-spin" : ""} />{q.isFetching ? "Checking…" : "Check again"}</Button>
        </>
      }
      bodyClassName="p-0">
      {problems.map((p) => (
        <div key={p} role="status" className="flex items-start gap-1.5 border-b border-line bg-warn-soft px-3.5 py-2 text-[12px] text-warn">
          <AlertTriangle className="mt-px size-3.5 shrink-0" aria-hidden /> {p}
        </div>
      ))}
      {items.length ? (
        <ol aria-label="News headlines, newest first" className="m-0 list-none p-0">
          {items.map((n, i) => (
            <li key={`${n.link}|${i}`} className="grid gap-x-3 gap-y-0.5 border-b border-line/70 px-3.5 py-2 last:border-0 sm:grid-cols-[132px_minmax(0,1fr)]">
              <span className="num pt-0.5 text-[11.5px] text-muted">
                {n.at ? <time dateTime={n.at}>{istStamp(n.at)}</time> : <Missing why="The feed gave no publication time for this headline" />}
              </span>
              <div className="min-w-0">
                {isWebLink(n.link)
                  ? <ExtLink href={n.link} className="items-baseline text-[13px] font-semibold">{n.title}</ExtLink>
                  : <span className="text-[13px] font-semibold text-ink">{n.title}</span>}
                <div className="text-[11.5px] text-faint">{n.publisher || "Publisher not given"}{n.feed ? ` · via ${n.feed}` : ""}</div>
              </div>
            </li>
          ))}
        </ol>
      ) : (
        <EmptyState title="No headlines to show">{news.note ?? "The feed returned no headlines for this company."}</EmptyState>
      )}
      <div className="space-y-0.5 border-t border-line px-3.5 py-2 text-[11.5px] leading-relaxed text-faint">
        <div>Source: {news.source ?? "not recorded"}{news.query ? ` · searched for “${news.query}”` : ""}.</div>
        {items.length && news.note ? <div>{news.note}</div> : null}
        <div>Each headline opens the link the feed gives for it, outside the app. No article text is copied or summarised here.</div>
      </div>
    </Card>
  );
}

export function FilingsTab({ head }: { head: CompanyHeader }) {
  useSettings();
  const [section, setSection] = useState<Section>("announcements");
  const [category, setCategory] = useState<string | undefined>(undefined);
  useEffect(() => {
    setSection("announcements");
    setCategory(undefined);
  }, [head.isin]);
  const q = useQuery({
    queryKey: ["filings", head.isin, category ?? "all"],
    queryFn: () => api<FilingsPayload>(`/api/company/${head.isin}/filings${qs({ category })}`),
    // Keep the list on screen while another category loads, but never show another company's filings.
    placeholderData: (prev, prevQuery) => (prevQuery?.queryKey[1] === head.isin ? prev : undefined),
  });
  const data = q.data;

  const body = () => {
    if (section === "news") return <NewsSection head={head} />;
    if (q.isLoading) return <div className="rounded-xl border border-line bg-surface"><SkeletonRows rows={14} /></div>;
    if (q.error) return <div className="rounded-xl border border-line bg-surface"><ErrorState error={q.error} retry={() => q.refetch()} /></div>;
    if (!data) return null;
    if (section === "announcements") return <Announcements head={head} data={data} category={category} onCategory={setCategory} stale={q.isPlaceholderData} />;
    if (section === "results") return <ResultsFilings head={head} rows={data.results} />;
    if (section === "ratings") {
      return <Ratings data={data} onShowAnnouncements={(c) => { setCategory(c); setSection("announcements"); }} />;
    }
    return <Events data={data} />;
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Segmented label="Filings and news section" value={section} onChange={setSection} size="md" options={SECTIONS} />
        <span className="ml-auto text-[11.5px] text-muted">
          {section === "news" ? "Headlines and links only" : "The exchange's wording, timestamps and links"}
          {section !== "news" && q.isFetching ? " · updating…" : ""}
        </span>
      </div>
      {body()}
    </div>
  );
}
