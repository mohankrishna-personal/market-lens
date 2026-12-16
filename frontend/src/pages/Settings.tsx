import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, Check, Plus, RotateCcw, Save, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Card, ErrorState, PageHeader } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Select } from "@/components/ui/select";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { api, del, post, put, qs } from "@/lib/api";
import { fmtCount, fmtCrore, fmtNumber, isNum } from "@/lib/format";
import { useMeta, useWatchlists } from "@/lib/hooks";
import { isNative, native } from "@/lib/native";
import { useSettings } from "@/lib/settings";
import type { ScoreWeights, ScoreWeightsPayload, SearchResult, Settings } from "@/lib/types";
import { cn } from "@/lib/utils";
import { BackupCard, TaxRatesCard } from "./settings/BackupTax";
import { AiStatusCard } from "@/pages/documents/shared";
import { ExcelTemplatesCard } from "@/pages/settings/ExcelTemplates";
import { PhoneAccessCard } from "@/pages/settings/PhoneAccess";

const ACCENTS: { value: Settings["accent"]; label: string; light: string; dark: string }[] = [
  { value: "indigo", label: "Indigo", light: "#4252d6", dark: "#8793f6" },
  { value: "teal", label: "Teal", light: "#0b7d73", dark: "#35c4b6" },
  { value: "blue", label: "Blue", light: "#1c6dcf", dark: "#62a8f5" },
  { value: "violet", label: "Violet", light: "#6a4ce2", dark: "#a696f2" },
  { value: "amber", label: "Amber", light: "#9a5b00", dark: "#e2a640" },
];


function Row({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 py-2.5">
      <div className="min-w-0">
        <div className="text-[13px] font-medium text-ink">{title}</div>
        {hint ? <div className="mt-0.5 max-w-[560px] text-[12px] leading-snug text-muted">{hint}</div> : null}
      </div>
      <div className="shrink-0">{children}</div>
    </div>
  );
}

