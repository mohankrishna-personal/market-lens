import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { GripVertical, LayoutGrid, Plus, RefreshCw, Save, Trash2, X } from "lucide-react";
import { Component, type ComponentType, type DragEvent, type ReactNode, useEffect, useMemo, useState } from "react";
import { Card, FreshnessChip, PageHeader } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { del, post, put } from "@/lib/api";
import { api } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import { useLocalState, useWatchlists } from "@/lib/hooks";
import type { Workspace, WorkspaceItem } from "@/lib/types";
import { cn } from "@/lib/utils";
import { ConfirmDialog } from "@/pages/screener/shared";
import {
  AnnouncementsWidget, BreadthWidget, CalendarWidget, DealsWidget, DeliveryWidget, FeedsWidget, FlowsWidget, IndicesWidget, InsiderWidget,
  IposWidget, McapWidget, MoversWidget, ParticipantsWidget, SurveillanceWidget, TrackersWidget, type WidgetProps,
} from "./MarketWidgets";
import { MoodHistoryWidget, MoodWidget, useMood } from "./MoodWidgets";

type Size = WorkspaceItem["size"];

interface WidgetDef {
  title: string;
  description: string;
  size: Size;
  Component: ComponentType<WidgetProps>;
  focus?: boolean;            // follows the page's watchlist focus
}

export const WIDGETS: Record<string, WidgetDef> = {
  mood: { title: "Market Mood", description: "The 0-100 gauge and its seven readings", size: "l", Component: MoodWidget },
  mood_history: { title: "Market Mood history", description: "The gauge over time", size: "l", Component: MoodHistoryWidget },
  flows: { title: "FII / DII cash flows", description: "Institutional buying and selling, Rs crore", size: "m", Component: FlowsWidget },
  participants: { title: "F&O positioning", description: "Participant-wise open interest in index and stock derivatives", size: "l", Component: ParticipantsWidget },
  breadth: { title: "Breadth", description: "Advances, declines, moving averages, new highs and lows", size: "m", Component: BreadthWidget },
  delivery: { title: "Delivery", description: "Market delivery % and delivery shockers", size: "m", Component: DeliveryWidget },
  surveillance: { title: "ASM / GSM lists", description: "Stocks under exchange surveillance", size: "m", Component: SurveillanceWidget, focus: true },
  deals: { title: "Bulk, block and short deals", description: "Large deals as published by NSE", size: "l", Component: DealsWidget, focus: true },
  insider: { title: "Insider and takeover disclosures", description: "PIT and SAST filings", size: "m", Component: InsiderWidget, focus: true },
  ipos: { title: "IPO calendar", description: "Open, upcoming and recent issues", size: "m", Component: IposWidget },
  calendar: { title: "Calendar", description: "Results, corporate actions, IPO dates and holidays", size: "m", Component: CalendarWidget, focus: true },
  announcements: { title: "Key announcements", description: "Today's results, outcomes, ratings and more", size: "m", Component: AnnouncementsWidget, focus: true },
  indices: { title: "Indices", description: "Headline and sector index returns", size: "m", Component: IndicesWidget },
  movers: { title: "Movers", description: "Top gainers, losers and volume", size: "s", Component: MoversWidget },
  mcap: { title: "Market-cap distribution", description: "Large, mid and small caps today", size: "m", Component: McapWidget },
  trackers: { title: "Trackers", description: "Macro, commodity and production series", size: "m", Component: TrackersWidget },
  feeds: { title: "Data sources", description: "Which Market Pulse sources answered", size: "s", Component: FeedsWidget },
};

