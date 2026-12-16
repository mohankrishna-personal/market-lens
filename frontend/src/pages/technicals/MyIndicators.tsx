import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { Card, EmptyState, ErrorState, FreshnessChip } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Select } from "@/components/ui/select";
import { Skeleton, SkeletonRows } from "@/components/ui/skeleton";
import { api, del, post, put, qs } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import { useLocalState } from "@/lib/hooks";
import type { PriceSeries } from "@/lib/types";
import { Tip } from "@/components/ui/tooltip";
import { IndicatorChart, slotFor } from "./IndicatorChart";
import { FormulaTip } from "./shared";
import type { Indicator, IndicatorList, IndicatorPayload, IndicatorType } from "./types";

interface Draft {
  id: number | null;
  name: string;
  type: string;
  params: Record<string, string>;
}

function blankDraft(t: IndicatorType | undefined): Draft {
  return { id: null, name: "", type: t?.type ?? "", params: Object.fromEntries((t?.params ?? []).map((p) => [p.key, String(p.default)])) };
}

/** Checks a draft the way the backend does, so the message appears before saving. Null when it is fine. */
export function draftProblem(d: Draft, spec: IndicatorType | undefined, existing: Indicator[]): string | null {
  const name = d.name.trim().replace(/\s+/g, " ");
  if (!name) return "Give the indicator a name.";
  if (name.length > 40) return "Keep the name to 40 characters or fewer.";
  if (!spec) return "Choose one of the indicator types offered.";
  if (existing.some((i) => i.id !== d.id && i.name.toLowerCase() === name.toLowerCase())) return `You already have an indicator called “${name}”. Choose another name.`;
  for (const p of spec.params) {
    const raw = (d.params[p.key] ?? "").trim();
    const v = Number(raw);
    if (raw === "" || !Number.isFinite(v)) return `${p.label} must be a number.`;
    if (p.kind === "int" && !Number.isInteger(v)) return `${p.label} must be a whole number.`;
    if (v < p.min || v > p.max) return `${p.label} must be between ${String(p.min)} and ${String(p.max)}.`;
  }
  return null;
}

function Editor({ list, draft, setDraft, onDone }: { list: IndicatorList; draft: Draft; setDraft: (d: Draft) => void; onDone: () => void }) {
  const qc = useQueryClient();
  const spec = list.types.find((t) => t.type === draft.type);
  const problem = draftProblem(draft, spec, list.indicators);
  const [touched, setTouched] = useState(false);
  const save = useMutation({
    mutationFn: () => {
      const body = { name: draft.name.trim(), type: draft.type, params: Object.fromEntries(Object.entries(draft.params).filter(([k]) => spec?.params.some((p) => p.key === k)).map(([k, v]) => [k, Number(v)])) };
      return draft.id === null ? post<Indicator>("/api/technicals/indicators", body) : put<Indicator>(`/api/technicals/indicators/${draft.id}`, body);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["technicals", "indicators"] });
      qc.invalidateQueries({ queryKey: ["technicals", "indicator-series"] });
      onDone();
    },
  });
  const changeType = (type: string) => {
    const t = list.types.find((x) => x.type === type);
    setDraft({ ...draft, type, params: Object.fromEntries((t?.params ?? []).map((p) => [p.key, draft.params[p.key] ?? String(p.default)])) });
  };
  return (
    <form
      className="space-y-2.5 border-t border-line bg-surface-2/40 px-3.5 py-3"
      aria-label={draft.id === null ? "New indicator" : "Edit indicator"}
      onSubmit={(e) => {
        e.preventDefault();
        setTouched(true);
        if (!problem) save.mutate();
      }}
    >
      <div className="text-[12.5px] font-semibold text-ink">{draft.id === null ? "New indicator" : `Edit “${draft.name}”`}</div>
      <div className="flex flex-wrap items-end gap-2">
        <label className="flex flex-col gap-1 text-[11.5px] text-muted">
          Name
          <Input aria-label="Indicator name" value={draft.name} maxLength={60} onChange={(e) => setDraft({ ...draft, name: e.target.value })} className="h-8 w-[200px]" placeholder="For example: Fast EMA" />
        </label>
        <label className="flex flex-col gap-1 text-[11.5px] text-muted">
          Type
          <Select aria-label="Indicator type" value={draft.type} onChange={(e) => changeType(e.target.value)} className="w-[250px]">
            {list.types.map((t) => <option key={t.type} value={t.type}>{t.label}</option>)}
          </Select>
        </label>
        {(spec?.params ?? []).map((p) => (
          <label key={p.key} className="flex flex-col gap-1 text-[11.5px] text-muted">
            {p.label}
            <Input aria-label={p.label} type="number" inputMode="decimal" min={p.min} max={p.max} step={p.kind === "int" ? 1 : 0.1}
              value={draft.params[p.key] ?? ""} onChange={(e) => setDraft({ ...draft, params: { ...draft.params, [p.key]: e.target.value } })} className="h-8 w-[110px]" />
          </label>
        ))}
        <div className="flex gap-1.5">
          <Button type="submit" variant="primary" size="md" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save"}</Button>
          <Button type="button" variant="ghost" size="md" onClick={onDone}>Cancel</Button>
        </div>
      </div>
      {spec ? (
        <div className="text-[11.5px] text-faint">
          {spec.pane === "price" ? "Drawn on the price." : "Drawn in its own panel under the price."}{" "}
          {spec.params.map((p) => `${p.label}: ${String(p.min)} to ${String(p.max)}`).join("; ")}.
        </div>
      ) : null}
      {touched && problem ? <div role="alert" className="text-[12px] text-down">{problem}</div> : null}
      {save.isError ? <div role="alert" className="text-[12px] text-down">{(save.error as Error).message}</div> : null}
    </form>
  );
}

