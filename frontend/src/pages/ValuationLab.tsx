import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { ArrowUpRight, Info, Scale } from "lucide-react";
import { useCallback, useState } from "react";
import { BasisBadge } from "@/components/Num";
import { Card, EmptyState, ErrorState, PageHeader } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton, SkeletonRows } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { DASH, fmtDate, isNum } from "@/lib/format";
import { useSettings } from "@/lib/settings";
import type { SecurityHit, ValuationSnapshot, ValuationSummary } from "@/lib/types";
import { cn } from "@/lib/utils";
import { CompanyPicker } from "./valuation/CompanyPicker";
import { DcfPanel } from "./valuation/DcfPanel";
import { HistoryPeers } from "./valuation/HistoryPeers";
import { formFromParams, type ModelForm, ModelPanel, MODELS, startingForm } from "./valuation/ModelPanel";
import { asDcfInputs, type DcfForm, formFromInputs, isDcf, methodLabel, pctText, rupees, type Saveable } from "./valuation/shared";
import { AllSnapshots, CompanySnapshots } from "./valuation/Snapshots";

const BASIS_NAME: Record<string, string> = { C: "Consolidated", S: "Standalone" };
const STATUS_NOTE: Record<string, string> = {
  reported: "As reported in the company's filings.", adjusted: "Restated from the reported figures.",
  estimated: "An input was approximated.", imported: "Imported from a file you supplied.", demo: "Demonstration data, not real.",
};

function useOpenCompany() {
  const navigate = useNavigate();
  return useCallback((hit: SecurityHit) => void navigate({ to: "/valuation", search: { id: hit.isin } }), [navigate]);
}

/** Tabs for the methods the API offers for this company ("reverse" is shown inside the DCF, not as its own tab). */
function MethodSwitch({ methods, value, onChange }: { methods: string[]; value: string; onChange: (m: string) => void }) {
  return (
    <div role="radiogroup" aria-label="Valuation method" className="flex flex-wrap gap-1 rounded-lg border border-line-strong bg-surface-2 p-1">
      {methods.map((m) => (
        <button
          key={m}
          type="button"
          role="radio"
          aria-checked={m === value}
          onClick={() => onChange(m)}
          className={cn(
            "h-7 rounded-md px-2.5 text-[12.5px] font-medium transition-colors",
            m === value ? "bg-surface text-ink shadow-sm" : "text-muted hover:text-ink",
          )}
        >
          {methodLabel(m)}
        </button>
      ))}
    </div>
  );
}

function CompanyStrip({ s }: { s: ValuationSummary }) {
  return (
    <section className="rounded-xl border border-line bg-surface px-3.5 py-3" aria-label="Company and data used">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-[16px] font-semibold tracking-tight text-ink">{s.name}</h2>
            <span className="num rounded bg-surface-3 px-1.5 py-0.5 text-[11px] font-semibold text-muted">{s.symbol}</span>
            {s.financial_kind ? <Badge tone="accent">{s.financial_kind === "nbfc" ? "NBFC" : s.financial_kind.charAt(0).toUpperCase() + s.financial_kind.slice(1)}</Badge> : null}
            {s.status === "demo" ? <Badge tone="down">DEMO DATA</Badge> : null}
          </div>
          <dl className="mt-1.5 flex flex-wrap gap-x-5 gap-y-1 text-[12px]">
            <div className="flex items-baseline gap-1.5">
              <dt className="text-muted">Price, last close</dt>
              <dd className="num font-semibold text-ink">{isNum(s.price) ? rupees(s.price) : <span className="dash" title="No price is loaded for this company">{DASH}</span>}</dd>
            </div>
            <div className="flex items-baseline gap-1.5">
              <dt className="text-muted">Data as of</dt>
              <dd className="num text-ink">{fmtDate(s.data_as_of)}</dd>
            </div>
            <div className="flex items-center gap-1.5">
              <dt className="text-muted">Statements</dt>
              <dd className="flex items-center gap-1 text-ink"><BasisBadge basis={s.basis} /> {BASIS_NAME[s.basis] ?? s.basis}</dd>
            </div>
            <div className="flex items-baseline gap-1.5">
              <dt className="text-muted">Source</dt>
              <dd className="text-ink">{s.source ?? <span className="dash" title="The statement source was not recorded">{DASH}</span>}</dd>
            </div>
            <div className="flex items-baseline gap-1.5">
              <dt className="text-muted">Status</dt>
              <dd className="text-ink" title={STATUS_NOTE[s.status]}>{s.status}</dd>
            </div>
          </dl>
        </div>
        <Button asChild size="sm" variant="outline">
          <Link to="/company/$id" params={{ id: s.isin }}>Company page <ArrowUpRight /></Link>
        </Button>
      </div>
      <p className="mt-2.5 flex items-start gap-1.5 border-t border-line pt-2 text-[12px] leading-snug text-muted" role="note">
        <Info className="mt-px size-3.5 shrink-0 text-faint" /> <span>{s.disclaimer}</span>
      </p>
    </section>
  );
}

