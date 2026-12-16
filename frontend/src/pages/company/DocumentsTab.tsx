import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { MessageSquareText, Search, Sparkles } from "lucide-react";
import { useState } from "react";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { fmtDate, fmtNumber } from "@/lib/format";
import type { CompanyHeader } from "@/lib/types";
import { ExchangeFilings } from "@/pages/documents/Library";
import { DocTypeBadge } from "@/pages/documents/shared";
import type { DocListing } from "@/pages/documents/types";

/** This company's documents in my library, what the exchange has for it, and a way to ask about it. */
export function DocumentsTab({ head }: { head: CompanyHeader }) {
  const navigate = useNavigate();
  const symbol = head.nse_symbol ?? head.bse_symbol ?? head.bse_code ?? head.isin;
  const [question, setQuestion] = useState("");
  const [find, setFind] = useState("");
  const lib = useQuery({
    queryKey: ["documents", "list", head.isin, ""],
    queryFn: () => api<DocListing>(`/api/documents?isin=${encodeURIComponent(head.isin)}`),
  });
  const docs = lib.data?.documents ?? [];
  return (
    <div className="space-y-3">
      <div className="grid gap-3 lg:grid-cols-2">
        <Card title={`Ask about ${head.name}`} right={<span>Local AI, cites a source for every statement</span>}>
          <form className="space-y-2" onSubmit={(e) => {
            e.preventDefault();
            navigate({ to: "/documents", search: { tab: "assistant", company: symbol, ask: question.trim() || undefined } });
          }}>
            <Input value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="e.g. What did management say about capex and margins?" aria-label="Question about this company" />
            <div className="flex flex-wrap gap-2">
              <Button type="submit" variant="primary"><MessageSquareText />Ask</Button>
              <Button type="button" onClick={() => navigate({ to: "/documents", search: { tab: "assistant", company: symbol } })}><Sparkles />Draft a SWOT</Button>
            </div>
            <p className="text-[11.5px] text-faint">Answers use this company's reported figures, scores and red flags, plus the documents below. Nothing leaves this Mac.</p>
          </form>
        </Card>
        <Card title="Search this company's documents">
          <form className="flex gap-2" onSubmit={(e) => {
            e.preventDefault();
            if (find.trim()) navigate({ to: "/documents", search: { tab: "search", q: find.trim(), company: head.isin } });
          }}>
            <Input value={find} onChange={(e) => setFind(e.target.value)} placeholder="e.g. order book, ARPU, capacity utilisation" aria-label="Search this company's documents" />
            <Button type="submit" disabled={!find.trim()}><Search />Search</Button>
          </form>
          <p className="mt-2 text-[11.5px] text-faint">Searches the full text of this company's documents in your library (remove the filter on the results page to search all).</p>
        </Card>
      </div>

      <Card title="In your library" right={lib.data ? <span>{fmtNumber(docs.length, 0)} document{docs.length === 1 ? "" : "s"}</span> : null} bodyClassName="p-0">
        {lib.isLoading ? <SkeletonRows rows={3} className="p-3" /> : lib.error ? <ErrorState error={lib.error} retry={() => lib.refetch()} /> : docs.length ? (
          <ul className="divide-y divide-line">
            {docs.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center gap-2 px-3.5 py-2 text-[12.5px]">
                <button type="button" className="font-medium text-ink hover:text-accent" onClick={() => navigate({ to: "/documents", search: { doc: d.id } })}>{d.display_title}</button>
                <DocTypeBadge type={d.doc_type} label={d.doc_type_label} />
                <span className="num text-muted">{d.pages} pages</span>
                {d.summaries ? <Badge tone="accent">Summary</Badge> : null}
                {!d.searchable ? <Badge tone="warn">No text</Badge> : null}
                {d.published_at ? <span className="ml-auto text-[11.5px] text-faint">published {fmtDate(d.published_at.slice(0, 10))}</span> : null}
              </li>
            ))}
          </ul>
        ) : (
          <EmptyState title="No documents for this company yet">Fetch its concall transcripts, presentations and annual reports below, or drop PDFs on the Documents & AI page.</EmptyState>
        )}
      </Card>

      <Card title="Filings on the exchange" right={<span>From the announcements loaded for this company and NSE's annual-report list</span>}>
        <ExchangeFilings ident={head.isin} compact />
      </Card>
    </div>
  );
}
