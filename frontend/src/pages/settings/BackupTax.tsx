import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArchiveRestore, Check, DatabaseBackup, RotateCcw, Save } from "lucide-react";
import { useEffect, useState } from "react";
import { Card, ErrorState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api, del, download, put } from "@/lib/api";
import { fmtDate, fmtDateTime, fmtNumber } from "@/lib/format";
import type { BackupManifest, TaxRules } from "@/lib/types";
import { PersonalExportDialog } from "@/pages/portfolio/shared";

const COUNT_LABELS: Record<string, string> = {
  watchlists: "watchlists", watchlist_items: "watchlist rows", portfolios: "portfolios", portfolio_txns: "transactions",
  journal_entries: "journal entries", journal_screenshots: "screenshots", master_tracker: "Master Tracker ideas", notes: "notes",
  saved_screens: "saved screens", alerts: "alerts", workspaces: "workspaces", valuation_snapshots: "saved valuations",
  strategies: "backtest strategies", backtest_runs: "backtest runs", custom_kpis: "KPI rows", custom_ratios: "custom ratios",
  brands: "brands", settings: "settings", imported_fundamentals: "imported statement figures", imported_tracker_points: "imported tracker points",
};

function Counts({ counts }: { counts: Record<string, number> }) {
  const items = Object.entries(counts).filter(([k, v]) => v > 0 && COUNT_LABELS[k]);
  return <span>{items.length ? items.map(([k, v]) => `${fmtNumber(v, 0)} ${COUNT_LABELS[k]}`).join(" · ") : "nothing yet"}</span>;
}