function Lab({ id, summary }: { id: string; summary: ValuationSummary }) {
  const methods = summary.methods.filter((m) => (isDcf(m) ? summary.prefill !== null : Boolean(MODELS[m])));
  const [method, setMethod] = useState<string>(methods[0] ?? "");
  const [dcfForm, setDcfForm] = useState<DcfForm | null>(() => (summary.prefill ? formFromInputs(summary.prefill.inputs) : null));
  const [modelForms, setModelForms] = useState<Record<string, ModelForm>>({});
  const [current, setCurrent] = useState<Saveable | null>(null);
  const modelForm = modelForms[method] ?? startingForm(method, summary);
  // The two DCF models discount at different rates (WACC, cost of equity). Switching between them swaps
  // the starting rate, but only while the field still holds the other model's untouched starting value.
  const switchMethod = (next: string) => {
    const rates = summary.prefill?.starting_rates;
    if (rates && dcfForm && isDcf(method) && isDcf(next) && method !== next && dcfForm.discount_rate === pctText(rates[method])) {
      setDcfForm({ ...dcfForm, discount_rate: pctText(rates[next]) });
    }
    setMethod(next);
  };

  /** Put a saved valuation back into the form. Returns a message when it cannot be loaded. */
  const load = (s: ValuationSnapshot): string | null => {
    if (!methods.includes(s.method)) return `${methodLabel(s.method)} is not offered for this company, so this one cannot be loaded.`;
    if (isDcf(s.method)) {
      const inputs = asDcfInputs(s.inputs);
      if (!inputs) return "The saved assumptions are incomplete and could not be loaded.";
      setDcfForm(formFromInputs(inputs));
    } else setModelForms((f) => ({ ...f, [s.method]: formFromParams(s.method, s.inputs) }));
    setMethod(s.method);
    return null;
  };

  return (
    <>
      {summary.dcf_note ? (
        <div className="flex items-start gap-2 rounded-xl border border-accent/40 bg-accent-soft px-3.5 py-3 text-[12.5px] leading-snug text-ink" role="note">
          <Info className="mt-px size-4 shrink-0 text-accent" />
          <span><span className="font-semibold">Why there is no DCF here. </span>{summary.dcf_note}</span>
        </div>
      ) : null}

      {methods.length ? (
        <>
          <MethodSwitch methods={methods} value={method} onChange={switchMethod} />
          {isDcf(method) && dcfForm ? (
            <DcfPanel id={id} summary={summary} method={method} form={dcfForm} onForm={setDcfForm} onCurrent={setCurrent} />
          ) : (
            <ModelPanel
              key={method}
              id={id}
              summary={summary}
              method={method}
              form={modelForm}
              onForm={(f) => setModelForms((all) => ({ ...all, [method]: f }))}
              onCurrent={setCurrent}
            />
          )}
        </>
      ) : (
        <div className="rounded-xl border border-line bg-surface">
          <EmptyState title="No valuation method applies">None of the Lab's models can be run for this company with the statements loaded.</EmptyState>
        </div>
      )}

      <CompanySnapshots isin={summary.isin} current={current} onLoad={load} />
      <HistoryPeers summary={summary} />
    </>
  );
}

