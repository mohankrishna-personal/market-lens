import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { FileText, Loader2 } from "lucide-react";
import { useMemo, useState } from "react";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { Select } from "@/components/ui/select";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api, qs } from "@/lib/api";
import { DASH, fmtDate, fmtDateTime } from "@/lib/format";
import { useLocalState, useWatchlists } from "@/lib/hooks";
import type { Announcement, TimelinePayload } from "@/lib/types";
import { cn } from "@/lib/utils";
import { clock, OutsideLink, weekday } from "./shared";

const PERIODS = [{ value: "7", label: "7 days" }, { value: "30", label: "30 days" }, { value: "90", label: "90 days" }];
const LONG_TEXT = 180;

function groupByDay(items: Announcement[]): { day: string; items: Announcement[] }[] {
  const days = new Map<string, Announcement[]>();
  for (const it of items) {
    const day = /^\d{4}-\d{2}-\d{2}/.exec(it.at ?? "")?.[0] ?? "";
    const list = days.get(day) ?? [];
    list.push(it);
    days.set(day, list);
  }
  return [...days.entries()].sort((a, b) => (a[0] < b[0] ? 1 : a[0] > b[0] ? -1 : 0)).map(([day, list]) => ({ day, items: list }));
}

function Item({ a }: { a: Announcement }) {
  const [open, setOpen] = useState(false);
  const time = clock(a.at);
  const text = a.text?.trim() ?? "";
  const body = text && text !== a.subject.trim() ? text : "";
  const long = body.length > LONG_TEXT;
  const who = (
    <>
      <span className="font-semibold text-ink">{a.symbol ?? a.company ?? "Unnamed company"}</span>
      {a.symbol && a.company ? <span className="ml-1.5 text-muted">{a.company}</span> : null}
    </>
  );
  return (
    <li className="grid grid-cols-[52px_minmax(0,1fr)] gap-x-3 px-3.5 py-2.5">
      <div className="num pt-px text-[12px] text-muted">
        {time ? <time dateTime={a.at}>{time}</time> : <span className="dash" title="The exchange gave no time for this announcement">{DASH}</span>}
      </div>
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[12.5px]">
          {a.isin ? (
            <Link to="/company/$id" params={{ id: a.isin }} search={{ tab: "filings" }} className="hover:underline" title="Open this company's filings">{who}</Link>
          ) : <span title="This announcement is not matched to a company in Market Lens">{who}</span>}
          <Badge tone={a.category === "other" ? "neutral" : "accent"}>{a.category_label}</Badge>
        </div>
        <div className="mt-0.5 text-[13px] font-medium leading-snug text-ink">{a.subject}</div>
        {body ? (
          <p className={cn("mt-0.5 whitespace-pre-line text-[12.5px] leading-relaxed text-muted", long && !open && "line-clamp-2")}>{body}</p>
        ) : null}
        <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px]">
          {long ? (
            <button type="button" className="text-accent hover:underline" aria-expanded={open} onClick={() => setOpen(!open)}>
              {open ? "Show less" : "Show the full text"}
            </button>
          ) : null}
          {a.link ? <OutsideLink href={a.link}>Open original</OutsideLink> : <span className="text-faint">No document attached by the exchange</span>}
        </div>
      </div>
    </li>
  );
}

