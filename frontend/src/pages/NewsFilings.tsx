import { useNavigate, useSearch } from "@tanstack/react-router";
import { useState } from "react";
import { PageHeader } from "@/components/States";
import { Segmented } from "@/components/ui/segmented";
import { useSettings } from "@/lib/settings";
import { MarketNews } from "./news/MarketNews";
import { Timeline } from "./news/Timeline";

type View = "filings" | "news";
const VIEWS: { value: View; label: string; title: string }[] = [
  { value: "filings", label: "Exchange filings", title: "Announcements companies made to the exchange, newest first" },
  { value: "news", label: "Market news", title: "Headlines from publisher feeds" },
];

/** /news?list=3&category=results : announcements for a watchlist and/or one kind; the second view is market headlines. */
export function NewsFilings() {
  useSettings();
  const navigate = useNavigate();
  const search = useSearch({ strict: false }) as { list?: number; category?: string };
  const [view, setView] = useState<View>("filings");
  return (
    <div className="space-y-3 p-4">
      <PageHeader
        title="News & Filings"
        subtitle={view === "filings"
          ? "What companies told the exchange, in the exchange's own words, with a link to each original document."
          : "Headlines and links only. Nothing is summarised or rewritten."}
        right={<Segmented label="View" size="md" value={view} onChange={setView} options={VIEWS} />}
      />
      {view === "filings" ? (
        <Timeline
          list={search.list}
          category={search.category}
          onChange={(next) => void navigate({ to: "/news", search: { list: next.list, category: next.category }, replace: true })}
        />
      ) : <MarketNews />}
    </div>
  );
}
