import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { GitCompareArrows, Info, TriangleAlert, X } from "lucide-react";
import { type ReactNode, useCallback, useMemo } from "react";
import { Card, EmptyState, ErrorState, PageHeader } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Skeleton, SkeletonRows } from "@/components/ui/skeleton";
import { api, ApiError, qs } from "@/lib/api";
import { useFormulas } from "@/lib/hooks";
import { useSettings } from "@/lib/settings";
import type { ComparePayload, SecurityHit } from "@/lib/types";
import { cn } from "@/lib/utils";
import { AddCompany } from "./compare/AddCompany";
import { PriceLines } from "./compare/PriceLines";
import { DEFAULT_MAX, parseIds } from "./compare/shared";
import { CompareTable } from "./compare/Table";

const WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight"];
const word = (n: number) => WORDS[n] ?? String(n);
const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const NONE: ReadonlySet<string> = new Set();

function Page({ subtitle, right, children }: { subtitle: ReactNode; right?: ReactNode; children: ReactNode }) {
  return (
    <div className="space-y-3 p-4">
      <PageHeader title="Compare" subtitle={subtitle} right={right} />
      {children}
    </div>
  );
}

/** No companies chosen yet: say what the page does and offer the search box. */
function Landing({ onPick }: { onPick: (hit: SecurityHit) => void }) {
  const more = word(DEFAULT_MAX - 1);
  return (
    <Page subtitle={`Put up to ${word(DEFAULT_MAX)} companies side by side on the same figures, measure by measure.`}>
      <Card title="Choose the first company">
        <div className="flex flex-wrap items-center gap-3">
          <AddCompany onPick={onPick} taken={NONE} autoFocus placeholder="Company name, symbol or ISIN" />
          <span className="text-[12px] text-muted">Search by name, symbol or ISIN. ↑ ↓ to move, Enter to add. You can then add up to {more} more.</span>
        </div>
        <ul className="mt-3 grid grid-cols-1 gap-x-6 gap-y-1 text-[12px] leading-snug text-muted md:grid-cols-2">
          <li><span className="font-medium text-ink">Measure by measure</span>: size, valuation, growth, profitability, balance sheet, ownership, scores and price behaviour, from the same snapshot the screener uses.</li>
          <li><span className="font-medium text-ink">One year of price</span>, with every company rebased to 100 so the lines can be read on one scale.</li>
          <li><span className="font-medium text-ink">Banks and NBFCs</span> can sit beside other businesses: a figure that does not apply to a company stays blank, with the reason on hover.</li>
          <li><span className="font-medium text-ink">From a company page</span>, the Compare button starts a comparison with that company.</li>
        </ul>
      </Card>
    </Page>
  );
}

/** The API answers 404 with a sentence naming the id it could not match; offer to drop that id (or any other). */
function NotFound({ message, ids, onRemove }: { message: string; ids: string[]; onRemove: (id: string) => void }) {
  const named = /'([^']+)'/.exec(message)?.[1]?.toUpperCase();
  const bad = ids.find((id) => id.toUpperCase() === named);
  return (
    <div className="rounded-xl border border-line bg-surface">
      <EmptyState
        icon={<TriangleAlert className="size-5 text-warn" />}
        title="A company in this comparison could not be found"
        action={
          <div className="flex flex-wrap items-center justify-center gap-2">
            {bad ? (
              <Button variant="primary" size="md" onClick={() => onRemove(bad)}>
                {ids.length > 1 ? `Remove ${bad} and compare the rest` : `Remove ${bad} and start again`}
              </Button>
            ) : null}
            <Button asChild size="md"><Link to="/compare" search={{}}>Start a new comparison</Link></Button>
          </div>
        }
      >
        <p>{message}</p>
        <ul className="mt-3 flex flex-wrap justify-center gap-1.5" aria-label="Companies named in this comparison">
          {ids.map((id) => (
            <li key={id} className={cn("inline-flex items-center gap-1 rounded-md border py-0.5 pl-2 pr-0.5 text-[12px]", id === bad ? "border-warn/40 bg-warn-soft text-ink" : "border-line bg-surface-2 text-ink")}>
              <span className="num font-semibold">{id}</span>
              {id === bad ? <span className="text-warn">not found</span> : null}
              <button type="button" onClick={() => onRemove(id)} aria-label={`Remove ${id}`} title={`Remove ${id}`} className="rounded p-1 text-muted hover:bg-surface-3 hover:text-ink">
                <X className="size-3.5" />
              </button>
            </li>
          ))}
        </ul>
      </EmptyState>
    </div>
  );
}

