import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ChevronDown, ChevronRight, CircleAlert, CircleCheck, CircleHelp, CircleMinus, CircleX, SlidersHorizontal } from "lucide-react";
import { type ReactNode, useEffect, useId, useState } from "react";
import { FinChart } from "@/components/FinChart";
import { BasisBadge, Num } from "@/components/Num";
import { EmptyState, ErrorState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api } from "@/lib/api";
import { DASH, fmtCount, fmtCrore, fmtDate, fmtNumber, fmtPct, fmtUnit, isNum } from "@/lib/format";
import { useFormulas } from "@/lib/hooks";
import { useSettings } from "@/lib/settings";
import type { CompanyHeader, Light, Metric, ModelResult, RedFlag, ScoreInput, ScorecardPayload, ScorePillar } from "@/lib/types";
import { cn } from "@/lib/utils";
import { RefreshButton } from "./RefreshButton";
import { BASIS_NAME } from "./shared";

// ----------------------------------------------------------------------------- shared with the header and the overview

const LIGHTS: Record<"green" | "amber" | "red", { word: string; dot: string; text: string }> = {
  green: { word: "Strong", dot: "bg-up", text: "text-up" },
  amber: { word: "Average", dot: "bg-warn", text: "text-warn" },
  red: { word: "Weak", dot: "bg-down", text: "text-down" },
};

/** The traffic light in a word, so it never depends on colour alone. */
export function lightWord(light: Light): string {
  return light ? LIGHTS[light].word : "Not scored";
}

export function LightDot({ light, className }: { light: Light; className?: string }) {
  return <span aria-hidden className={cn("inline-block size-2 shrink-0 rounded-full", light ? LIGHTS[light].dot : "border border-line-strong", className)} />;
}

function LightLabel({ light }: { light: Light }) {
  return (
    <span className={cn("inline-flex items-center gap-1.5 text-[12px] font-medium", light ? LIGHTS[light].text : "text-faint")}>
      <LightDot light={light} />
      {lightWord(light)}
    </span>
  );
}

/** ISO dates inside a period label ("as of 2026-09-30") read as "as of 30 Sep 2026". */
export function prettyPeriod(text: string | null | undefined): string {
  return (text ?? "").replace(/\d{4}-\d{2}-\d{2}/g, (d) => fmtDate(d));
}

const WORDS: Record<string, string> = {
  pct: "%", cfo: "operating cash flow", pat: "net profit", pbt: "profit before tax", ebit: "EBIT", roce: "ROCE", roe: "ROE", roa: "ROA",
  opm: "operating margin", npa: "NPA", prev: "previous year", "3y": "3 years", "5y": "5 years", altman: "Altman", beneish: "Beneish",
  z: "Z", m: "M", eps: "EPS",
};

