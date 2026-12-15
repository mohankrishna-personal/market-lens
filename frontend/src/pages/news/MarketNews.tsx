import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Newspaper, RefreshCw } from "lucide-react";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { DASH, fmtDateTime } from "@/lib/format";
import type { NewsPayload } from "@/lib/types";
import { OutsideLink } from "./shared";

/** Headlines from publisher feeds: title, publisher and time, each linking to the article. Fetched when this view opens. */
export function MarketNews() {
  const q = useQuery({ queryKey: ["market-news"], queryFn: () => api<NewsPayload>("/api/news"), staleTime: 10 * 60_000 });
  const data = q.data;
  const errors = [...(data?.errors ?? []), ...(data?.error ? [data.error] : [])];
  return (
    <Card
      title="Market news"
      bodyClassName="p-0"
      right={
        <Button size="sm" variant="ghost" onClick={() => q.refetch()} disabled={q.isFetching}>
          <RefreshCw className={q.isFetching ? "animate-spin" : undefined} /> {q.isFetching ? "Checking the feeds…" : "Check again"}
        </Button>
      }
    >
      {q.isLoading ? <SkeletonRows rows={10} /> : q.isError ? <ErrorState error={q.error} retry={() => q.refetch()} /> : data ? (
        <>
          {errors.length ? (
            <div className="flex items-start gap-2 border-b border-line bg-warn-soft px-3.5 py-2 text-[12px] leading-snug text-warn" role="status">
              <AlertTriangle className="mt-px size-4 shrink-0" />
              <div>
                <div className="font-semibold">Some feeds did not answer just now. Headlines fetched earlier are still shown.</div>
                <ul className="mt-0.5 list-disc pl-4">{errors.map((e) => <li key={e}>{e}</li>)}</ul>
              </div>
            </div>
          ) : null}
          {data.items.length ? (
            <ul className="divide-y divide-line/70">
              {data.items.map((n) => (
                <li key={n.link} className="px-3.5 py-2.5">
                  <OutsideLink href={n.link} className="text-[13px] font-medium leading-snug text-ink hover:text-accent">{n.title}</OutsideLink>
                  <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11.5px] text-muted">
                    <span className="font-medium">{n.publisher || n.feed}</span>
                    <span aria-hidden>·</span>
                    <span className="num">{n.at ? fmtDateTime(n.at) : <span className="dash" title="The feed gave no publication time">{DASH}</span>}</span>
                    {n.feed && n.feed !== n.publisher ? <span className="rounded bg-surface-3 px-1 text-[10.5px] text-faint">{n.feed}</span> : null}
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState icon={<Newspaper className="size-5" />} title="No headlines to show" action={<Button onClick={() => q.refetch()}>Check again</Button>}>
              {data.reason ?? data.note ?? "The feeds returned no recent headlines."}
            </EmptyState>
          )}
          <div className="space-y-0.5 border-t border-line bg-surface-2 px-3.5 py-2 text-[11px] leading-snug text-faint">
            {data.source ? <div>Source: {data.source}. Market Lens stores no article text; open a headline to read it at the publisher.</div> : null}
            {data.feeds?.length ? <div>Feeds: {data.feeds.join(", ")}.</div> : null}
            {data.items.length && data.note ? <div>{data.note}</div> : null}
          </div>
        </>
      ) : null}
    </Card>
  );
}
