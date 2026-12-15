import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { Bell, BellOff, CheckCheck, Pencil, Play, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Card, EmptyState, ErrorState, PageHeader } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Tip } from "@/components/ui/tooltip";
import { api, del, post, put } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { isNative } from "@/lib/native";
import type { AlertEvent, AlertItem } from "@/lib/types";
import { cn } from "@/lib/utils";
import { ConfirmDialog } from "@/pages/screener/shared";
import { AlertDialog } from "./AlertDialog";

function evidenceText(ev: Record<string, unknown>): string {
  return Object.entries(ev)
    .filter(([, v]) => v !== null && v !== undefined && v !== "" && typeof v !== "object")
    .map(([k, v]) => `${k.replace(/_/g, " ")}: ${typeof v === "number" ? Number(v.toFixed(4)) : String(v)}`)
    .join(" · ");
}

function Inbox() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [unreadOnly, setUnreadOnly] = useState<"all" | "unread">("all");
  const q = useQuery({
    queryKey: ["alert-events", unreadOnly], refetchInterval: 60_000,
    queryFn: () => api<{ events: AlertEvent[]; unread: number }>(`/api/alerts/events?limit=300${unreadOnly === "unread" ? "&unread=true" : ""}`),
  });
  const read = useMutation({
    mutationFn: (ids?: number[]) => post<{ unread: number }>("/api/alerts/events/read", { ids }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["alert-events"] }),
  });
  if (q.isLoading) return <SkeletonRows rows={8} />;
  if (q.isError) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const ev = q.data!.events;
  return (
    <Card title={`Fired alerts${q.data!.unread ? ` · ${q.data!.unread} new` : ""}`} bodyClassName="p-0"
      right={<>
        <Segmented label="Show" value={unreadOnly} onChange={setUnreadOnly} options={[{ value: "all", label: "All" }, { value: "unread", label: "New" }]} />
        <Button onClick={() => read.mutate(undefined)} disabled={!q.data!.unread}><CheckCheck /> Mark all read</Button>
      </>}>
      {ev.length ? (
        <ul>
          {ev.map((e) => (
            <li key={e.id} className={cn("flex items-start gap-3 border-t border-line/70 px-3.5 py-2 first:border-t-0", !e.read_at && "bg-accent-soft/40")}>
              <span className={cn("mt-1.5 size-2 shrink-0 rounded-full", e.read_at ? "bg-transparent" : "bg-accent")} aria-label={e.read_at ? "read" : "new"} />
              <button type="button" className="min-w-0 flex-1 text-left" onClick={() => { if (!e.read_at) read.mutate([e.id]); if (e.link) navigate({ to: e.link as never }); }}>
                <div className="text-[13px] font-medium text-ink">{e.title}</div>
                <div className="text-[12px] text-muted">{e.body}</div>
                <Tip content={evidenceText(e.evidence) || "No figures attached."}>
                  <div className="mt-0.5 truncate text-[11px] text-faint">
                    {e.alert_name}{e.data_date ? ` · data of ${e.data_date}` : ""}{e.notify ? (e.notified_at ? " · notified" : " · notification pending") : " · in the app only"}
                  </div>
                </Tip>
              </button>
              <span className="shrink-0 text-[11px] text-faint">{fmtDateTime(e.fired_at)}</span>
            </li>
          ))}
        </ul>
      ) : <EmptyState title={unreadOnly === "unread" ? "No new alerts" : "Nothing has fired yet"}>Alerts are checked after each evening update, and straight away when you create one.</EmptyState>}
    </Card>
  );
}