/** "pledged_pct_of_promoter_holding" -> "Pledged % of promoter holding"; "sales_growth_pct" -> "Sales growth" (its value carries the %). */
export function humanKey(key: string): string {
  const words = key.split("_");
  if (words.length > 1 && /^(pct|points)$/.test(words[words.length - 1])) words.pop();
  const text = words.map((w) => WORDS[w] ?? w).join(" ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

const CRORE_KEYS = /^(ebit|interest|borrowings|cfo|net_profit|exceptional_items|pbt)(_3y|_year_ago|_prev)?$/;
const PCT_KEYS = /(^|_)(pct|growth)(_|$)|^(roce|opm)(_|$)/;

/** A figure quoted as evidence, in the unit its key says it is in. Unknown keys stay a plain number. */
export function evidenceText(key: string, v: number | string | null | undefined): string {
  if (v === null || v === undefined) return DASH;
  if (typeof v === "string") return prettyPeriod(v);
  if (!isNum(v)) return DASH;
  const a = Math.abs(v);
  const minus = v < 0 ? "−" : "";
  if (/(^|_)points(_|$)/.test(key)) return `${v > 0 ? "+" : minus}${fmtNumber(a, 2, "international")} pts`;
  if (PCT_KEYS.test(key)) return fmtPct(v, 2);
  if (/(^|_)shares(_|$)/.test(key)) return fmtCount(v);
  if (CRORE_KEYS.test(key)) return `${minus}${fmtCrore(a)}`;
  if (Number.isInteger(v) && a < 1000) return `${minus}${fmtNumber(a, 0)}`;
  return `${minus}${fmtNumber(a, a >= 1000 ? 0 : a >= 10 ? 2 : 3)}`;
}

/** The numbers a rule or check used, as a compact "label: value" list. */
export function Evidence({ numbers, context, className }: {
  numbers: Record<string, number | string | null> | null | undefined; context?: string; className?: string;
}) {
  const entries = Object.entries(numbers ?? {});
  if (!entries.length) return null;
  return (
    <dl className={cn("flex flex-wrap gap-x-3 gap-y-0.5 text-[11.5px]", className)}>
      {entries.map(([k, v]) => (
        <div key={k} className="inline-flex items-baseline gap-1">
          <dt className="text-faint">{humanKey(k)}:</dt>
          <dd className={cn("num text-muted", v === null && "dash")}
            title={v === null ? `${humanKey(k)} is not available` : `${humanKey(k)}: a figure used here${context ? ` (${context})` : ""}`}>
            {evidenceText(k, v)}
          </dd>
        </div>
      ))}
    </dl>
  );
}

// ----------------------------------------------------------------------------- local helpers

function withStop(text: string): string {
  return /[.!?]$/.test(text.trim()) ? text.trim() : `${text.trim()}.`;
}

function fmtWeight(w: number): string {
  return new Intl.NumberFormat("en-IN", { maximumFractionDigits: 3 }).format(w);
}

/** A plain decimal with a real minus sign. */
function plain(v: number, decimals: number): string {
  return `${v < 0 ? "−" : ""}${fmtNumber(Math.abs(v), decimals)}`;
}

function Panel({ label, title, right, children, className }: {
  label: string; title: ReactNode; right?: ReactNode; children: ReactNode; className?: string;
}) {
  return (
    <section aria-label={label} className={cn("rounded-xl border border-line bg-surface", className)}>
      <header className="flex min-h-9 flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b border-line px-3.5 py-1.5">
        <h3 className="flex items-center gap-1.5 text-[12.5px] font-semibold text-ink">{title}</h3>
        {right ? <div className="flex flex-wrap items-center gap-2 text-[11.5px] text-muted">{right}</div> : null}
      </header>
      {children}
    </section>
  );
}

/** Score inputs that have no entry in the formula catalogue: what they are and how they are worked out. */
const INPUT_HELP: Record<string, { meaning: string; formula: string }> = {
  sales_acceleration: {
    meaning: "Whether sales growth is speeding up: the latest quarter's year-on-year growth less the three-year pace.",
    formula: "Latest quarter sales growth (YoY) − 3-year sales CAGR",
  },
  cfo_margin: { meaning: "Cash generated by operations for every Rs 100 of sales.", formula: "Cash from operations / sales × 100" },
  above_dma_50: {
    meaning: "How far the latest close sits above (+) or below (−) its 50-day average price.",
    formula: "(Close / 50-day average − 1) × 100",
  },
  above_dma_200: {
    meaning: "How far the latest close sits above (+) or below (−) its 200-day average price.",
    formula: "(Close / 200-day average − 1) × 100",
  },
};

function pillarMetric(p: ScorePillar, s: ScorecardPayload): Metric {
  return {
    v: p.score, unit: "score", id: "scorecard_pillar", name: `${p.title} score`,
    meaning: `${p.what} Scored from 0 (worst) to 10 (best) against peers; green from 7, amber from 4, red below.`,
    reason: p.score === null ? (p.reason ?? "too few of its inputs are available") : null,
    period: s.as_of ? `as of ${fmtDate(s.as_of)}` : null, basis: s.basis, source: s.source,
  };
}

// ----------------------------------------------------------------------------- composite

function CompositeCard({ s }: { s: ScorecardPayload }) {
  const c = s.composite;
  const pillars = Object.fromEntries(s.pillars.map((p) => [p.key, p]));
  const asOf = s.as_of ? `as of ${fmtDate(s.as_of)}` : null;
  const composite: Metric = {
    v: c.score, unit: "score", id: "composite_score", name: "Composite score",
    meaning: "One 0-100 number combining durability, valuation and momentum; 100 is best.",
    reason: c.score === null ? (c.reason ?? "too few groups could be scored") : null, period: asOf, basis: s.basis, source: s.source,
  };
  const rsRank: Metric = {
    v: s.rs_rank, unit: "score", id: "rs_rank", name: "Relative strength rank",
    meaning: "Where the share's one-year price performance ranks in the market, 1 (weakest) to 99 (strongest).",
    reason: s.rs_rank === null ? "needs about a year of price history" : null, period: asOf,
  };
  return (
    <Panel label="Composite score" title="Composite score" right={<span>Market Lens's own model · 0 (worst) to 100 (best)</span>}>
      <div className="flex flex-wrap items-stretch gap-4 p-3.5">
        <div className="min-w-[170px]">
          <div className="flex items-baseline gap-1.5">
            <Num m={composite} className="text-[34px] font-semibold leading-none text-ink" />
            <span className="text-[13px] text-faint">/ 100</span>
          </div>
          <div className="mt-2"><LightLabel light={c.light} /></div>
          {c.reason ? (
            <p className="mt-2 max-w-[260px] text-[12px] leading-snug text-warn">
              {c.score === null ? "Not scored: " : "Note: "}{withStop(c.reason)}
            </p>
          ) : null}
        </div>
        <div className="grid min-w-0 flex-1 gap-2 sm:grid-cols-3">
          {c.groups.map((g) => {
            const names = g.from.map((k) => (k === "rs_rank" ? "the relative strength rank" : (pillars[k]?.title ?? humanKey(k))));
            const group: Metric = {
              v: g.score, unit: "score", name: `${g.title} group`,
              meaning: `One of the three parts of the composite score, on a 0-100 scale. Built from ${names.join(", ")}.`,
              formula: `Average of its parts (each pillar score × 10${g.from.includes("rs_rank") ? "; the relative strength rank as it is" : ""})`,
              reason: g.score === null ? "none of its parts could be scored" : null, period: asOf, basis: s.basis, source: s.source,
            };
            return (
              <div key={g.key} className="rounded-lg border border-line bg-surface-2 p-2.5">
                <div className="flex items-baseline justify-between gap-2">
                  <span className="text-[12px] font-semibold text-ink">{g.title}</span>
                  <span className="whitespace-nowrap text-[11px] text-faint" title="Relative weight of this group in the composite score. Change it in Settings.">
                    weight {fmtWeight(g.weight)}{g.weight === 0 ? " (not counted)" : ""}
                  </span>
                </div>
                <div className="mt-1 flex items-baseline gap-1">
                  <Num m={group} className="text-[20px] font-semibold leading-none text-ink" />
                  <span className="text-[11.5px] text-faint">/ 100</span>
                </div>
                <ul className="mt-2 space-y-0.5 text-[11.5px] text-muted" aria-label={`${g.title} is built from`}>
                  {g.from.map((k) => (
                    <li key={k} className="flex items-baseline justify-between gap-2">
                      <span>{k === "rs_rank" ? "Relative strength rank" : (pillars[k]?.title ?? humanKey(k))}</span>
                      {k === "rs_rank" ? <Num m={rsRank} /> : pillars[k] ? (
                        <span className="whitespace-nowrap"><Num m={pillarMetric(pillars[k], s)} /><span className="text-faint"> / 10</span></span>
                      ) : <span className="num dash" title="Not part of this scorecard">{DASH}</span>}
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
        </div>
      </div>
    </Panel>
  );
}

// ----------------------------------------------------------------------------- pillars

function PercentileBar({ i }: { i: ScoreInput }) {
  const p = i.percentile;
  if (!isNum(p)) {
    return <span className="num dash" title={`No percentile: ${i.reason ?? "not available for this company"}`}>{DASH}</span>;
  }
  const what = i.absolute
    ? "A fixed 0-100 scale, not a rank against peers; 100 is best."
    : `Percentile rank among ${i.peer_count ?? "the"} peers${i.peer_group ? ` in ${i.peer_group}` : ""}; 100 is best.${
      i.higher_is_better ? "" : " A lower figure is better here, so the rank is reversed."}`;
  return (
    <Tip content={<div><div className="font-semibold">{i.absolute ? "Score" : "Percentile"} {fmtNumber(p, 0)} of 100</div><div className="text-muted">{what}</div></div>}>
      <span tabIndex={0} className="inline-flex cursor-help items-center gap-1.5 rounded-sm">
        <span role="img" aria-label={`${i.absolute ? "Score" : "Percentile"} ${fmtNumber(p, 0)} of 100; 100 is best`}
          className="relative block h-1.5 w-24 overflow-hidden rounded-full bg-surface-3">
          <span className="absolute inset-y-0 left-0 rounded-full bg-accent" style={{ width: `${Math.min(100, Math.max(0, p))}%` }} />
        </span>
        <span className="num text-ink">{fmtNumber(p, 0)}</span>
      </span>
    </Tip>
  );
}

function InputRow({ i, p, s }: { i: ScoreInput; p: ScorePillar; s: ScorecardPayload }) {
  const formulas = useFormulas();
  const id = i.formula_id ?? i.key;
  const help = INPUT_HELP[i.key];
  const value: Metric = {
    v: i.value, unit: i.unit, id, name: i.name,
    meaning: help?.meaning ?? (formulas[id] ? undefined : `One of the figures the ${p.title} score is built from.`),
    formula: help?.formula,
    notes: i.absolute ? undefined : i.higher_is_better ? "Higher is better." : "Lower is better: the peer rank is reversed so that 100 is still best.",
    reason: i.value === null ? (i.reason ?? "not available for this company") : null, basis: s.basis, source: s.source,
  };
  return (
    <li className="px-3.5 py-2">
      <div className="flex items-baseline justify-between gap-3">
        <span className="min-w-0 text-[12.5px] text-ink">{i.name}</span>
        <Num m={value} className="shrink-0 font-semibold" />
      </div>
      <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11.5px] text-muted">
        <PercentileBar i={i} />
        {i.absolute ? <span>Fixed 0-100 scale, not a peer rank</span> : isNum(i.percentile) ? (
          <span>Ranked among {isNum(i.peer_count) ? `${fmtNumber(i.peer_count, 0)} peers` : "peers"}{i.peer_group ? ` · ${i.peer_group}` : ""}</span>
        ) : null}
        <span className="text-faint" title="Relative weight of this input within the pillar. Change it in Settings.">
          weight {fmtWeight(i.weight)}{i.weight === 0 ? " (not counted)" : ""}
        </span>
      </div>
      {!isNum(i.percentile) ? <div className="mt-0.5 text-[11.5px] text-warn">Not ranked: {withStop(i.reason ?? "not available for this company")}</div> : null}
    </li>
  );
}

function PillarCard({ p, s, open, onToggle }: { p: ScorePillar; s: ScorecardPayload; open: boolean; onToggle: () => void }) {
  const listId = useId();
  const known = p.inputs.filter((i) => isNum(i.percentile)).length;
  return (
    <section aria-label={`${p.title} pillar`} className="rounded-xl border border-line bg-surface">
      <div className="p-3.5">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h3 className="text-[13px] font-semibold text-ink">{p.title}</h3>
            <p className="mt-0.5 text-[12px] leading-snug text-muted">{p.what}</p>
          </div>
          <div className="shrink-0 text-right">
            <div className="flex items-baseline justify-end gap-1">
              <Num m={pillarMetric(p, s)} className="text-[22px] font-semibold leading-none text-ink" />
              <span className="text-[11.5px] text-faint">/ 10</span>
            </div>
            <div className="mt-1.5 flex justify-end"><LightLabel light={p.light} /></div>
          </div>
        </div>
        {p.reason ? <p className="mt-2 text-[12px] text-warn">Not scored: {withStop(p.reason)}</p> : null}
        <button type="button" aria-expanded={open} aria-controls={listId} onClick={onToggle}
          className="mt-2.5 inline-flex items-center gap-1 rounded text-[12px] font-medium text-accent hover:underline">
          {open ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}
          {open ? "Hide the inputs" : `Show the ${p.inputs.length} inputs`}
          <span className="font-normal text-faint">({known} of {p.inputs.length} ranked)</span>
        </button>
      </div>
      {open ? (
        <div id={listId} className="border-t border-line">
          <div className="px-3.5 pt-2 text-[11px] text-faint">Bars show the percentile among peers: 100 is best.</div>
          <ul className="divide-y divide-line/70">
            {p.inputs.map((i) => <InputRow key={i.key} i={i} p={p} s={s} />)}
          </ul>
        </div>
      ) : null}
    </section>
  );
}

// ----------------------------------------------------------------------------- standard models

const ZONES: Record<string, { word: string; tone: "up" | "warn" | "down" }> = {
  safe: { word: "Safe zone", tone: "up" },
  grey: { word: "Grey zone", tone: "warn" },
  distress: { word: "Distress zone", tone: "down" },
};

function PassMark({ pass }: { pass: boolean | null }) {
  const base = "inline-flex w-[108px] shrink-0 items-center gap-1 pt-px text-[11.5px] font-medium";
  if (pass === true) return <span className={cn(base, "text-up")}><CircleCheck className="size-3.5" /> Pass</span>;
  if (pass === false) return <span className={cn(base, "text-down")}><CircleX className="size-3.5" /> Fail</span>;
  return <span className={cn(base, "text-faint")}><CircleMinus className="size-3.5" /> Not evaluated</span>;
}

function ModelCard({ model, fallbackName }: { model: ModelResult; fallbackName: string }) {
  const name = model.name ?? fallbackName;
  const tests = model.id === "piotroski";
  const max = model.max ?? 9;
  const evaluated = model.evaluated ?? model.components.filter((c) => c.pass !== null).length;
  const passed = model.passed ?? model.components.filter((c) => c.pass === true).length;
  const score: Metric = {
    v: model.score, unit: tests ? "count" : "x", id: model.id, name, meaning: model.meaning, formula: model.formula, notes: model.notes,
    period: model.period, basis: model.basis, source: model.source,
    reason: model.score === null ? (model.reason ?? "an input is missing") : null,
  };
  const zone = model.zone ? ZONES[model.zone] : undefined;
  return (
    <Panel
      label={name}
      title={<>{name} <BasisBadge basis={model.basis} /></>}
      right={<span>{[model.period, model.source ? `Source: ${model.source}` : null].filter(Boolean).join(" · ") || "Period not recorded"}</span>}
    >
      <div className="p-3.5">
        <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
          <Num m={score} className="text-[24px] font-semibold leading-none text-ink" format={tests ? undefined : (v) => plain(v, 2)} />
          {tests ? <span className="text-[12px] text-faint">/ {max}</span> : null}
          {tests && isNum(model.score) ? <span className="text-[12px] text-muted">{passed} of {evaluated} tests passed</span> : null}
          {tests && !isNum(model.score) && evaluated > 0 ? (
            <span className="text-[12px] text-muted">{passed} of {evaluated} tests passed, {Math.max(0, max - evaluated)} not evaluated</span>
          ) : null}
          {zone ? <Badge tone={zone.tone}>{zone.word}</Badge> : model.zone ? <Badge tone="neutral">{model.zone}</Badge> : null}
          {model.id === "beneish_m" && model.flag === true ? <Badge tone="warn">Above −1.78: deserves a closer look</Badge> : null}
          {model.id === "beneish_m" && model.flag === false ? <Badge tone="up">Below −1.78: nothing unusual</Badge> : null}
        </div>
        {model.score === null ? <p className="mt-2 text-[12px] text-warn">Not available: {withStop(model.reason ?? "an input is missing")}</p> : null}
        {model.meaning ? <p className="mt-2 text-[12px] leading-snug text-muted">{model.meaning}</p> : null}
      </div>

      {model.components.length && tests ? (
        <ul className="divide-y divide-line/70 border-t border-line">
          {model.components.map((c) => (
            <li key={c.id} className="flex items-start gap-2 px-3.5 py-1.5">
              <PassMark pass={c.pass} />
              <div className="min-w-0">
                <div className="text-[12.5px] text-ink">{c.name}</div>
                <div className="text-[11.5px] text-muted">{c.detail}</div>
                <Evidence numbers={c.inputs} context={`${name}, ${model.period ?? "latest year"}`} className="mt-0.5" />
              </div>
            </li>
          ))}
        </ul>
      ) : null}
      {model.components.length && !tests ? (
        <table className="w-full border-t border-line text-[12.5px]">
          <thead>
            <tr className="text-[11px] uppercase tracking-wide text-faint">
              <th scope="col" className="px-3.5 py-1.5 text-left font-semibold">Component</th>
              <th scope="col" className="px-2 py-1.5 text-right font-semibold">Value</th>
              <th scope="col" className="py-1.5 pl-2 pr-3.5 text-right font-semibold">Weight</th>
            </tr>
          </thead>
          <tbody>
            {model.components.map((c) => {
              const v = c.inputs.value;
              const w = c.inputs.weight;
              return (
                <tr key={c.id} className="border-t border-line/70">
                  <th scope="row" className="px-3.5 py-1.5 text-left font-normal text-ink">
                    <Tip content={c.detail}><span tabIndex={0} className="cursor-help rounded-sm decoration-dotted underline-offset-4 hover:underline">{c.name}</span></Tip>
                  </th>
                  <td className={cn("num px-2 py-1.5 text-right", !isNum(v) && "dash")}
                    title={isNum(v) ? `${c.name}: this company's figure, ${model.period ?? "latest year"}` : `${c.name} could not be calculated: an input is missing`}>
                    {isNum(v) ? plain(v, 3) : DASH}
                  </td>
                  <td className={cn("num py-1.5 pl-2 pr-3.5 text-right text-muted", !isNum(w) && "dash")}
                    title={isNum(w) ? `The model multiplies ${c.name} by this fixed weight` : "Weight not recorded"}>
                    {isNum(w) ? `${w < 0 ? "−" : model.id === "beneish_m" && w > 0 ? "+" : ""}${fmtWeight(Math.abs(w))}` : DASH}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : null}

      {model.formula || model.notes ? (
        <div className="border-t border-line px-3.5 py-2 text-[11.5px] leading-relaxed text-faint">
          {model.formula ? <div><span className="font-medium text-muted">Formula: </span>{model.formula}</div> : null}
          {model.notes ? <div className={model.formula ? "mt-1" : ""}>{model.notes}</div> : null}
        </div>
      ) : null}
    </Panel>
  );
}

// ----------------------------------------------------------------------------- red flags and forensics

const FLAG_GROUPS: { key: RedFlag["group"]; label: string; tab: string; tabLabel: string }[] = [
  { key: "statements", label: "Financial statements", tab: "financials", tabLabel: "Financials" },
  { key: "ownership", label: "Ownership", tab: "shareholding", tabLabel: "Shareholding" },
  { key: "events", label: "Events and filings", tab: "filings", tabLabel: "Filings & news" },
  { key: "market", label: "Market", tab: "chart", tabLabel: "Chart" },
];
const SEVERITY: Record<RedFlag["severity"], { word: string; tone: "down" | "warn" | "neutral" }> = {
  high: { word: "High severity", tone: "down" },
  medium: { word: "Medium severity", tone: "warn" },
  low: { word: "Low severity", tone: "neutral" },
};

type FlagKind = "fired" | "clean" | "unchecked";

function FlagItem({ f, kind }: { f: RedFlag; kind: FlagKind }) {
  return (
    <li className="px-3.5 py-2">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        {kind === "fired" ? <CircleAlert className="size-3.5 shrink-0 text-down" aria-hidden /> : kind === "clean"
          ? <CircleCheck className="size-3.5 shrink-0 text-up" aria-hidden /> : <CircleHelp className="size-3.5 shrink-0 text-faint" aria-hidden />}
        <span className="text-[12.5px] font-medium text-ink">{f.title}</span>
        {kind === "fired" ? <Badge tone={SEVERITY[f.severity].tone}>{SEVERITY[f.severity].word}</Badge> : null}
        {f.period ? <span className="text-[11.5px] text-faint">{prettyPeriod(f.period)}</span> : null}
      </div>
      <p className="mt-0.5 pl-[22px] text-[12px] leading-snug text-muted">{kind === "unchecked" ? `Not checked: ${withStop(f.why)}` : f.why}</p>
      <Evidence numbers={f.numbers} context={[f.title, prettyPeriod(f.period)].filter(Boolean).join(", ")} className="mt-1 pl-[22px]" />
    </li>
  );
}

function FlagGroups({ flags, kind, onOpenTab }: { flags: RedFlag[]; kind: FlagKind; onOpenTab: (key: string) => void }) {
  return (
    <>
      {FLAG_GROUPS.filter((g) => flags.some((f) => f.group === g.key)).map((g) => (
        <div key={g.key}>
          <div className="flex items-center justify-between gap-2 bg-surface-2 px-3.5 py-1">
            <span className="text-[10.5px] font-semibold uppercase tracking-wide text-faint">{g.label}</span>
            <button type="button" className="rounded text-[11px] text-accent hover:underline" onClick={() => onOpenTab(g.tab)}>Open {g.tabLabel}</button>
          </div>
          <ul className="divide-y divide-line/70">
            {flags.filter((f) => f.group === g.key).map((f) => <FlagItem key={f.id} f={f} kind={kind} />)}
          </ul>
        </div>
      ))}
    </>
  );
}

function FlagsCard({ s, onOpenTab }: { s: ScorecardPayload; onOpenTab: (key: string) => void }) {
  const [showClean, setShowClean] = useState(false);
  const cleanId = useId();
  const fired = s.flags.filter((f) => f.triggered === true);
  const clean = s.flags.filter((f) => f.triggered === false);
  const unchecked = s.flags.filter((f) => f.triggered === null);
  const heading = "px-3.5 py-2 text-[12px] font-semibold text-ink";
  return (
    <Panel label="Red flags" title="Red flags"
      right={<span>{fired.length} fired · {clean.length} checked, nothing found · {unchecked.length} could not be checked</span>}>
      <section aria-label="Fired">
        <h4 className={heading}>Fired ({fired.length})</h4>
        {fired.length ? <FlagGroups flags={fired} kind="fired" onOpenTab={onOpenTab} /> : (
          <p className="px-3.5 pb-2.5 text-[12px] text-muted">
            No check fired{unchecked.length ? `. ${unchecked.length} could not be run and are listed below, so this is not an all-clear` : ""}.
          </p>
        )}
      </section>

      <section aria-label="Checked, nothing found" className="border-t border-line">
        <h4 className={cn(heading, "flex flex-wrap items-center justify-between gap-2")}>
          <span>Checked, nothing found ({clean.length})</span>
          {clean.length ? (
            <button type="button" aria-expanded={showClean} aria-controls={cleanId} onClick={() => setShowClean(!showClean)}
              className="inline-flex items-center gap-1 rounded text-[12px] font-medium text-accent hover:underline">
              {showClean ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}
              {showClean ? "Hide the evidence" : "Show the evidence"}
            </button>
          ) : null}
        </h4>
        <div id={cleanId}>
          {!clean.length ? <p className="px-3.5 pb-2.5 text-[12px] text-muted">No check came back clean.</p> : showClean
            ? <FlagGroups flags={clean} kind="clean" onOpenTab={onOpenTab} /> : (
              <ul className="flex flex-wrap gap-x-3 gap-y-1 px-3.5 pb-2.5 text-[12px] text-muted">
                {clean.map((f) => (
                  <li key={f.id} className="inline-flex items-center gap-1"><CircleCheck className="size-3 text-up" aria-hidden />{f.title}</li>
                ))}
              </ul>
            )}
        </div>
      </section>

      <section aria-label="Could not be checked" className="border-t border-line">
        <h4 className={heading}>Could not be checked ({unchecked.length})</h4>
        {unchecked.length ? <FlagGroups flags={unchecked} kind="unchecked" onOpenTab={onOpenTab} /> : (
          <p className="px-3.5 pb-2.5 text-[12px] text-muted">Every check could be run.</p>
        )}
      </section>
    </Panel>
  );
}

function ForensicsCard({ s }: { s: ScorecardPayload }) {
  const f = s.forensics;
  const score: Metric = {
    v: f.score, unit: "score", id: "forensics_score", name: "Forensics score",
    meaning: "A 0-100 checklist score: it starts at 100 and each red flag that fires costs points.",
    reason: f.score === null ? (f.reason ?? "too few checks could be evaluated") : null,
    inputs: { checks_evaluated: f.evaluated, checks_in_all: f.total, fired: f.fired },
    period: s.as_of ? `as of ${fmtDate(s.as_of)}` : null, basis: s.basis, source: s.source,
  };
  return (
    <Panel label="Forensics score" title="Forensics score" right={<span>0 (worst) to 100 (nothing fired)</span>}>
      <div className="p-3.5">
        <div className="flex items-baseline gap-1.5">
          <Num m={score} className="text-[26px] font-semibold leading-none text-ink" />
          <span className="text-[12px] text-faint">/ 100</span>
        </div>
        {f.score === null ? <p className="mt-2 text-[12px] text-warn">Not scored: {withStop(f.reason ?? "too few checks could be evaluated")}</p> : null}
        <p className="mt-2 text-[12px] text-muted">{f.evaluated} of {f.total} checks evaluated, {f.fired} fired.</p>

        <div className="mt-3 text-[11px] font-semibold uppercase tracking-wide text-faint">Five-year trend</div>
        {f.trend.length ? (
          <>
            <div className="mt-1.5">
              <FinChart kind="line" title="Forensics score by year" unit="score" labels={f.trend.map((t) => t.label)} values={f.trend.map((t) => t.score)} height={150} />
            </div>
            <table className="mt-2 w-full text-[12px]">
              <thead>
                <tr className="text-[11px] uppercase tracking-wide text-faint">
                  <th scope="col" className="py-1 text-left font-semibold">Year to</th>
                  <th scope="col" className="py-1 text-right font-semibold">Score</th>
                  <th scope="col" className="py-1 text-right font-semibold">Fired</th>
                  <th scope="col" className="py-1 text-right font-semibold">Checked</th>
                </tr>
              </thead>
              <tbody>
                {f.trend.map((t) => (
                  <tr key={t.period_end} className="border-t border-line/70">
                    <th scope="row" className="py-1 text-left font-normal text-muted">{t.label}</th>
                    <td className={cn("num py-1 text-right", !isNum(t.score) && "dash")}
                      title={isNum(t.score) ? `Forensics score for the year to ${t.label}: 100 less a penalty for each check that fired`
                        : `No score for the year to ${t.label}: only ${t.evaluated} checks could be evaluated, and at least four are needed`}>
                      {isNum(t.score) ? fmtUnit(t.score, "score") : DASH}
                    </td>
                    <td className="num py-1 text-right" title={`Checks that fired on the statements for the year to ${t.label}`}>{fmtNumber(t.fired, 0)}</td>
                    <td className="num py-1 text-right text-muted" title={`Statement-based checks that could be evaluated for the year to ${t.label}`}>{fmtNumber(t.evaluated, 0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        ) : <p className="mt-1.5 text-[12px] text-muted">No yearly history to show yet.</p>}
        {f.trend_note ? <p className="mt-2 text-[11.5px] leading-relaxed text-faint">{f.trend_note}</p> : null}
      </div>
    </Panel>
  );
}

// ----------------------------------------------------------------------------- the tab

export function ScorecardTab({ head, onOpenTab }: { head: CompanyHeader; onOpenTab: (key: string) => void }) {
  useSettings();
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const q = useQuery({
    queryKey: ["scorecard", head.isin],
    queryFn: () => api<ScorecardPayload>(`/api/company/${head.isin}/scorecard`),
  });
  useEffect(() => setOpen({}), [head.isin]);
  const s = q.data;

  if (q.isLoading) return <div className="rounded-xl border border-line bg-surface"><SkeletonRows rows={14} /></div>;
  if (q.error) return <div className="rounded-xl border border-line bg-surface"><ErrorState error={q.error} retry={() => q.refetch()} /></div>;
  if (!s) return null;
  if (!s.available) {
    return (
      <div className="rounded-xl border border-line bg-surface">
        <EmptyState title="No scorecard to show" action={<RefreshButton head={head} variant="primary" label="Fetch statements now" />}>
          {s.reason ?? "The scorecard needs this company's statements and a year of prices."}
        </EmptyState>
      </div>
    );
  }

  const allOpen = s.pillars.length > 0 && s.pillars.every((p) => open[p.key]);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5 text-[12px] text-muted">
        <span className="inline-flex items-center gap-1.5"><BasisBadge basis={s.basis} /> {BASIS_NAME[s.basis ?? ""] ?? "Basis not recorded"}</span>
        {s.peer_industry ? <span>· Peers: {s.peer_industry}{s.is_lender ? " (lenders)" : ""}</span> : <span>· No peer industry on record</span>}
        {s.is_lender ? <span>· bank / NBFC inputs apply</span> : null}
        <span>· Scores as of {fmtDate(s.as_of)}</span>
        <span className="ml-auto flex flex-wrap items-center gap-1.5">
          <Button asChild variant="ghost"><Link to="/settings"><SlidersHorizontal /> Change the weights in Settings</Link></Button>
          <RefreshButton head={head} label="Refresh scores" />
        </span>
      </div>

      <CompositeCard s={s} />

      <div className="flex items-center justify-between gap-2">
        <h2 className="text-[12.5px] font-semibold text-ink">Six pillars <span className="font-normal text-muted">· each scored 0 to 10 against peers</span></h2>
        <Button variant="ghost" aria-pressed={allOpen}
          onClick={() => setOpen(allOpen ? {} : Object.fromEntries(s.pillars.map((p) => [p.key, true])))}>
          {allOpen ? "Hide all inputs" : "Show all inputs"}
        </Button>
      </div>
      <div className="grid items-start gap-3 md:grid-cols-2 xl:grid-cols-3">
        {s.pillars.map((p) => (
          <PillarCard key={p.key} p={p} s={s} open={Boolean(open[p.key])} onToggle={() => setOpen({ ...open, [p.key]: !open[p.key] })} />
        ))}
      </div>

      <h2 className="pt-1 text-[12.5px] font-semibold text-ink">Standard models <span className="font-normal text-muted">· published formulas, applied as written</span></h2>
      <div className="grid items-start gap-3 xl:grid-cols-3">
        <ModelCard model={s.models.piotroski} fallbackName="Piotroski F-score" />
        <ModelCard model={s.models.altman_z} fallbackName="Altman Z-score" />
        <ModelCard model={s.models.beneish_m} fallbackName="Beneish M-score" />
      </div>

      <div className="grid items-start gap-3 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.9fr)]">
        <ForensicsCard s={s} />
        <FlagsCard s={s} onOpenTab={onOpenTab} />
      </div>

      <div className="text-[11.5px] leading-relaxed text-faint">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <BasisBadge basis={s.basis} />
          <span>{BASIS_NAME[s.basis ?? ""] ?? "Basis not recorded"}</span>
          <span>· Source: {s.source ?? "not recorded"}</span>
          <span>· As of {fmtDate(s.as_of)}</span>
          {s.status ? <span>· {s.status}</span> : null}
        </div>
        {s.notes.length ? (
          <ul className="mt-1 list-disc space-y-0.5 pl-4">
            {s.notes.map((n) => <li key={n}>{n}</li>)}
          </ul>
        ) : null}
        <p className="mt-1">Hover or focus any figure for what it means, its formula, the period and the source. “{DASH}” means it could not be worked out; the reason is given beside it.</p>
      </div>
    </div>
  );
}