function Brands() {
  const qc = useQueryClient();
  const brands = useQuery({ queryKey: ["brands"], queryFn: () => api<{ brands: { brand: string; isin: string; symbol: string | null; name: string | null }[] }>("/api/brands") });
  const [brand, setBrand] = useState("");
  const [search, setSearch] = useState("");
  const [pick, setPick] = useState<{ isin: string; label: string } | null>(null);
  const found = useQuery({ queryKey: ["brand-search", search], queryFn: () => api<SearchResult>(`/api/search${qs({ q: search })}`), enabled: search.trim().length > 1 && !pick });
  const add = useMutation({
    mutationFn: () => post("/api/brands", { brand: brand.trim(), isin: pick!.isin }),
    onSuccess: () => {
      setBrand(""); setSearch(""); setPick(null);
      qc.invalidateQueries({ queryKey: ["brands"] });
    },
  });
  const remove = useMutation({
    mutationFn: (b: { brand: string; isin: string }) => api(`/api/brands${qs(b)}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["brands"] }),
  });
  return (
    <Card title="Brands" right={<span>Search finds a company by its brand names (for example Dove → Hindustan Unilever).</span>}>
      <div className="flex flex-wrap items-start gap-2">
        <Input value={brand} onChange={(e) => setBrand(e.target.value)} placeholder="Brand name" className="w-44" />
        <div className="relative w-72">
          <Input
            value={pick ? pick.label : search}
            onChange={(e) => { setPick(null); setSearch(e.target.value); }}
            placeholder="Company (name or symbol)"
          />
          {!pick && search.trim().length > 1 && found.data?.securities.length ? (
            <div className="absolute z-10 mt-1 max-h-48 w-full overflow-auto rounded-md border border-line-strong bg-surface shadow-pop">
              {found.data.securities.slice(0, 8).map((s) => (
                <button key={s.isin} type="button" className="flex w-full gap-2 px-2.5 py-1.5 text-left text-[12.5px] hover:bg-surface-2"
                  onClick={() => setPick({ isin: s.isin, label: `${s.symbol} · ${s.name}` })}>
                  <span className="w-24 shrink-0 font-semibold">{s.symbol}</span><span className="truncate text-muted">{s.name}</span>
                </button>
              ))}
            </div>
          ) : null}
        </div>
        <Button variant="primary" size="md" disabled={!brand.trim() || !pick || add.isPending} onClick={() => add.mutate()}><Plus /> Add</Button>
      </div>
      <div className="mt-3 flex max-h-56 flex-wrap gap-1.5 overflow-auto">
        {(brands.data?.brands ?? []).map((b) => (
          <span key={`${b.brand}-${b.isin}`} className="group inline-flex items-center gap-1.5 rounded-md border border-line bg-surface-2 py-0.5 pl-2 pr-1 text-[12px]">
            <span className="font-medium text-ink">{b.brand}</span>
            <span className="text-faint">→ {b.symbol ?? b.isin}</span>
            <button type="button" aria-label={`Remove ${b.brand}`} className="rounded p-0.5 text-faint hover:bg-surface-3 hover:text-down" onClick={() => remove.mutate({ brand: b.brand, isin: b.isin })}>
              <Trash2 className="size-3" />
            </button>
          </span>
        ))}
        {brands.data && !brands.data.brands.length ? <span className="text-[12px] text-muted">No brands yet.</span> : null}
      </div>
    </Card>
  );
}

type WeightDraft = { pillars: Record<string, Record<string, string>>; composite: Record<string, string> };
type WeightsReply = { weights: ScoreWeights; rescored?: number };

function toDraft(w: ScoreWeights): WeightDraft {
  const text = (o: Record<string, number>) => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, String(v)]));
  return { pillars: Object.fromEntries(Object.entries(w.pillars).map(([k, v]) => [k, text(v)])), composite: text(w.composite) };
}

/** A weight is any number from 0 up; anything else (blank, negative, not a number) is refused. */
function parseWeight(text: string | undefined): number | null {
  const t = (text ?? "").trim();
  if (t === "") return null;
  const v = Number(t);
  return Number.isFinite(v) && v >= 0 ? v : null;
}

function WeightField({ id, label, value, fallback, onChange }: {
  id: string; label: string; value: string; fallback: number | undefined; onChange: (v: string) => void;
}) {
  const bad = parseWeight(value) === null;
  const changed = !bad && fallback !== undefined && parseWeight(value) !== fallback;
  return (
    <span className="inline-flex shrink-0 items-center gap-2">
      {bad ? <span className="text-[11px] text-down" role="alert">Enter 0 or more</span> : changed ? <span className="text-[11px] text-faint">default {fallback}</span> : null}
      <Input id={id} type="number" min={0} step="any" inputMode="decimal" aria-label={label} aria-invalid={bad} value={value}
        onChange={(e) => onChange(e.target.value)} className={cn("num h-7 w-20 text-right", bad && "border-down")} />
    </span>
  );
}

/** Weights behind the scorecard and the composite score. Saving recalculates every company's scores. */
export function ScoreWeightsCard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["score-weights"], queryFn: () => api<ScoreWeightsPayload>("/api/scores/weights") });
  const [draft, setDraft] = useState<WeightDraft | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const weights = q.data?.weights;
  useEffect(() => {
    if (weights) setDraft(toDraft(weights));
  }, [weights]);

  const finish = (r: WeightsReply, what: string) => {
    qc.setQueryData<ScoreWeightsPayload>(["score-weights"], (old) => (old ? { ...old, weights: r.weights } : old));
    setDraft(toDraft(r.weights));
    setDone(`${what}${isNum(r.rescored) ? ` Scores recalculated for ${fmtNumber(r.rescored, 0)} ${r.rescored === 1 ? "company" : "companies"}.` : ""}`);
    // Every score on screen was worked out with the old weights.
    qc.invalidateQueries({ predicate: (query) => ["company", "scorecard", "pros-cons", "peers", "sectors", "sector", "watchlist-table", "screen"].includes(String(query.queryKey[0])) });
  };
  const save = useMutation({
    mutationFn: (body: ScoreWeights) => put<WeightsReply>("/api/scores/weights", body),
    onSuccess: (r) => finish(r, "Weights saved."),
  });
  const reset = useMutation({
    mutationFn: () => del<WeightsReply>("/api/scores/weights"),
    onSuccess: (r) => finish(r, "Weights reset to the defaults."),
  });

  const d = q.data;
  if (q.isLoading) return <Card title="Score weights"><SkeletonRows rows={6} className="p-0" /></Card>;
  if (q.error) return <Card title="Score weights"><ErrorState className="py-6" error={q.error} retry={() => q.refetch()} /></Card>;
  if (!d || !draft || !d.pillars || !d.weights) return null;

  // The body to send: every weight as a number, or null while any field is not a valid weight.
  const parsed: ScoreWeights = { pillars: {}, composite: {} };
  let valid = true;
  for (const p of d.pillars) {
    parsed.pillars[p.key] = {};
    for (const i of p.inputs) {
      const v = parseWeight(draft.pillars[p.key]?.[i.key]);
      if (v === null) valid = false;
      else parsed.pillars[p.key][i.key] = v;
    }
  }
  for (const g of d.composite) {
    const v = parseWeight(draft.composite[g.key]);
    if (v === null) valid = false;
    else parsed.composite[g.key] = v;
  }
  const same = (a: ScoreWeights, b: ScoreWeights) =>
    d.pillars.every((p) => p.inputs.every((i) => a.pillars[p.key]?.[i.key] === b.pillars[p.key]?.[i.key])) &&
    d.composite.every((g) => a.composite[g.key] === b.composite[g.key]);
  const dirty = !valid || !same(parsed, d.weights);
  const atDefaults = same(d.weights, d.defaults);
  const busy = save.isPending || reset.isPending;
  const titles = Object.fromEntries(d.pillars.map((p) => [p.key, p.title]));
  const edit = (next: WeightDraft) => {
    setDraft(next);
    setDone(null);
  };
  const failure = (save.error ?? reset.error) as Error | null;

  return (
    <Card title="Score weights" right={<span>Used by the scorecard, the composite score and the screener's score fields.</span>}>
      <p className="max-w-[760px] text-[12px] leading-relaxed text-muted">
        Weights are relative within a pillar: an input with weight 2 counts twice as much as one with weight 1, and 0 leaves it out.
        The three composite weights work the same way across durability, valuation and momentum.
      </p>

      <fieldset className="mt-3 rounded-lg border border-line p-3">
        <legend className="px-1 text-[12px] font-semibold text-ink">Composite score</legend>
        <div className="grid gap-x-6 gap-y-2 md:grid-cols-3">
          {d.composite.map((g) => (
            <div key={g.key} className="flex items-center justify-between gap-3">
              <label htmlFor={`w-composite-${g.key}`} className="min-w-0">
                <span className="block text-[12.5px] font-medium text-ink">{g.title}</span>
                <span className="block text-[11px] leading-snug text-faint">
                  from {g.from.map((k) => (k === "rs_rank" ? "relative strength rank" : (titles[k] ?? k))).join(", ")}
                </span>
              </label>
              <WeightField id={`w-composite-${g.key}`} label={`Composite: ${g.title} weight`} value={draft.composite[g.key] ?? ""}
                fallback={d.defaults.composite[g.key]} onChange={(v) => edit({ ...draft, composite: { ...draft.composite, [g.key]: v } })} />
            </div>
          ))}
        </div>
      </fieldset>

      <div className="mt-3 grid gap-3 md:grid-cols-2">
        {d.pillars.map((p) => (
          <fieldset key={p.key} className="rounded-lg border border-line p-3">
            <legend className="px-1 text-[12px] font-semibold text-ink">{p.title}</legend>
            <p className="mb-1.5 text-[11.5px] leading-snug text-muted">{p.what}</p>
            <div className="divide-y divide-line/70">
              {p.inputs.map((i) => (
                <div key={i.key} className="flex items-center justify-between gap-3 py-1.5">
                  <label htmlFor={`w-${p.key}-${i.key}`} className="min-w-0 text-[12.5px] text-ink">
                    {i.name}
                    {i.applies_to !== "all" ? (
                      <Badge tone="outline" className="ml-1.5 align-middle">{i.applies_to === "lenders" ? "lenders only" : "non-lenders only"}</Badge>
                    ) : null}
                    <span className="ml-1.5 text-[11px] text-faint">{i.higher_is_better ? "higher is better" : "lower is better"}</span>
                  </label>
                  <WeightField id={`w-${p.key}-${i.key}`} label={`${p.title}: ${i.name} weight`} value={draft.pillars[p.key]?.[i.key] ?? ""}
                    fallback={d.defaults.pillars[p.key]?.[i.key]}
                    onChange={(v) => edit({ ...draft, pillars: { ...draft.pillars, [p.key]: { ...draft.pillars[p.key], [i.key]: v } } })} />
                </div>
              ))}
            </div>
          </fieldset>
        ))}
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button variant="primary" size="md" disabled={!valid || !dirty || busy} onClick={() => save.mutate(parsed)}>
          <Save /> {save.isPending ? "Saving and recalculating…" : "Save"}
        </Button>
        <Button size="md" disabled={busy || (atDefaults && !dirty)} title={atDefaults && !dirty ? "The weights are already the defaults" : "Put every weight back to its default and recalculate"}
          onClick={() => reset.mutate()}>
          <RotateCcw /> {reset.isPending ? "Resetting…" : "Reset to defaults"}
        </Button>
        {!valid ? <span className="text-[12px] text-down">Every weight must be a number, 0 or more.</span> : null}
        {failure ? <span className="text-[12px] text-down" role="alert">Could not save: {failure.message}</span> : null}
        {done && !failure ? <span className="inline-flex items-center gap-1 text-[12px] text-muted" role="status"><Check className="size-3.5 text-up" /> {done}</span> : null}
      </div>
    </Card>
  );
}

export function SettingsPage() {
  const { settings, update } = useSettings();
  const lists = useWatchlists();
  const meta = useMeta();
  const [notified, setNotified] = useState<string | null>(null);
  const dark = document.documentElement.classList.contains("dark");

  return (
    <div className="mx-auto max-w-[980px] space-y-3 p-4">
      <PageHeader title="Settings" subtitle="Saved on this Mac and applied immediately." />

      <Card title="Appearance">
        <div className="divide-y divide-line">
          <Row title="Theme" hint="System follows your Mac's light or dark appearance.">
            <Segmented size="md" label="Theme" value={settings.theme} onChange={(v) => update({ theme: v })}
              options={[{ value: "light", label: "Light" }, { value: "dark", label: "Dark" }, { value: "system", label: "System" }]} />
          </Row>
          <Row title="Accent colour">
            <div className="flex gap-1.5" role="radiogroup" aria-label="Accent colour">
              {ACCENTS.map((a) => (
                <button key={a.value} type="button" role="radio" aria-checked={settings.accent === a.value} title={a.label} onClick={() => update({ accent: a.value })}
                  className={cn("flex size-7 items-center justify-center rounded-full border-2", settings.accent === a.value ? "border-ink" : "border-transparent")}>
                  <span className="flex size-5 items-center justify-center rounded-full" style={{ background: dark ? a.dark : a.light }}>
                    {settings.accent === a.value ? <Check className="size-3 text-white" /> : null}
                  </span>
                </button>
              ))}
            </div>
          </Row>
          <Row title="Colour-blind-safe up and down colours" hint="Uses blue for gains and orange for losses instead of green and red. Direction is always also shown with an arrow and a sign.">
            <div className="flex items-center gap-3">
              <span className="num text-[12.5px]"><span className="text-up">▲ +1.25%</span> <span className="ml-2 text-down">▼ −0.80%</span></span>
              <Switch checked={settings.colorblind} onCheckedChange={(v) => update({ colorblind: v })} label="Colour-blind-safe colours" />
            </div>
          </Row>
          <Row title="Number format" hint="Indian grouping with lakh and crore, or international grouping with millions and billions.">
            <div className="flex items-center gap-3">
              <span className="num text-[12px] text-muted">{fmtNumber(12345678, 0)} · {fmtCrore(245310.5)} · {fmtCount(8438357)}</span>
              <Segmented size="md" label="Number format" value={settings.number_format} onChange={(v) => update({ number_format: v })}
                options={[{ value: "indian", label: "Lakh / crore" }, { value: "international", label: "Million / billion" }]} />
            </div>
          </Row>
        </div>
      </Card>

      <Card title="Data">
        <div className="divide-y divide-line">
          <Row title="Preferred statements" hint="Consolidated is used when a company has it; standalone is the fallback and is always marked with an (S) badge.">
            <Segmented size="md" label="Preferred statements" value={settings.default_basis} onChange={(v) => update({ default_basis: v })}
              options={[{ value: "C", label: "Consolidated" }, { value: "S", label: "Standalone" }]} />
          </Row>
          <Row title="Menu-bar watchlist" hint="The Mac menu-bar item shows the Nifty 50 and the first 15 companies of this list.">
            <Select value={settings.menubar_watchlist ?? ""} onChange={(e) => { update({ menubar_watchlist: e.target.value ? Number(e.target.value) : null }); native.refreshMenuBar(); }}>
              <option value="">First watchlist</option>
              {(lists.data?.watchlists ?? []).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
            </Select>
          </Row>
          <Row title="Alert notifications" hint="Show fired alerts as Mac notifications (each alert can also be set to the app only). Turned off, alerts still collect in the Alerts inbox.">
            <Switch checked={settings.alert_notifications} onCheckedChange={(v) => { update({ alert_notifications: v }); native.refreshMenuBar(); }} label="Alert notifications" />
          </Row>
          <Row title="Market Mood in the menu bar" hint="Adds the gauge's latest reading to the menu-bar item's menu.">
            <Switch checked={settings.menubar_mood} onCheckedChange={(v) => { update({ menubar_mood: v }); native.refreshMenuBar(); }} label="Market Mood in the menu bar" />
          </Row>
          <Row title="Market data" hint={meta.data?.freshness_note}>
            <Badge tone="info">End of day</Badge>
          </Row>
          <Row title="Consensus estimates" hint={meta.data?.estimates_note}>
            <Badge tone="neutral">Off</Badge>
          </Row>
          <Row title="Mac notifications" hint={isNative() ? "Send a test notification to check that macOS allows them." : "Available when running as the Mac app."}>
            <div className="flex items-center gap-2">
              {notified ? <span className="text-[11.5px] text-muted">{notified}</span> : null}
              <Button
                disabled={!isNative()}
                onClick={async () => {
                  const r = await native.notify("Market Lens", "Notifications are working.");
                  setNotified(r.ok ? `Sent via ${String(r.result?.via ?? "macOS")}` : (r.error ?? "Could not send"));
                }}
              >
                <Bell /> Send a test
              </Button>
            </div>
          </Row>
        </div>
      </Card>

      <Brands />

      <ScoreWeightsCard />

      <TaxRatesCard />

      <PhoneAccessCard />

      <Card title="AI assistant" right={<span>Runs on this Mac with Ollama; used by Documents & AI and the Screener's plain-English box</span>}>
        <AiStatusCard />
        <div className="mt-3 border-t border-line pt-2.5 text-[12px] text-muted">
          The assistant answers only from your documents and the app's own figures, cites a source for every statement, and a check in code withholds any
          statement with a figure that is not in its source. Earlier answers are kept on this Mac (the last 200) and can be cleared on the assistant page.
          No cloud model is offered: one would send your documents' text off this Mac and needs a paid account you would choose.
        </div>
      </Card>

      <ExcelTemplatesCard />

      <BackupCard />

      <Card title="Elsewhere in the app">
        <div className="divide-y divide-line">
          <Row title="PEAD score weights" hint="On PEAD Research → Scanner (weights and the starting preset)."><Badge tone="neutral">PEAD Research</Badge></Row>
          <Row title="Transaction costs for backtests" hint="Brokerage, STT, stamp duty, exchange and SEBI fees, GST and DP charges, editable on the Backtests page."><Badge tone="neutral">Backtests</Badge></Row>
        </div>
      </Card>

    </div>
  );
}