function Rules({ onEdit }: { onEdit: (a: AlertItem) => void }) {
  const qc = useQueryClient();
  const [deleting, setDeleting] = useState<AlertItem | null>(null);
  const q = useQuery({ queryKey: ["alerts"], queryFn: () => api<{ alerts: AlertItem[]; checked_at: string | null }>("/api/alerts") });
  const toggle = useMutation({
    mutationFn: ({ a, patch }: { a: AlertItem; patch: Partial<AlertItem> }) => put<AlertItem>(`/api/alerts/${a.id}`, patch),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["alerts"] }),
  });
  const remove = useMutation({
    mutationFn: (id: number) => del(`/api/alerts/${id}`),
    onSuccess: () => { setDeleting(null); qc.invalidateQueries({ queryKey: ["alerts"] }); },
  });
  if (q.isLoading) return <SkeletonRows rows={6} />;
  if (q.isError) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const rows = q.data!.alerts;
  return (
    <Card title={`Alert rules (${rows.length})`} bodyClassName="p-0">
      {rows.length ? (
        <table className="w-full text-[12.5px]">
          <thead>
            <tr className="text-[10.5px] uppercase tracking-wide text-faint">
              <th className="px-3.5 py-1.5 text-left font-semibold">Rule</th>
              <th className="px-2 py-1.5 text-left font-semibold">Kind</th>
              <th className="px-2 py-1.5 text-right font-semibold">Fired</th>
              <th className="px-2 py-1.5 text-center font-semibold">On</th>
              <th className="px-2 py-1.5 text-center font-semibold">Notify</th>
              <th className="px-3.5 py-1.5" />
            </tr>
          </thead>
          <tbody>
            {rows.map((a) => (
              <tr key={a.id} className={cn("border-t border-line/70", !a.enabled && "opacity-60")}>
                <td className="max-w-0 px-3.5 py-1.5">
                  <div className="truncate font-medium text-ink">{a.name}</div>
                  <div className="truncate text-[11px] text-faint">
                    {a.summary}
                    {a.watching !== undefined && a.watching !== null ? ` · watching ${a.watching} matches` : ""}
                    {a.last_checked_at ? ` · checked ${fmtDateTime(a.last_checked_at)}` : " · not checked yet"}
                  </div>
                  {a.last_error ? <div className="text-[11px] text-down">Last check failed: {a.last_error}</div> : null}
                </td>
                <td className="px-2 py-1.5"><Badge tone="neutral">{a.group}</Badge></td>
                <td className="num px-2 py-1.5 text-right">{a.fired}{a.last_fired ? <div className="text-[10.5px] text-faint">{fmtDateTime(a.last_fired).replace(/ \d{4},/, ",")}</div> : null}</td>
                <td className="px-2 py-1.5 text-center"><Switch checked={a.enabled} label={`${a.name} on`} onCheckedChange={(v) => toggle.mutate({ a, patch: { enabled: v } })} /></td>
                <td className="px-2 py-1.5 text-center"><Switch checked={a.notify} label={`${a.name} notifications`} onCheckedChange={(v) => toggle.mutate({ a, patch: { notify: v } })} /></td>
                <td className="whitespace-nowrap px-3.5 py-1.5 text-right">
                  <Button variant="ghost" size="icon" aria-label={`Edit ${a.name}`} onClick={() => onEdit(a)}><Pencil /></Button>
                  <Button variant="ghost" size="icon" aria-label={`Delete ${a.name}`} onClick={() => setDeleting(a)}><Trash2 /></Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : <EmptyState title="No alerts yet">Create one here, or from a company page with its Alert button. Examples: price above a level, a 50-day average cross, a new bulk deal, promoter pledge rising, a new match in a saved screen, Market Mood entering Extreme Fear.</EmptyState>}
      <ConfirmDialog open={deleting !== null} onOpenChange={(v) => !v && setDeleting(null)} title={`Delete “${deleting?.name}”?`} confirmLabel="Delete alert"
        onConfirm={() => deleting && remove.mutate(deleting.id)} busy={remove.isPending}>
        Alerts it already fired stay in the inbox.
      </ConfirmDialog>
    </Card>
  );
}

export function Alerts() {
  const qc = useQueryClient();
  const [tab, setTab] = useState<"inbox" | "rules">("inbox");
  const [dialog, setDialog] = useState<{ open: boolean; editing: AlertItem | null }>({ open: false, editing: null });
  const meta = useQuery({ queryKey: ["alerts"], queryFn: () => api<{ alerts: AlertItem[]; checked_at: string | null; notifications: boolean }>("/api/alerts") });
  const [notice, setNotice] = useState<string | null>(null);
  const check = useMutation({
    mutationFn: () => post("/api/alerts/check"),
    onSuccess: () => { setNotice("Checking all alerts against the latest data…"); setTimeout(() => { qc.invalidateQueries({ queryKey: ["alert-events"] }); qc.invalidateQueries({ queryKey: ["alerts"] }); setNotice(null); }, 4000); },
  });
  const test = useMutation({
    mutationFn: () => post<{ note: string }>("/api/alerts/test-notification"),
    onSuccess: (r) => { setNotice(r.note); qc.invalidateQueries({ queryKey: ["alert-events"] }); },
  });
  const notifOn = meta.data?.notifications ?? true;
  return (
    <div className="space-y-3 p-4">
      <PageHeader
        title="Alerts"
        subtitle={<>Checked on end-of-day data after the evening update{meta.data?.checked_at ? `; last checked ${fmtDateTime(meta.data.checked_at)}` : ""}.
          {" "}{isNative() ? (notifOn ? "Mac notifications are on." : "Mac notifications are off in Settings.") : "In a browser, alerts appear here only; the Mac app also shows notifications."}</>}
        right={<>
          <Segmented label="View" value={tab} onChange={setTab} options={[{ value: "inbox", label: "Inbox" }, { value: "rules", label: "Rules" }]} />
          <Button onClick={() => test.mutate()} title="Queue a harmless test notification">{notifOn ? <Bell /> : <BellOff />} Test notification</Button>
          <Button onClick={() => check.mutate()} disabled={check.isPending}><Play /> Check now</Button>
          <Button variant="primary" onClick={() => setDialog({ open: true, editing: null })}><Plus /> New alert</Button>
        </>}
      />
      {notice ? <div className="rounded-md bg-info-soft px-3 py-1.5 text-[12px] text-ink">{notice}</div> : null}
      {tab === "inbox" ? <Inbox /> : <Rules onEdit={(a) => setDialog({ open: true, editing: a })} />}
      <div className="text-[11px] text-faint">
        Rules on results, ownership and growth start watching from the next result after you create them; price and technical rules look at the latest
        session; event rules count items published after the rule was created. Alerts are research prompts, never trade instructions.
      </div>
      <AlertDialog open={dialog.open} editing={dialog.editing} onOpenChange={(v) => setDialog({ open: v, editing: v ? dialog.editing : null })} />
    </div>
  );
}