function CompanyView({ id }: { id: string }) {
  const open = useOpenCompany();
  const q = useQuery({
    queryKey: ["valuation", id],
    queryFn: () => api<ValuationSummary>(`/api/company/${encodeURIComponent(id)}/valuation`),
  });
  const s = q.data;
  return (
    <div className="space-y-3 p-4">
      <PageHeader
        title="Valuation Lab"
        subtitle="Estimates from assumptions you can see and change. Nothing here is a forecast or a recommendation."
        right={
          <>
            <CompanyPicker onPick={open} placeholder="Switch company: name, symbol or ISIN" />
            <Button asChild size="md" variant="outline"><Link to="/valuation" search={{}}>All saved valuations</Link></Button>
          </>
        }
      />
      {q.isLoading ? (
        <>
          <Skeleton className="h-[92px] rounded-xl" />
          <div className="rounded-xl border border-line bg-surface"><SkeletonRows rows={10} /></div>
        </>
      ) : q.isError ? (
        <div className="rounded-xl border border-line bg-surface">
          <ErrorState error={q.error} retry={() => q.refetch()} />
          <p className="pb-6 text-center text-[12px] text-muted">
            Looking for “{id}”? <Link to="/valuation" search={{}} className="text-accent hover:underline">Choose another company</Link>.
          </p>
        </div>
      ) : s && !s.available ? (
        <div className="rounded-xl border border-line bg-surface">
          <EmptyState
            icon={<Scale className="size-5" />}
            title="This company cannot be valued yet"
            action={<Button asChild><Link to="/data">Open Data Management</Link></Button>}
          >
            {s.reason ?? "No statements are loaded for this company yet."}
          </EmptyState>
        </div>
      ) : s ? (
        <>
          <CompanyStrip s={s} />
          <Lab key={s.isin} id={s.isin} summary={s} />
        </>
      ) : null}
    </div>
  );
}

function Landing() {
  const open = useOpenCompany();
  return (
    <div className="space-y-3 p-4">
      <PageHeader
        title="Valuation Lab"
        subtitle="Work out what a business might be worth from assumptions you can see and change. Every result is an estimate, shown with the data date it rests on."
      />
      <Card title="Choose a company">
        <div className="flex flex-wrap items-center gap-3">
          <CompanyPicker onPick={open} autoFocus />
          <span className="text-[12px] text-muted">Search by name, symbol or ISIN. ↑ ↓ to move, Enter to open.</span>
        </div>
        <ul className="mt-3 grid grid-cols-1 gap-x-6 gap-y-1 text-[12px] leading-snug text-muted md:grid-cols-2">
          <li><span className="font-medium text-ink">DCF (FCFF and FCFE)</span> with growth stages, scenarios, a sensitivity table and a reverse DCF.</li>
          <li><span className="font-medium text-ink">Simpler models</span>: EPS and exit multiple, book value, dividend discount and the Graham number.</li>
          <li><span className="font-medium text-ink">Banks, NBFCs and insurers</span> are valued on book value and returns, not on free cash flow.</li>
          <li><span className="font-medium text-ink">History and peers</span>: where today's multiples sit against the company's own past and its industry.</li>
        </ul>
      </Card>
      <AllSnapshots />
    </div>
  );
}

/** /valuation lists saved valuations and a company picker; /valuation?id=RELIANCE opens the Lab for that company. */
export function ValuationLab() {
  useSettings();
  const search = useSearch({ strict: false }) as { id?: string };
  const id = search.id?.trim();
  return id ? <CompanyView key={id} id={id} /> : <Landing />;
}