export const DEFAULT_LAYOUT: WorkspaceItem[] = [
  { id: "w1", widget: "mood", size: "l", config: {} },
  { id: "w2", widget: "mood_history", size: "l", config: {} },
  { id: "w3", widget: "flows", size: "m", config: {} },
  { id: "w4", widget: "breadth", size: "m", config: {} },
  { id: "w5", widget: "delivery", size: "m", config: {} },
  { id: "w6", widget: "participants", size: "l", config: {} },
  { id: "w7", widget: "calendar", size: "l", config: {} },
  { id: "w8", widget: "surveillance", size: "m", config: {} },
  { id: "w9", widget: "ipos", size: "m", config: {} },
  { id: "w10", widget: "announcements", size: "m", config: {} },
  { id: "w11", widget: "deals", size: "l", config: {} },
  { id: "w12", widget: "insider", size: "l", config: {} },
  { id: "w13", widget: "trackers", size: "m", config: {} },
  { id: "w14", widget: "mcap", size: "m", config: {} },
  { id: "w15", widget: "feeds", size: "m", config: {} },
];

const SPAN: Record<Size, string> = {
  s: "col-span-12 md:col-span-6 2xl:col-span-3",
  m: "col-span-12 md:col-span-6 2xl:col-span-4",
  l: "col-span-12 2xl:col-span-6",
  xl: "col-span-12",
};
const SIZE_LABEL: Record<Size, string> = { s: "Small", m: "Medium", l: "Wide", xl: "Full width" };

/** One widget failing must never blank the whole page: it says what went wrong in its own card. */
class WidgetBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  render() {
    if (this.state.error) {
      return <div className="py-4 text-center text-[12px] text-muted">This widget could not be shown ({this.state.error.message}). The others are unaffected.</div>;
    }
    return this.props.children;
  }
}

function newId(): string {
  return `w${Date.now().toString(36)}${Math.floor(Math.random() * 1e4).toString(36)}`;
}