export function BackupCard() {
  const qc = useQueryClient();
  const [warn, setWarn] = useState(false);
  const [busy, setBusy] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [manifest, setManifest] = useState<BackupManifest | null>(null);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const safety = useQuery({ queryKey: ["backup-safety"], queryFn: () => api<{ backups: { name: string; size: number; modified: string }[] }>("/api/backup/safety") });
  const inspect = useMutation({
    mutationFn: (f: File) => { const form = new FormData(); form.append("file", f); return api<BackupManifest>("/api/backup/inspect", { method: "POST", body: form }); },
    onSuccess: (m) => { setManifest(m); setMessage(null); },
    onError: (e) => { setFile(null); setMessage({ ok: false, text: e instanceof Error ? e.message : "This file cannot be restored." }); },
  });
  const restore = useMutation({
    mutationFn: () => { const form = new FormData(); form.append("file", file as File); form.append("confirm", "replace"); return api<{ safety_backup: string; counts: Record<string, number> }>("/api/backup/restore", { method: "POST", body: form }); },
    onSuccess: (r) => {
      setManifest(null);
      setFile(null);
      setMessage({ ok: true, text: `Restored. Your data before the restore was saved as ${r.safety_backup.split("/").pop()} in the backups folder.` });
      void qc.invalidateQueries();
    },
    onError: (e) => setMessage({ ok: false, text: e instanceof Error ? e.message : "The restore did not complete. Nothing was changed." }),
  });
  return (
    <Card title="Backup and restore" right={<span>One file with everything that is yours</span>}>
      <div className="space-y-3 text-[12.5px]">
        <p className="leading-relaxed text-muted">
          The backup holds your watchlists, portfolios and transactions, journal (with screenshots), Master Tracker, notes, saved screens, alerts,
          workspaces, valuations, backtest strategies, settings, and the statements and tracker series you imported yourself. Exchange data is
          not included: it is public and the app downloads it again.
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="primary" disabled={busy} onClick={() => setWarn(true)}><DatabaseBackup /> Back up now</Button>
          <label className="inline-flex h-7 cursor-pointer items-center gap-1.5 rounded-md border border-line-strong bg-surface px-2.5 text-[12px] text-ink hover:bg-surface-2">
            <ArchiveRestore className="size-3.5" /> Restore from a file…
            <input type="file" accept=".zip,application/zip" className="sr-only" aria-label="Backup file to restore"
              onChange={(e) => { const f = e.target.files?.[0] ?? null; setFile(f); if (f) inspect.mutate(f); e.target.value = ""; }} />
          </label>
        </div>
        {message ? <div className={message.ok ? "rounded-md bg-up-soft px-2.5 py-1.5 text-ink" : "rounded-md bg-down-soft px-2.5 py-1.5 text-down"} role="status">{message.text}</div> : null}
        {safety.data?.backups.length ? (
          <div className="text-[11.5px] text-faint">Safety copies made before a restore (in the app's backups folder): {safety.data.backups.slice(0, 3).map((b) => `${b.name} (${fmtDateTime(b.modified)})`).join(", ")}</div>
        ) : null}
      </div>
      <PersonalExportDialog open={warn} onOpenChange={setWarn} what="The backup file" busy={busy}
        onConfirm={async () => {
          setWarn(false);
          setBusy(true);
          try {
            const stamp = new Date().toISOString().slice(0, 16).replace(/[:T]/g, "-");
            const ok = await download("/api/backup", `market-lens-backup_${stamp}.mlbackup.zip`);
            setMessage(ok ? { ok: true, text: "Backup saved." } : null);
          } catch (e) {
            setMessage({ ok: false, text: e instanceof Error ? e.message : "The backup could not be made." });
          } finally {
            setBusy(false);
          }
        }} />
      <Dialog open={Boolean(manifest)} onOpenChange={(v) => { if (!v) { setManifest(null); setFile(null); } }}>
        <DialogContent title="Replace your data with this backup?">
          {manifest ? (
            <div className="space-y-3 text-[12.5px] leading-relaxed text-muted">
              <p>Made on {fmtDateTime(manifest.created_at)} by Market Lens {manifest.app_version}. It holds <Counts counts={manifest.counts} />.</p>
              <p>Everything listed above replaces what is in the app now. Before anything changes, a safety copy of your current data is saved in the backups folder, so this can be undone.</p>
              <div className="flex justify-end gap-2">
                <Button onClick={() => { setManifest(null); setFile(null); }}>Cancel</Button>
                <Button variant="danger" disabled={restore.isPending} onClick={() => restore.mutate()}>{restore.isPending ? "Restoring…" : "Replace and restore"}</Button>
              </div>
            </div>
          ) : null}
        </DialogContent>
      </Dialog>
    </Card>
  );
}

export function TaxRatesCard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["tax-rules"], queryFn: () => api<TaxRules>("/api/portfolio/tax-rules") });
  const [draft, setDraft] = useState<TaxRules | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { if (q.data) setDraft(q.data); }, [q.data]);
  const save = useMutation({
    mutationFn: (r: TaxRules) => put<TaxRules>("/api/portfolio/tax-rules", r),
    onSuccess: (r) => { setDraft(r); setError(null); qc.setQueryData(["tax-rules"], r); void qc.invalidateQueries({ queryKey: ["portfolio"] }); },
    onError: (e) => setError(e instanceof Error ? e.message : "Could not save."),
  });
  const reset = useMutation({ mutationFn: () => del<TaxRules>("/api/portfolio/tax-rules"), onSuccess: (r) => { setDraft(r); qc.setQueryData(["tax-rules"], r); void qc.invalidateQueries({ queryKey: ["portfolio"] }); } });
  if (q.isLoading || !draft) return <Card title="Capital-gains rates"><SkeletonRows rows={4} /></Card>;
  if (q.isError) return <Card title="Capital-gains rates"><ErrorState error={q.error} retry={() => q.refetch()} /></Card>;
  const setP = (i: number, k: "stcg_rate" | "ltcg_rate" | "ltcg_exemption", v: string) =>
    setDraft({ ...draft, confirmed: false, periods: draft.periods.map((p, j) => (j === i ? { ...p, [k]: Number(v) } : p)) });
  return (
    <Card title="Capital-gains rates" right={draft.confirmed ? <Badge tone="up"><Check className="size-3" /> Confirmed by you</Badge> : <Badge tone="warn">Please confirm</Badge>}>
      <div className="space-y-3 text-[12.5px]">
        <p className="leading-relaxed text-muted">
          Used by the Capital gains tab of each portfolio, for listed shares and equity funds. The defaults follow the latest Budget: from 23 Jul 2024
          short-term gains at 20% and long-term gains at 12.5% above ₹1.25 lakh a year (unchanged by the Budgets of February 2025 and 2026). Check them
          against the current rules and confirm. Estimates only: not tax advice.
        </p>
        <table className="w-full text-[12.5px]">
          <thead className="text-left text-[11px] uppercase tracking-wide text-muted">
            <tr><th className="py-1">Sales made</th><th className="py-1 text-right">Short-term %</th><th className="py-1 text-right">Long-term %</th><th className="py-1 text-right">Yearly exemption ₹</th></tr>
          </thead>
          <tbody>
            {draft.periods.map((p, i) => (
              <tr key={i} className="border-t border-line/70">
                <td className="py-1 pr-2 text-ink">{p.from ? fmtDate(p.from) : "Before"} {p.to ? `to ${fmtDate(p.to)}` : "onwards"}<div className="text-[11px] text-faint">{p.label}</div></td>
                {(["stcg_rate", "ltcg_rate", "ltcg_exemption"] as const).map((k) => (
                  <td key={k} className="py-1 pl-2 text-right">
                    <Input inputMode="decimal" value={String(p[k])} onChange={(e) => setP(i, k, e.target.value)} className="ml-auto h-7 w-[110px] text-right" aria-label={`${k} for period ${i + 1}`} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-muted">Health and education cess %
            <Input inputMode="decimal" value={String(draft.cess_pct)} onChange={(e) => setDraft({ ...draft, confirmed: false, cess_pct: Number(e.target.value) })} className="h-7 w-[80px] text-right" aria-label="Cess percent" />
          </label>
          <span className="text-[11.5px] text-faint">Long term: held more than 12 months. Grandfathering at the 31 Jan 2018 price applies to older shares.</span>
        </div>
        {error ? <div className="rounded-md bg-down-soft px-2.5 py-1.5 text-down" role="alert">{error}</div> : null}
        <div className="flex flex-wrap justify-end gap-2">
          <Button onClick={() => reset.mutate()} disabled={reset.isPending}><RotateCcw /> Defaults</Button>
          <Button onClick={() => save.mutate({ ...draft, confirmed: false })} disabled={save.isPending}><Save /> Save</Button>
          <Button variant="primary" onClick={() => save.mutate({ ...draft, confirmed: true })} disabled={save.isPending}><Check /> These rates are right</Button>
        </div>
      </div>
    </Card>
  );
}
