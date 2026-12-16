import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Fragment } from "react";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api } from "@/lib/api";
import { DASH, fmtDate, fmtNumber, fmtPct, isNum } from "@/lib/format";
import type { DiagnosticsPayload } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Stat } from "./shared";

function Bars({ items, empty }: { items: { name: string; weight: number }[]; empty?: string }) {
  if (!items.length) return <div className="text-[12px] text-muted">{empty ?? "Nothing to show."}</div>;
  const max = Math.max(...items.map((i) => i.weight), 1);
  return (
    <ul className="space-y-1">
      {items.map((i) => (
        <li key={i.name} className="grid grid-cols-[150px_1fr_56px] items-center gap-2 text-[12px]">
          <span className={cn("truncate", i.name === "Unclassified" ? "text-faint" : "text-ink")} title={i.name}>{i.name}</span>
          <span className="h-2.5 rounded-sm bg-surface-3"><span className="block h-full rounded-sm" style={{ width: `${(i.weight / max) * 100}%`, background: "var(--s1)" }} /></span>
          <span className="num text-right text-muted">{fmtPct(i.weight, 1)}</span>
        </li>
      ))}
    </ul>
  );
}

const PART_LABELS: Record<string, string> = { stocks: "Number of holdings", sectors: "Spread across sectors", correlation: "Low correlation", size: "Spread across sizes" };