function NameDialog({ open, onOpenChange, initial, title, onSave }: {
  open: boolean; onOpenChange: (v: boolean) => void; initial: string; title: string; onSave: (name: string) => void;
}) {
  const [name, setName] = useState(initial);
  useEffect(() => setName(initial), [initial, open]);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={title} description="A workspace keeps which widgets you see, their order and their size.">
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (name.trim()) onSave(name.trim()); }}>
          <Input autoFocus value={name} maxLength={60} onChange={(e) => setName(e.target.value)} placeholder="e.g. Morning check" aria-label="Workspace name" />
          <div className="flex justify-end gap-2">
            <Button type="button" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="submit" variant="primary" disabled={!name.trim()}>Save</Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function MarketPulse() {
  const qc = useQueryClient();
  const lists = useWatchlists();
  const mood = useMood(20);
  const saved = useQuery({ queryKey: ["workspaces"], queryFn: () => api<{ workspaces: Workspace[] }>("/api/workspaces") });
  const [selected, setSelected] = useLocalState<string>("ml.pulse.workspace", "default");
  const [focus, setFocus] = useLocalState<number | null>("ml.pulse.focus", null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<WorkspaceItem[] | null>(null);
  const [dragId, setDragId] = useState<string | null>(null);
  const [naming, setNaming] = useState<null | "new" | "rename">(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const current = saved.data?.workspaces.find((w) => String(w.id) === selected) ?? null;
  const layout: WorkspaceItem[] = useMemo(() => draft ?? current?.layout ?? DEFAULT_LAYOUT, [draft, current]);
  const dirty = draft !== null;
  const focusList = lists.data?.watchlists.find((w) => w.id === focus) ?? null;

  useEffect(() => {
    if (saved.data && selected !== "default" && !current) setSelected("default");
  }, [saved.data, selected, current, setSelected]);

  const refresh = useMutation({
    mutationFn: () => post<{ status: string }>("/api/pulse/refresh"),
    onSuccess: () => setTimeout(() => qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith("pulse") }), 4000),
  });
  const create = useMutation({
    mutationFn: (name: string) => post<Workspace>("/api/workspaces", { name, layout }),
    onSuccess: (w) => { setSelected(String(w.id)); setDraft(null); setNaming(null); setEditing(false); qc.invalidateQueries({ queryKey: ["workspaces"] }); },
    onError: (e: Error) => setError(e.message),
  });
  const update = useMutation({
    mutationFn: ({ name, items }: { name: string; items: WorkspaceItem[] }) => put<Workspace>(`/api/workspaces/${current!.id}`, { name, layout: items }),
    onSuccess: () => { setDraft(null); setNaming(null); setEditing(false); qc.invalidateQueries({ queryKey: ["workspaces"] }); },
    onError: (e: Error) => setError(e.message),
  });
  const remove = useMutation({
    mutationFn: () => del(`/api/workspaces/${current!.id}`),
    onSuccess: () => { setSelected("default"); setDraft(null); setConfirmDelete(false); qc.invalidateQueries({ queryKey: ["workspaces"] }); },
  });

  const edit = (fn: (items: WorkspaceItem[]) => WorkspaceItem[]) => setDraft(fn([...layout]));
  const onDrop = (target: string) => (e: DragEvent) => {
    e.preventDefault();
    if (!dragId || dragId === target) return;
    edit((items) => {
      const from = items.findIndex((i) => i.id === dragId);
      const to = items.findIndex((i) => i.id === target);
      const [moved] = items.splice(from, 1);
      items.splice(to, 0, moved);
      return items;
    });
    setDragId(null);
  };
  const missing = Object.keys(WIDGETS).filter((k) => !layout.some((i) => i.widget === k));

  return (
    <div className="space-y-3 p-4">
      <PageHeader
        title="Market Pulse"
        subtitle={
          <span className="flex flex-wrap items-center gap-2">
            {mood.data?.as_of ? <FreshnessChip label="end-of-day" date={fmtDate(mood.data.as_of)} /> : null}
            Mood, flows, breadth, surveillance, deals and calendars from official end-of-day reports. Nothing here is live.
          </span>
        }
        right={
          <>
            <Select aria-label="Focus" value={focus ?? ""} onChange={(e) => setFocus(e.target.value ? Number(e.target.value) : null)} className="h-7 text-[12px]">
              <option value="">Whole market</option>
              {lists.data?.watchlists.map((w) => <option key={w.id} value={w.id}>Watchlist: {w.name}</option>)}
            </Select>
            <Select aria-label="Workspace" value={selected} onChange={(e) => { setSelected(e.target.value); setDraft(null); setEditing(false); }} className="h-7 text-[12px]">
              <option value="default">Standard layout</option>
              {saved.data?.workspaces.map((w) => <option key={w.id} value={String(w.id)}>{w.name}</option>)}
            </Select>
            <Button variant={editing ? "soft" : "outline"} onClick={() => { setEditing(!editing); if (editing) setDraft(null); }}>
              <LayoutGrid /> {editing ? "Stop editing" : "Edit layout"}
            </Button>
            <Button onClick={() => refresh.mutate()} disabled={refresh.isPending} title="Fetch today's reports from NSE now (about a minute), then rebuild breadth and mood">
              <RefreshCw className={cn(refresh.isPending && "animate-spin")} /> Refresh data
            </Button>
          </>
        }
      />

      {editing ? (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-dashed border-line-strong bg-surface px-3 py-2 text-[12px]">
          <span className="text-muted">Drag a widget by its handle to move it; choose its size or remove it from its header.</span>
          <span className="flex-1" />
          <DropdownMenu>
            <DropdownMenuTrigger asChild><Button disabled={!missing.length}><Plus /> Add widget</Button></DropdownMenuTrigger>
            <DropdownMenuContent>
              <DropdownMenuLabel>Widgets not on this workspace</DropdownMenuLabel>
              {missing.map((k) => (
                <DropdownMenuItem key={k} onSelect={() => edit((items) => [...items, { id: newId(), widget: k, size: WIDGETS[k].size, config: {} }])}>
                  <div><div className="text-ink">{WIDGETS[k].title}</div><div className="text-[11px] text-muted">{WIDGETS[k].description}</div></div>
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
          {current ? (
            <>
              <Button variant="primary" disabled={!dirty || update.isPending} onClick={() => update.mutate({ name: current.name, items: layout })}><Save /> Save</Button>
              <Button onClick={() => setNaming("rename")}>Rename</Button>
              <Button onClick={() => setNaming("new")}>Save as new…</Button>
              <Button variant="danger" onClick={() => setConfirmDelete(true)}><Trash2 /> Delete</Button>
            </>
          ) : (
            <Button variant="primary" onClick={() => setNaming("new")}><Save /> Save as workspace…</Button>
          )}
          {dirty ? <Button variant="ghost" onClick={() => setDraft(null)}>Discard changes</Button> : null}
          {error ? <span className="w-full text-down">{error}</span> : null}
        </div>
      ) : null}

      {focusList ? <div className="text-[12px] text-muted">Surveillance, deals, insider trades, calendar and announcements are filtered to <b className="text-ink">{focusList.name}</b>.</div> : null}

      <div className="grid grid-cols-12 gap-3">
        {layout.map((item) => {
          const def = WIDGETS[item.widget];
          if (!def) return null;
          const C = def.Component;
          return (
            <div key={item.id} className={cn(SPAN[item.size] ?? SPAN.m, dragId === item.id && "opacity-50")}
              onDragOver={editing ? (e) => e.preventDefault() : undefined} onDrop={editing ? onDrop(item.id) : undefined}>
              <Card
                className="h-full"
                title={
                  <span className="flex items-center gap-1.5">
                    {editing ? (
                      <span draggable onDragStart={() => setDragId(item.id)} onDragEnd={() => setDragId(null)} className="cursor-grab text-faint" aria-label={`Move ${def.title}`}>
                        <GripVertical className="size-3.5" />
                      </span>
                    ) : null}
                    {def.title}
                    {def.focus && focusList ? <span className="font-normal text-faint">· {focusList.name}</span> : null}
                  </span>
                }
                right={editing ? (
                  <span className="flex items-center gap-1">
                    <Select aria-label={`Size of ${def.title}`} value={item.size} className="h-6 text-[11px]"
                      onChange={(e) => edit((items) => items.map((i) => (i.id === item.id ? { ...i, size: e.target.value as Size } : i)))}>
                      {(Object.keys(SIZE_LABEL) as Size[]).map((s) => <option key={s} value={s}>{SIZE_LABEL[s]}</option>)}
                    </Select>
                    <Button variant="ghost" size="icon" aria-label={`Remove ${def.title}`} onClick={() => edit((items) => items.filter((i) => i.id !== item.id))}><X /></Button>
                  </span>
                ) : undefined}
              >
                <WidgetBoundary><C watchlist={def.focus ? focus : null} /></WidgetBoundary>
              </Card>
            </div>
          );
        })}
      </div>
      <div className="pb-2 text-[11px] text-faint">
        Sources: NSE participant-wise open interest, F&O and equity bhavcopies, FII/DII report, surveillance lists, large deals, PIT and SAST
        disclosures, public issues and holiday calendar; MoSPI for industrial production. For education and research only. Not investment advice.
      </div>

      <NameDialog open={naming !== null} onOpenChange={(v) => !v && setNaming(null)} initial={naming === "rename" ? current?.name ?? "" : ""}
        title={naming === "rename" ? "Rename workspace" : "Save workspace"}
        onSave={(name) => (naming === "rename" && current ? update.mutate({ name, items: layout }) : create.mutate(name))} />
      <ConfirmDialog open={confirmDelete} onOpenChange={setConfirmDelete} title={`Delete “${current?.name}”?`} confirmLabel="Delete workspace"
        onConfirm={() => remove.mutate()} busy={remove.isPending}>
        The layout is removed; no data is deleted. The standard layout stays available.
      </ConfirmDialog>
    </div>
  );
}
