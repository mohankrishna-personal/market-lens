import { useNavigate, useSearch } from "@tanstack/react-router";
import { PageHeader } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import type { DocumentsSearch } from "@/router";
import { cn } from "@/lib/utils";
import { Assistant } from "./Assistant";
import { DocumentView } from "./DocumentView";
import { Guidance } from "./Guidance";
import { Library } from "./Library";
import { Search } from "./Search";
import { useAiStatus } from "./shared";

const TABS = [
  { key: "library", label: "Library" },
  { key: "search", label: "Search" },
  { key: "guidance", label: "Concall guidance" },
  { key: "assistant", label: "AI assistant" },
] as const;

/**
 * Documents & AI: my annual reports, presentations and concall transcripts (read and indexed on this Mac), full-text search
 * across them, concall summaries, and a local research assistant that cites a source for every statement.
 */
export function Documents() {
  const search = useSearch({ strict: false }) as DocumentsSearch;
  const navigate = useNavigate();
  const status = useAiStatus();
  const tab = TABS.some((t) => t.key === search.tab) ? (search.tab as (typeof TABS)[number]["key"]) : "library";
  const viewing = search.doc && tab !== "assistant" && tab !== "guidance";
  return (
    <div className="space-y-3 p-4">
      <PageHeader
        title="Documents & AI"
        subtitle="Your annual reports, investor presentations and concall transcripts: searched, summarised and questioned on this Mac. Nothing is uploaded."
        right={status.data ? (
          <Badge tone={status.data.ready ? "up" : "warn"} title={status.data.message}>
            AI: {status.data.ready ? `${status.data.model}, on this Mac` : status.data.state === "not_installed" ? "not installed" : status.data.state === "no_model" ? "model not downloaded" : "starts when used"}
          </Badge>
        ) : null}
      />
      <div role="tablist" aria-label="Documents sections" className="flex gap-0.5 border-b border-line">
        {TABS.map((t) => (
          <button key={t.key} role="tab" type="button" aria-selected={t.key === tab && !viewing}
            onClick={() => navigate({ to: "/documents", search: t.key === "library" ? {} : { tab: t.key } })}
            className={cn("h-9 border-b-2 px-3 text-[12.5px] font-medium", t.key === tab && !viewing ? "border-accent text-accent" : "border-transparent text-muted hover:text-ink")}>
            {t.label}
          </button>
        ))}
      </div>
      <div role="tabpanel">
        {viewing ? <DocumentView docId={search.doc as string} page={search.page} query={search.q} />
          : tab === "search" ? <Search initial={search.q} initialCompany={search.company} />
            : tab === "guidance" ? <Guidance company={search.company} />
            : tab === "assistant" ? <Assistant company={search.company} doc={search.doc} ask={search.ask} />
              : <Library />}
      </div>
    </div>
  );
}
