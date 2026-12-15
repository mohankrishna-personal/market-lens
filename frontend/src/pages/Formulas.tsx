import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { useMemo, useState } from "react";
import { EmptyState, ErrorState, PageHeader } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { Formula } from "@/lib/types";

const UNIT: Record<string, string> = {
  pct: "%", x: "times", INR_CR: "Rs crore", INR: "Rs", days: "days", score: "score", count: "count",
};

/** Every calculation in the app, straight from the backend's formula catalogue. */
export function Formulas() {
  const q = useQuery({
    queryKey: ["formulas-page"],
    queryFn: () => api<{ formulas: Formula[]; categories: Record<string, string> }>("/api/formulas"),
    staleTime: Infinity,
  });
  const [text, setText] = useState("");
  const groups = useMemo(() => {
    const needle = text.trim().toLowerCase();
    const list = (q.data?.formulas ?? []).filter((f) => !needle || `${f.name} ${f.id} ${f.meaning} ${f.formula}`.toLowerCase().includes(needle));
    return Object.entries(q.data?.categories ?? {})
      .map(([key, title]) => ({ key, title, items: list.filter((f) => f.category === key) }))
      .filter((g) => g.items.length);
  }, [q.data, text]);

  return (
    <div className="mx-auto max-w-[1100px] space-y-3 p-4">
      <PageHeader
        title="Formula catalogue"
        subtitle="How every number in Market Lens is calculated. The same definitions drive the tooltips, the screener and the documentation."
        right={
          <div className="relative w-72">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 size-3.5 text-faint" />
            <Input value={text} onChange={(e) => setText(e.target.value)} placeholder="Find a ratio or indicator" className="pl-8" aria-label="Filter formulas" />
          </div>
        }
      />
      <div className="rounded-xl border border-line bg-surface px-3.5 py-2.5 text-[12px] leading-relaxed text-muted">
        Amounts are in Rs crore unless stated. Trailing twelve months (TTM): P&L and cash-flow items are the sum of the last four quarters;
        balance-sheet items use the latest value. A flow compared with a balance uses the average of opening and closing balances.
        Prices are adjusted for splits and bonuses. A figure that cannot be computed shows “—” with the reason, never zero.
      </div>
      {q.isLoading ? <SkeletonRows rows={12} /> : q.isError ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !groups.length ? (
        <EmptyState title="Nothing matches">Try a shorter word, for example “ROE” or “delivery”.</EmptyState>
      ) : (
        groups.map((g) => (
          <section key={g.key} className="overflow-hidden rounded-xl border border-line bg-surface">
            <h2 className="border-b border-line bg-surface-2 px-3.5 py-2 text-[12.5px] font-semibold text-ink">{g.title}</h2>
            <table className="w-full text-[12.5px]">
              <tbody>
                {g.items.map((f) => (
                  <tr key={f.id} className="border-b border-line/70 align-top last:border-b-0">
                    <td className="w-[210px] px-3.5 py-2">
                      <div className="font-semibold text-ink">{f.name}</div>
                      <div className="mt-0.5 flex items-center gap-1.5">
                        <Badge tone="outline">{UNIT[f.unit] ?? f.unit}</Badge>
                        {f.higher_is_better === true ? <span className="text-[11px] text-faint">higher is better</span> : f.higher_is_better === false ? <span className="text-[11px] text-faint">lower is better</span> : null}
                      </div>
                    </td>
                    <td className="px-2 py-2 text-muted">{f.meaning}</td>
                    <td className="w-[44%] px-3.5 py-2 text-ink">
                      {f.formula}
                      {f.notes ? <div className="mt-1 text-[11.5px] text-faint">{f.notes}</div> : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        ))
      )}
    </div>
  );
}