export function Timeline({ list, category, onChange }: {
  list: number | undefined; category: string | undefined; onChange: (next: { list?: number; category?: string }) => void;
}) {
  const lists = useWatchlists();
  const [days, setDays] = useLocalState<string>("ml.news.days", "30");
  const period = PERIODS.some((p) => p.value === days) ? days : "30";
  const q = useQuery({
    queryKey: ["timeline", list ?? null, category ?? null, period],
    queryFn: () => api<TimelinePayload>(`/api/timeline${qs({ watchlist: list, category, days: period })}`),
    placeholderData: keepPreviousData,
  });
  const data = q.data;
  const groups = useMemo(() => groupByDay(data?.items ?? []), [data]);
  const categories = useMemo(() => {
    const known = data?.categories ?? [];
    return category && !known.some((c) => c.key === category) ? [...known, { key: category, label: category.replace(/_/g, " "), count: 0 }] : known;
  }, [data, category]);
  const total = (data?.categories ?? []).reduce((n, c) => n + c.count, 0);
  const all = lists.data?.watchlists ?? [];
  const chip = (active: boolean) => cn(
    "inline-flex h-6 items-center gap-1.5 rounded-full border px-2.5 text-[11.5px] font-medium transition-colors",
    active ? "border-accent bg-accent-soft text-accent" : "border-line-strong bg-surface text-muted hover:text-ink",
  );

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <label className="flex items-center gap-1.5 text-[12px] text-muted">
          Companies
          <Select
            aria-label="Companies"
            className="h-7 max-w-[240px]"
            value={list === undefined ? "" : String(list)}
            onChange={(e) => onChange({ list: e.target.value === "" ? undefined : Number(e.target.value), category })}
          >
            <option value="">All companies</option>
            {all.map((w) => <option key={w.id} value={w.id}>{w.name} ({w.items})</option>)}
            {list !== undefined && !all.some((w) => w.id === list) && !lists.isLoading ? <option value={list}>Watchlist {list}</option> : null}
          </Select>
        </label>
        <Segmented label="Period" value={period} onChange={setDays} options={PERIODS} />
        {q.isFetching && !q.isLoading ? <span className="flex items-center gap-1 text-[11.5px] text-faint"><Loader2 className="size-3.5 animate-spin" /> Updating…</span> : null}
      </div>

      {categories.length ? (
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Kind of announcement">
          <button type="button" className={chip(!category)} aria-pressed={!category} onClick={() => onChange({ list, category: undefined })}>
            All kinds <span className="num text-[10.5px] opacity-80">{total.toLocaleString("en-IN")}</span>
          </button>
          {categories.map((c) => (
            <button key={c.key} type="button" className={chip(category === c.key)} aria-pressed={category === c.key}
              onClick={() => onChange({ list, category: category === c.key ? undefined : c.key })}>
              {c.label} <span className="num text-[10.5px] opacity-80">{c.count.toLocaleString("en-IN")}</span>
            </button>
          ))}
        </div>
      ) : null}

      <Card
        title={data?.scope ? `Exchange filings: ${data.scope}` : "Exchange filings"}
        right={data?.times ? <span>{data.times}</span> : null}
        bodyClassName="p-0"
      >
        {q.isLoading ? <SkeletonRows rows={10} /> : q.isError ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !data || !data.items.length ? (
          <EmptyState
            icon={<FileText className="size-5" />}
            title="No announcements to show"
            action={
              <span className="flex flex-wrap justify-center gap-2">
                {category ? <Button onClick={() => onChange({ list, category: undefined })}>Show all kinds</Button> : null}
                <Button asChild><Link to="/data">Open Data Management</Link></Button>
              </span>
            }
          >
            {data?.note ?? "Nothing matches these filters."}
          </EmptyState>
        ) : (
          <div>
            {groups.map((g) => (
              <section key={g.day || "undated"} aria-label={g.day ? fmtDate(g.day) : "Undated"} className="border-b border-line last:border-b-0">
                <h4 className="sticky top-0 z-10 flex items-baseline justify-between gap-3 border-b border-line bg-surface-2 px-3.5 py-1 text-[11.5px] font-semibold text-ink">
                  <span>{g.day ? `${weekday(g.day)}, ${fmtDate(g.day)}` : "Date not given"}</span>
                  <span className="num font-normal text-faint">{g.items.length} announcement{g.items.length > 1 ? "s" : ""}</span>
                </h4>
                <ul className="divide-y divide-line/70">{g.items.map((a) => <Item key={a.id} a={a} />)}</ul>
              </section>
            ))}
          </div>
        )}
        {data ? (
          <div className="space-y-0.5 border-t border-line bg-surface-2 px-3.5 py-2 text-[11px] leading-snug text-faint">
            <div>
              {data.items.length ? `${data.items.length.toLocaleString("en-IN")} announcement${data.items.length > 1 ? "s" : ""} shown, newest first, in the exchange's own words. Nothing is summarised. ` : ""}
              {data.source ? `Source: ${data.source}.` : ""}
            </div>
            <div>Most recent announcement loaded: {data.latest ? fmtDateTime(data.latest) : <span title="No announcements are loaded yet">{DASH}</span>}.</div>
          </div>
        ) : null}
      </Card>
    </div>
  );
}