/**
 * /compare?ids=RELIANCE,TCS : up to four companies side by side. The `ids` search parameter is
 * the whole state, so a comparison can be reopened from its address; adding or removing a
 * company rewrites it. Without it, the page explains itself and offers the search box.
 */
export function Compare() {
  useSettings();
  const navigate = useNavigate();
  const search = useSearch({ strict: false }) as { ids?: string };
  const formulas = useFormulas();
  const ids = useMemo(() => parseIds(search.ids), [search.ids]);
  const key = ids.join(",");
  const q = useQuery({
    queryKey: ["compare", key],
    queryFn: () => api<ComparePayload>(`/api/compare${qs({ ids: key })}`),
    enabled: ids.length > 0,
    placeholderData: keepPreviousData,
  });
  const setIds = useCallback(
    (next: string[]) => void navigate({ to: "/compare", search: next.length ? { ids: next.join(",") } : {} }),
    [navigate],
  );

  const data = ids.length ? q.data : undefined;
  const busy = q.isPlaceholderData;          // the previous comparison stays on screen while the new one loads
  // Once the API has answered, its ISINs are the list: a symbol or BSE code in the address is replaced on the next change.
  const current = useMemo(() => (data && !busy ? data.companies.map((c) => c.isin) : ids), [data, busy, ids]);
  const add = useCallback((hit: SecurityHit) => {
    if (!current.some((id) => id.toUpperCase() === hit.isin.toUpperCase())) setIds([...current, hit.isin]);
  }, [current, setIds]);
  const remove = useCallback((id: string) => setIds(current.filter((x) => x.toUpperCase() !== id.toUpperCase())), [current, setIds]);

  if (ids.length === 0) return <Landing onPick={add} />;

  const max = data?.max ?? DEFAULT_MAX;
  const subtitle = `Up to ${word(max)} companies side by side on the figures the screener holds. A description of the numbers, not a recommendation.`;

  if (q.isError) {
    const missing = q.error instanceof ApiError && q.error.status === 404;
    return (
      <Page subtitle={subtitle}>
        {missing ? <NotFound message={q.error.message} ids={ids} onRemove={remove} /> : (
          <div className="rounded-xl border border-line bg-surface">
            <ErrorState error={q.error} retry={() => void q.refetch()} />
            <p className="pb-6 text-center text-[12px] text-muted">
              Or <Link to="/compare" search={{}} className="text-accent hover:underline">start a new comparison</Link>.
            </p>
          </div>
        )}
      </Page>
    );
  }
  if (!data) {
    return (
      <Page subtitle={subtitle}>
        <div className="rounded-xl border border-line bg-surface"><SkeletonRows rows={16} /></div>
        <Skeleton className="h-[300px] rounded-xl" />
      </Page>
    );
  }

  const { companies } = data;
  const taken = new Set(companies.map((c) => c.isin));
  const drawn = new Set((data.prices?.series ?? []).map((s) => s.isin));
  const full = companies.length >= max;
  const warnings = data.notes.slice(0, -1);       // the last note explains the marker and sits under the table
  const dropped = !busy && ids.length > max ? ids.length - max : 0;
  return (
    <Page
      subtitle={subtitle}
      right={full ? (
        <span className="max-w-[320px] text-right text-[12px] leading-snug text-muted">
          {capital(word(max))} companies is the most that can be compared. Remove one to add another.
        </span>
      ) : <AddCompany onPick={add} taken={taken} disabled={busy} />}
    >
      {warnings.length || dropped ? (
        <div className="space-y-1.5 rounded-xl border border-warn/40 bg-warn-soft px-3.5 py-2.5 text-[12.5px] leading-snug text-ink" role="note" aria-label="Before you compare">
          {dropped ? (
            <p className="flex items-start gap-2">
              <Info className="mt-px size-4 shrink-0 text-warn" aria-hidden />
              <span>This link names {word(ids.length)} companies; only the first {word(max)} are compared.</span>
            </p>
          ) : null}
          {warnings.map((n) => (
            <p key={n} className="flex items-start gap-2">
              <TriangleAlert className="mt-px size-4 shrink-0 text-warn" aria-hidden />
              <span>{n}</span>
            </p>
          ))}
        </div>
      ) : null}

      <Card
        title={<span className="inline-flex items-center gap-1.5"><GitCompareArrows className="size-3.5 text-muted" aria-hidden />Side by side</span>}
        right={<span>{companies.length} of {max} companies{busy ? " · updating…" : ""}</span>}
        bodyClassName="p-0"
      >
        <CompareTable data={data} formulas={formulas} drawn={drawn} busy={busy} onRemove={remove} />
      </Card>

      <Card title="Price over the past year" right={<span>each company rebased to 100</span>}>
        <PriceLines prices={data.prices} companies={companies} />
      </Card>
    </Page>
  );
}
