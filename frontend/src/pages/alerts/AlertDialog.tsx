import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { api, post, put } from "@/lib/api";
import { useWatchlists } from "@/lib/hooks";
import type { AlertItem, AlertRule } from "@/lib/types";

export function useAlertRules(enabled = true) {
  return useQuery({ queryKey: ["alert-rules"], enabled, staleTime: 300_000,
    queryFn: () => api<{ rules: AlertRule[]; groups: string[]; notifications: boolean; checked_at: string | null }>("/api/alerts/rules") });
}

const SCOPE_LABEL = { stock: "One stock", watchlist: "A watchlist", screen: "A saved screen", market: "The market" } as const;

/** Create or edit an alert. `stock` pre-fills a single-stock alert (from a company page). */
export function AlertDialog({ open, onOpenChange, editing, stock }: {
  open: boolean; onOpenChange: (v: boolean) => void; editing?: AlertItem | null; stock?: { isin: string; symbol: string | null } | null;
}) {
  const qc = useQueryClient();
  const rules = useAlertRules(open);
  const lists = useWatchlists();
  const screens = useQuery({ queryKey: ["screens"], queryFn: () => api<{ screens: { id: number; name: string }[] }>("/api/screens"), enabled: open });
  const [kind, setKind] = useState("price_cross");
  const [scope, setScope] = useState<AlertItem["scope"]>("stock");
  const [target, setTarget] = useState("");
  const [params, setParams] = useState<Record<string, string>>({});
  const [name, setName] = useState("");
  const [notify, setNotify] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const rule = useMemo(() => rules.data?.rules?.find((r) => r.key === kind), [rules.data, kind]);

  useEffect(() => {
    if (!open) return;
    setError(null);
    if (editing) {
      setKind(editing.kind);
      setScope(editing.scope);
      setTarget(editing.scope === "stock" ? editing.target ?? "" : editing.target ?? "");
      setParams(Object.fromEntries(Object.entries(editing.params).map(([k, v]) => [k, String(v)])));
      setName(editing.name);
      setNotify(editing.notify);
    } else {
      setKind("price_cross");
      setScope("stock");
      setTarget(stock?.symbol ?? stock?.isin ?? "");
      setParams({});
      setName("");
      setNotify(true);
    }
  }, [open, editing, stock]);

  // Keep the scope valid for the chosen rule, and fill parameter defaults.
  useEffect(() => {
    if (!rule) return;
    if (!rule.scopes.includes(scope)) setScope(rule.scopes[0]);
    setParams((p) => {
      const next: Record<string, string> = {};
      for (const prm of rule.params) next[prm.name] = p[prm.name] ?? (prm.default === null || prm.default === undefined ? "" : String(prm.default));
      return next;
    });
  }, [rule, scope]);

  const save = useMutation({
    mutationFn: () => {
      const body = {
        kind, scope, name: name.trim() || undefined, notify,
        target: scope === "market" ? null : target,
        params: Object.fromEntries((rule?.params ?? []).map((p) => [p.name, p.kind === "number" ? (params[p.name] === "" ? null : Number(params[p.name])) : params[p.name]])),
      };
      return editing ? put<AlertItem>(`/api/alerts/${editing.id}`, body) : post<AlertItem>("/api/alerts", body);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["alerts"] });
      setTimeout(() => qc.invalidateQueries({ queryKey: ["alert-events"] }), 2500);
      onOpenChange(false);
    },
    onError: (e: Error) => setError(e.message),
  });

  const groups = rules.data?.groups ?? [];
  const allRules = rules.data?.rules ?? [];
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={editing ? "Edit alert" : "New alert"}
        description="Alerts are checked on end-of-day data after the evening update. Each fires once when its condition becomes true, or once per new item.">
        <form className="space-y-3 text-[12.5px]" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
          <label className="block space-y-1">
            <span className="text-muted">Watch for</span>
            <Select value={kind} onChange={(e) => setKind(e.target.value)} className="w-full" aria-label="Alert rule">
              {groups.map((g) => (
                <optgroup key={g} label={g}>
                  {allRules.filter((r) => r.group === g).map((r) => <option key={r.key} value={r.key}>{r.label}</option>)}
                </optgroup>
              ))}
            </Select>
            {rule ? <span className="block text-[11.5px] text-faint">{rule.description} Source: {rule.source}.</span> : null}
          </label>

          {rule && rule.scopes.length > 1 ? (
            <label className="block space-y-1">
              <span className="text-muted">For</span>
              <Select value={scope} onChange={(e) => { setScope(e.target.value as AlertItem["scope"]); setTarget(""); }} className="w-full" aria-label="Scope">
                {rule.scopes.map((s) => <option key={s} value={s}>{SCOPE_LABEL[s]}</option>)}
              </Select>
            </label>
          ) : null}
          {scope === "stock" ? (
            <label className="block space-y-1">
              <span className="text-muted">Stock (NSE symbol, BSE code or ISIN)</span>
              <Input value={target} onChange={(e) => setTarget(e.target.value)} placeholder="e.g. RELIANCE" aria-label="Stock" />
            </label>
          ) : scope === "watchlist" ? (
            <label className="block space-y-1">
              <span className="text-muted">Watchlist</span>
              <Select value={target} onChange={(e) => setTarget(e.target.value)} className="w-full" aria-label="Watchlist">
                <option value="">Choose…</option>
                {lists.data?.watchlists.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
              </Select>
            </label>
          ) : scope === "screen" ? (
            <label className="block space-y-1">
              <span className="text-muted">Saved screen</span>
              <Select value={target} onChange={(e) => setTarget(e.target.value)} className="w-full" aria-label="Saved screen">
                <option value="">Choose…</option>
                {screens.data?.screens.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </Select>
              {screens.data && !screens.data.screens.length ? <span className="block text-[11.5px] text-faint">No saved screens yet: save one on the Screener page.</span> : null}
            </label>
          ) : null}

          {rule?.params.length ? (
            <div className="grid grid-cols-2 gap-2">
              {rule.params.map((p) => (
                <label key={p.name} className="block space-y-1">
                  <span className="text-muted">{p.label}{p.unit ? ` (${p.unit})` : ""}</span>
                  {p.kind === "select" ? (
                    <Select value={params[p.name] ?? ""} onChange={(e) => setParams({ ...params, [p.name]: e.target.value })} className="w-full" aria-label={p.label}>
                      {p.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                    </Select>
                  ) : (
                    <Input type="number" step="any" value={params[p.name] ?? ""} onChange={(e) => setParams({ ...params, [p.name]: e.target.value })}
                      min={p.min ?? undefined} max={p.max ?? undefined} aria-label={p.label} />
                  )}
                </label>
              ))}
            </div>
          ) : null}

          <label className="block space-y-1">
            <span className="text-muted">Name (optional)</span>
            <Input value={name} maxLength={160} onChange={(e) => setName(e.target.value)} placeholder="Described automatically if left blank" aria-label="Alert name" />
          </label>
          <label className="flex items-center gap-2">
            <Switch checked={notify} onCheckedChange={setNotify} label="Mac notification" />
            <span>Also show a Mac notification (otherwise in the app only)</span>
          </label>
          {error ? <div className="rounded-md bg-down-soft px-2.5 py-1.5 text-down">{error}</div> : null}
          <div className="flex justify-end gap-2">
            <Button type="button" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="submit" variant="primary" disabled={save.isPending}>{editing ? "Save alert" : "Create alert"}</Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
