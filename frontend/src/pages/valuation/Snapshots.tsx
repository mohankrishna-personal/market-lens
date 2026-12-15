import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { FolderOpen, Save, Trash2 } from "lucide-react";
import { useState } from "react";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api, del, post, qs } from "@/lib/api";
import { DASH, fmtDate, isNum } from "@/lib/format";
import type { ValuationSnapshot } from "@/lib/types";
import { cn } from "@/lib/utils";
import { ConfirmDialog } from "../screener/shared";
import { methodLabel, Mos, rupees, type Saveable } from "./shared";

const th = "whitespace-nowrap border-b border-line bg-surface-2 px-2.5 py-1.5 text-left text-[10.5px] font-semibold uppercase tracking-wide text-muted";
const td = "whitespace-nowrap border-b border-line/70 px-2.5 py-[5px] text-[12.5px]";

function useSnapshots(isin?: string) {
  return useQuery({
    queryKey: ["valuation-snapshots", isin ?? "all"],
    queryFn: () => api<{ snapshots: ValuationSnapshot[] }>(`/api/valuation/snapshots${qs({ isin })}`),
  });
}

function Value({ s }: { s: ValuationSnapshot }) {
  const v = s.result?.value_per_share;
  return isNum(v) ? <>{rupees(v)}</> : <span className="dash" title="The model gave no value with the saved assumptions">{DASH}</span>;
}