export function DiagnosticsTab({ pid }: { pid: number }) {
  const q = useQuery({ queryKey: ["portfolio", pid, "diagnostics"], queryFn: () => api<DiagnosticsPayload>(`/api/portfolios/${pid}/diagnostics`) });
  if (q.isLoading) return <SkeletonRows rows={10} />;
  if (q.isError) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const d = q.data!;
  if (d.empty) return <EmptyState title="Nothing to diagnose yet">{d.reason}</EmptyState>;
  const div = d.diversification;
  const box = d.style_box;
  const maxBox = Math.max(...Object.values(box), 1);
  const n50 = d.pe.benchmarks["Nifty 50"];
  const n500 = d.pe.benchmarks["Nifty 500"];
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <Stat label="Diversification score" tip="Our own 1-100 score: holdings (35%), sectors (30%), correlation of daily returns (20%), company sizes (15%). Hover the parts below for each."
          hint={div.left_out?.length ? `Left out: ${div.left_out.map((k) => PART_LABELS[k]).join(", ")}` : undefined}>
          {isNum(div.score) ? `${div.score} / 100` : DASH}
        </Stat>
        <Stat label="Portfolio P/E" tip="Sum of holding values / sum of each holding's share of TTM net profit (losses included)."
          hint={isNum(d.pe.coverage) ? `${fmtPct(d.pe.coverage * 100, 0)} of value has earnings data` : d.pe.reason}>
          {isNum(d.pe.pe) ? fmtNumber(d.pe.pe, 1) : <Tip content={d.pe.reason ?? ""}><span className="cursor-help">{DASH}</span></Tip>}
        </Stat>
        <Stat label="Nifty 50 P/E" tip="As published by NSE." hint={n50 ? fmtDate(n50.date) : undefined}>{n50 ? fmtNumber(n50.pe, 1) : DASH}</Stat>
        <Stat label="Nifty 500 P/E" tip="As published by NSE." hint={n500 ? fmtDate(n500.date) : undefined}>{n500 ? fmtNumber(n500.pe, 1) : DASH}</Stat>
        <Stat label="Largest holding" hint={`Top 5: ${fmtPct(d.concentration.top5, 0)}`}>{fmtPct(d.concentration.top1, 1)}</Stat>
        <Stat label="Effective holdings" tip="1 / sum of squared weights: how many equal-sized holdings would be as concentrated."
          hint={`${d.concentration.holdings} held`}>{isNum(d.concentration.effective_holdings) ? fmtNumber(d.concentration.effective_holdings, 1) : DASH}</Stat>
        <Stat label="Average correlation" tip="Weight-averaged correlation of daily returns between holdings over the last year (needs 60 common days)."
          hint={`${d.correlation.pairs} pairs`}>{isNum(d.correlation.average) ? fmtNumber(d.correlation.average, 2) : DASH}</Stat>
      </div>

      <div className="grid gap-3 lg:grid-cols-2">
        <Card title="Diversification score, part by part">
          <ul className="space-y-1.5 text-[12.5px]">
            {Object.entries(div.parts).map(([k, v]) => (
              <li key={k} className="grid grid-cols-[170px_1fr_48px] items-center gap-2">
                <span className="text-ink">{PART_LABELS[k] ?? k} <span className="text-faint">{div.weights ? `${Math.round(div.weights[k] * 100)}%` : ""}</span></span>
                <span className="h-2.5 rounded-sm bg-surface-3">{isNum(v) ? <span className="block h-full rounded-sm" style={{ width: `${v * 100}%`, background: "var(--s2)" }} /> : null}</span>
                <span className="num text-right text-muted">{isNum(v) ? fmtNumber(v * 100, 0) : DASH}</span>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-[11.5px] text-faint">Each part runs 0 to 100: holdings = effective holdings / 20; sectors = effective sectors / 8; correlation = 1 − average correlation / 0.6; sizes = effective size groups / 2.5.</p>
        </Card>
        <Card title="Style box" right={<span>Size × style, % of value</span>}>
          <div className="grid grid-cols-[56px_repeat(3,1fr)] gap-1 text-[12px]">
            <span />
            {["Value", "Blend", "Growth"].map((s) => <span key={s} className="text-center text-muted">{s}</span>)}
            {["Large", "Mid", "Small"].map((z) => (
              <Fragment key={z}>
                <span className="flex items-center text-muted">{z}</span>
                {["Value", "Blend", "Growth"].map((s) => {
                  const v = box[`${z}|${s}`] ?? 0;
                  return (
                    <span key={`${z}-${s}`} className="num flex h-12 items-center justify-center rounded-md border border-line text-ink"
                      style={{ background: v > 0 ? `color-mix(in oklab, var(--s1) ${Math.round(15 + (v / maxBox) * 55)}%, transparent)` : undefined }}>
                      {v > 0 ? fmtPct(v, 0) : ""}
                    </span>
                  );
                })}
              </Fragment>
            ))}
          </div>
          {d.unboxed > 0 ? <p className="mt-2 text-[11.5px] text-faint">{fmtPct(d.unboxed, 1)} of value is not placed (funds, or companies without enough data).</p> : null}
        </Card>
        <Card title="Sectors"><Bars items={d.sectors} /></Card>
        <Card title="Company size" right={<span>SEBI's 100 / 250 ranks by market cap</span>}><Bars items={d.sizes} /></Card>
        <Card title="Overlap">
          <div className="space-y-1 text-[12.5px]">
            {Object.entries(d.overlap.index_share).map(([k, v]) => (
              <div key={k} className="flex justify-between"><span className="text-muted">Value in {k} companies</span><span className="num text-ink">{fmtPct(v, 1)}</span></div>
            ))}
            {d.overlap.portfolios.length ? d.overlap.portfolios.map((o) => (
              <div key={o.id} className="flex justify-between gap-3">
                <Tip content={o.common.length ? `In both: ${o.common.join(", ")}` : "Nothing in common."}><span className="cursor-help text-muted">Overlap with “{o.name}”</span></Tip>
                <span className="num text-ink">{fmtPct(o.overlap, 1)}</span>
              </div>
            )) : <div className="text-faint">No other portfolio to compare with.</div>}
          </div>
        </Card>
        <Card title="Red flags and surveillance">
          <div className="text-[12.5px]">
            <div className="mb-1.5 text-muted">{fmtPct(d.red_flags.weight, 1)} of value is in companies with at least one red flag.</div>
            <ul className="space-y-1">
              {d.red_flags.holdings.map((h) => (
                <li key={h.isin} className="flex flex-wrap items-center gap-1.5">
                  <Link to="/company/$id" params={{ id: h.isin }} search={{ tab: "scorecard" }} className="font-medium text-accent hover:underline">{h.symbol}</Link>
                  <Badge tone="warn">{h.red_flags} flag{h.red_flags === 1 ? "" : "s"}</Badge>
                  <span className="text-faint">{fmtPct(h.weight, 1)}</span>
                  {h.flags?.length ? <span className="text-muted">{h.flags.join(" · ")}</span> : null}
                </li>
              ))}
            </ul>
            {d.surveillance.length ? (
              <div className="mt-2 text-muted">On a surveillance list today: {d.surveillance.map((x) => `${x.symbol} (${x.list}${x.stage ? ` ${x.stage}` : ""})`).join(", ")}</div>
            ) : <div className="mt-2 text-faint">No holding is on today's ASM or GSM list.</div>}
            {d.red_flags.not_scored.length ? <div className="mt-1 text-[11.5px] text-faint">Not checked (no statements loaded): {d.red_flags.not_scored.join(", ")}</div> : null}
          </div>
        </Card>
      </div>
      <ul className="list-disc space-y-0.5 pl-5 text-[11.5px] text-faint">{d.notes.map((n) => <li key={n}>{n}</li>)}</ul>
    </div>
  );
}