function IndicatorRow({ item, shown, onToggle, onEdit }: { item: Indicator; shown: boolean; onToggle: (on: boolean) => void; onEdit: () => void }) {
  const qc = useQueryClient();
  const [confirm, setConfirm] = useState(false);
  const remove = useMutation({
    mutationFn: () => del(`/api/technicals/indicators/${item.id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["technicals"] }),
  });
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line/70 px-3.5 py-2 first:border-t-0">
      <label className="flex min-w-[220px] flex-1 items-center gap-2 text-[12.5px]">
        <input type="checkbox" checked={shown} onChange={(e) => onToggle(e.target.checked)} aria-label={`Show ${item.name} on the chart`} />
        <span className="font-medium text-ink">{item.name}</span>
        <Tip content={<FormulaTip id={item.formula_id} />}><span className="cursor-help text-muted underline decoration-dotted underline-offset-4">{item.label}</span></Tip>
      </label>
      <Badge tone="neutral">{item.pane === "price" ? "On the price" : "Own panel"}</Badge>
      {confirm ? (
        <span className="flex items-center gap-1.5 text-[12px]">
          Delete “{item.name}”?
          <Button size="sm" variant="danger" onClick={() => remove.mutate()} disabled={remove.isPending}>Delete</Button>
          <Button size="sm" variant="ghost" onClick={() => setConfirm(false)}>Keep</Button>
        </span>
      ) : (
        <span className="flex items-center gap-1">
          <Button size="icon" variant="ghost" onClick={onEdit} aria-label={`Edit ${item.name}`} title="Edit"><Pencil /></Button>
          <Button size="icon" variant="ghost" onClick={() => setConfirm(true)} aria-label={`Delete ${item.name}`} title="Delete"><Trash2 /></Button>
        </span>
      )}
      {remove.isError ? <span role="alert" className="w-full text-[12px] text-down">{(remove.error as Error).message}</span> : null}
    </li>
  );
}

function ChartPanel({ id, list, hidden }: { id: string; list: IndicatorList; hidden: number[] }) {
  const [tf, setTf] = useState<"D" | "W" | "M">("D");
  const visible = list.indicators.filter((i) => !hidden.includes(i.id));
  const ids = visible.map((i) => i.id).join(",");
  const prices = useQuery({
    queryKey: ["technicals", "close", id, tf],
    queryFn: () => api<PriceSeries>(`/api/company/${encodeURIComponent(id)}/prices${qs({ tf, adjusted: true })}`),
  });
  const series = useQuery({
    queryKey: ["technicals", "indicator-series", id, tf, ids],
    queryFn: () => api<IndicatorPayload>(`/api/company/${encodeURIComponent(id)}/technicals/indicators${qs({ ids, tf, adjusted: true })}`),
    enabled: ids.length > 0,
    placeholderData: keepPreviousData,
  });
  const slots = useMemo(() => Object.fromEntries(list.indicators.map((i, n) => [i.id, slotFor(n)])), [list.indicators]);
  const p = prices.data;
  const s = series.data;
  const reason = p?.meta.reason ?? s?.meta.reason;
  return (
    <Card title={`My indicators on ${id}`}
      right={<span className="flex items-center gap-2">
        {p?.meta.last ? <FreshnessChip label={p.meta.freshness ?? "end-of-day"} date={fmtDate(p.meta.last)} /> : null}
        <Segmented label="Timeframe" value={tf} onChange={setTf} options={[{ value: "D", label: "Daily" }, { value: "W", label: "Weekly" }, { value: "M", label: "Monthly" }]} />
      </span>}>
      {prices.isLoading || (series.isLoading && ids) ? <Skeleton className="h-[320px] w-full" /> :
        prices.error ? <ErrorState error={prices.error} retry={() => prices.refetch()} /> :
        series.error ? <ErrorState error={series.error} retry={() => series.refetch()} /> :
        !p || p.t.length === 0 ? <EmptyState title="No prices to draw on">{reason ?? "No price bars are loaded for this security."}</EmptyState> : (
          <>
            {!ids ? <div className="mb-2 text-[12px] text-muted">Tick an indicator above to draw it on the chart.</div> : null}
            <IndicatorChart t={p.t} close={p.c} indT={s?.t ?? []} series={ids ? (s?.series ?? []) : []} slots={slots} tf={tf}
              label={`${tf === "D" ? "Daily" : tf === "W" ? "Weekly" : "Monthly"} close of ${id} with my indicators`} />
            <div className="mt-2 text-[11px] text-faint">
              {p.meta.note ?? "Prices are adjusted for splits and bonuses."} Indicators are calculated by Market Lens on these bars (formulas in the Formula catalogue). Charting library: TradingView Lightweight Charts.
            </div>
          </>
        )}
    </Card>
  );
}

export function MyIndicators({ id }: { id: string | undefined }) {
  const q = useQuery({ queryKey: ["technicals", "indicators"], queryFn: () => api<IndicatorList>("/api/technicals/indicators") });
  const [draft, setDraft] = useState<Draft | null>(null);
  const [hidden, setHidden] = useLocalState<number[]>("ml.technicals.hidden", []);
  if (q.isLoading) return <Card><SkeletonRows rows={4} /></Card>;
  if (q.error) return <Card><ErrorState error={q.error} retry={() => q.refetch()} /></Card>;
  const list = q.data!;
  const full = list.indicators.length >= list.max;
  return (
    <div className="space-y-3">
      <Card title="My indicators" bodyClassName="p-0"
        right={<span className="flex items-center gap-2">
          <span>{list.indicators.length} of {list.max}</span>
          <Button size="sm" variant="primary" disabled={full || draft !== null} title={full ? `You can keep up to ${list.max}. Delete one first.` : "Add an indicator"}
            onClick={() => setDraft(blankDraft(list.types[0]))}><Plus />Add indicator</Button>
        </span>}>
        {list.indicators.length === 0 && draft === null ? (
          <EmptyState title="No indicators yet">
            Save your own settings of a moving average, Bollinger Bands, Supertrend, VWAP, RSI, ATR or ADX, then draw them on any stock below.
          </EmptyState>
        ) : (
          <ul aria-label="Saved indicators">
            {list.indicators.map((i) => (
              <IndicatorRow key={i.id} item={i} shown={!hidden.includes(i.id)}
                onToggle={(on) => setHidden(on ? hidden.filter((x) => x !== i.id) : [...hidden, i.id])}
                onEdit={() => setDraft({ id: i.id, name: i.name, type: i.type, params: Object.fromEntries(Object.entries(i.params).map(([k, v]) => [k, String(v)])) })} />
            ))}
          </ul>
        )}
        {draft ? <Editor list={list} draft={draft} setDraft={setDraft} onDone={() => setDraft(null)} /> : null}
      </Card>
      {!id ? (
        <Card><EmptyState title="Choose a stock to draw them on">Use the search box at the top of this page.</EmptyState></Card>
      ) : list.indicators.length === 0 ? null : (
        <ChartPanel id={id} list={list} hidden={hidden} />
      )}
    </div>
  );
}