/** Every saved valuation, across companies. Opening one goes to that company in the Lab. */
export function AllSnapshots() {
  const q = useSnapshots();
  const rows = q.data?.snapshots ?? [];
  return (
    <Card title="Saved valuations" bodyClassName="p-0" right={rows.length ? <span>{rows.length} saved</span> : null}>
      {q.isLoading ? <SkeletonRows rows={4} /> : q.isError ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !rows.length ? (
        <EmptyState className="py-8" title="No saved valuations yet">
          Choose a company above, set your assumptions, and press Save to keep the estimate with the price and data date it was made on.
        </EmptyState>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] border-separate border-spacing-0">
            <thead>
              <tr>
                <th scope="col" className={th}>Company</th>
                <th scope="col" className={th}>Method</th>
                <th scope="col" className={th}>Name</th>
                <th scope="col" className={cn(th, "text-right")}>Estimated value / share</th>
                <th scope="col" className={cn(th, "text-right")}>Price then</th>
                <th scope="col" className={th}>Saved on</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((s) => (
                <tr key={s.id} className="hover:bg-surface-2">
                  <td className={td}>
                    <Link to="/valuation" search={{ id: s.isin }} className="hover:underline" title={`Open ${s.company ?? s.isin} in the Lab`}>
                      <span className="font-semibold text-ink">{s.symbol ?? s.isin}</span>{" "}
                      {s.company ? <span className="text-faint">{s.company}</span> : null}
                    </Link>
                  </td>
                  <td className={td}><Badge tone="neutral">{methodLabel(s.method)}</Badge></td>
                  <td className={cn(td, "text-ink")}>{s.name || <span className="text-faint">Untitled</span>}</td>
                  <td className={cn(td, "num text-right font-semibold text-ink")}><Value s={s} /></td>
                  <td className={cn(td, "num text-right")}>{isNum(s.price) ? rupees(s.price) : <span className="dash" title="No price was stored with this valuation">{DASH}</span>}</td>
                  <td className={cn(td, "num text-muted")}>{fmtDate(s.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

/** Save the estimate on screen, and load back or delete earlier ones for this company. */
export function CompanySnapshots({ isin, current, onLoad }: { isin: string; current: Saveable | null; onLoad: (s: ValuationSnapshot) => string | null }) {
  const qc = useQueryClient();
  const q = useSnapshots(isin);
  const [name, setName] = useState("");
  const [doomed, setDoomed] = useState<ValuationSnapshot | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const changed = () => void qc.invalidateQueries({ queryKey: ["valuation-snapshots"] });
  const save = useMutation({
    mutationFn: (c: Saveable) => post<{ id: number }>("/api/valuation/snapshots", {
      isin, method: c.method, name: name.trim() || null, inputs: c.inputs, result: c.result, price: c.price, data_as_of: c.data_as_of,
    }),
    onSuccess: () => {
      setName("");
      setNotice("Saved.");
      changed();
    },
  });
  const remove = useMutation({
    mutationFn: (id: number) => del(`/api/valuation/snapshots/${id}`),
    onSuccess: () => {
      setDoomed(null);
      setNotice(null);
      changed();
    },
  });
  const rows = q.data?.snapshots ?? [];
  return (
    <Card title="Saved valuations for this company" bodyClassName="p-0">
      <form
        className="flex flex-wrap items-center gap-2 border-b border-line px-3.5 py-2.5"
        onSubmit={(e) => {
          e.preventDefault();
          if (current && !save.isPending) save.mutate(current);
        }}
      >
        <Input
          value={name}
          onChange={(e) => {
            setName(e.target.value);
            setNotice(null);
          }}
          maxLength={80}
          aria-label="Name for this valuation"
          placeholder="Name this valuation, e.g. “Cautious case”"
          className="h-7 w-[280px] max-w-full text-[12.5px]"
        />
        <Button type="submit" size="sm" variant="primary" disabled={!current || save.isPending}
          title={current ? "Keep these assumptions and the result, with today's price and data date" : "Available once the assumptions on screen have produced a result"}>
          <Save /> {save.isPending ? "Saving…" : "Save"}
        </Button>
        <span className="text-[11.5px] text-muted" aria-live="polite">
          {save.isError ? <span className="text-down">{(save.error as Error).message}</span>
            : notice ?? (current ? `Saves the ${methodLabel(current.method)} estimate on screen.` : "Nothing to save until the assumptions produce a result.")}
        </span>
      </form>
      {q.isLoading ? <SkeletonRows rows={3} /> : q.isError ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !rows.length ? (
        <div className="px-4 py-6 text-center text-[12px] text-muted">Nothing saved for this company yet.</div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] border-separate border-spacing-0">
            <thead>
              <tr>
                <th scope="col" className={th}>Name</th>
                <th scope="col" className={th}>Method</th>
                <th scope="col" className={cn(th, "text-right")}>Estimated value / share</th>
                <th scope="col" className={cn(th, "text-right")}>Margin of safety then</th>
                <th scope="col" className={cn(th, "text-right")}>Price then</th>
                <th scope="col" className={th}>Data date</th>
                <th scope="col" className={th}>Saved on</th>
                <th scope="col" className={th}><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((s) => (
                <tr key={s.id} className="hover:bg-surface-2">
                  <td className={cn(td, "font-medium text-ink")}>{s.name || <span className="font-normal text-faint">Untitled</span>}</td>
                  <td className={td}><Badge tone="neutral">{methodLabel(s.method)}</Badge></td>
                  <td className={cn(td, "num text-right font-semibold text-ink")}><Value s={s} /></td>
                  <td className={cn(td, "text-right")}><Mos v={s.result?.margin_of_safety} /></td>
                  <td className={cn(td, "num text-right")}>{isNum(s.price) ? rupees(s.price) : <span className="dash" title="No price was stored with this valuation">{DASH}</span>}</td>
                  <td className={cn(td, "num text-muted")}>{fmtDate(s.data_as_of)}</td>
                  <td className={cn(td, "num text-muted")}>{fmtDate(s.created_at)}</td>
                  <td className={cn(td, "text-right")}>
                    <span className="inline-flex gap-1">
                      <Button size="sm" variant="outline" aria-label={`Load ${s.name || "untitled valuation"} into the form`}
                        onClick={() => setNotice(onLoad(s) ?? `Loaded “${s.name || "Untitled"}” into the form.`)}>
                        <FolderOpen /> Load
                      </Button>
                      <Button size="sm" variant="ghost" aria-label={`Delete ${s.name || "untitled valuation"}`} onClick={() => setDoomed(s)}>
                        <Trash2 /> Delete
                      </Button>
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <ConfirmDialog
        open={doomed !== null}
        onOpenChange={(v) => !v && setDoomed(null)}
        title="Delete this saved valuation?"
        confirmLabel={remove.isPending ? "Deleting…" : "Delete"}
        busy={remove.isPending}
        onConfirm={() => doomed && remove.mutate(doomed.id)}
      >
        “{doomed?.name || "Untitled"}” ({doomed ? methodLabel(doomed.method) : ""}) will be removed. This cannot be undone.
        {remove.isError ? <div className="mt-2 text-down">{(remove.error as Error).message}</div> : null}
      </ConfirmDialog>
    </Card>
  );
}
