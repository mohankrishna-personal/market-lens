import type { ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { Tip } from "@/components/ui/tooltip";
import { DASH, fmtDate, fmtDateTime, fmtNumber, isNum } from "@/lib/format";
import { useFormulas } from "@/lib/hooks";
import type { Stage, TimingClass } from "@/lib/types";
import { cn } from "@/lib/utils";

export const TIMING: Record<TimingClass, { label: string; short: string; note: string }> = {
  pre_market: { label: "Pre-market", short: "Pre", note: "Filed before 09:00 IST on a trading day: Day 0 is that day, and its open already knew the result." },
  during_market: { label: "During market", short: "Mkt", note: "Filed between 09:00 and 15:30: Day 0 is that day, but its open came before the news, so an open entry waits for Day +1." },
  post_market: { label: "Post-market", short: "Post", note: "Filed at or after 15:30: Day 0 is the next session. Never treated as tradable at that day's close." },
  weekend_holiday: { label: "Weekend / holiday", short: "Wknd", note: "Filed on a non-trading day: Day 0 is the next session." },
};

export const STAGE: Record<Stage, { label: string; tone: "neutral" | "accent" | "up" | "warn" }> = {
  base: { label: "Base", tone: "neutral" },
  day0: { label: "Day-0 trigger", tone: "accent" },
  drift: { label: "Active drift", tone: "up" },
  extended: { label: "Extended", tone: "warn" },
};

export const SUE_FLAGS: Record<string, string> = {
  negative_base: "EPS a year ago was negative",
  sign_change: "EPS changed sign from a year ago",
  near_zero_base: "EPS a year ago was close to zero",
  short_history: "Fewer than 8 earlier YoY changes",
  extreme: "|SUE| above 10: earlier changes were unusually steady",
};

/** "—" with the reason on hover. */
export function Dash({ why }: { why: string }) {
  return <span className="num dash cursor-help" title={why}>{DASH}</span>;
}

export function signed(v: number, decimals = 1, suffix = "%"): string {
  const s = fmtNumber(Math.abs(v), decimals, "international");
  return `${v > 0 ? "+" : v < 0 ? "−" : ""}${s}${suffix}`;
}

/** A signed value with arrow and colour (direction never by colour alone). */
export function SignedNum({ v, decimals = 1, suffix = "%", why, className }: {
  v: number | null | undefined; decimals?: number; suffix?: string; why: string; className?: string;
}) {
  if (!isNum(v)) return <Dash why={why} />;
  return (
    <span className={cn("num whitespace-nowrap", v > 0 && "text-up", v < 0 && "text-down", className)}>
      {v > 0 ? "▲ " : v < 0 ? "▼ " : ""}
      {signed(v, decimals, suffix)}
    </span>
  );
}

/** Abnormal returns arrive as fractions; shown as percentages. */
export function ArNum({ v, why }: { v: number | null | undefined; why: string }) {
  return <SignedNum v={isNum(v) ? v * 100 : null} decimals={2} why={why} />;
}

export function TimingBadge({ timing }: { timing: TimingClass | null | undefined }) {
  if (!timing) return <Dash why="The filing time falls outside the loaded trading calendar" />;
  const t = TIMING[timing];
  return (
    <Tip content={t.note}>
      <span tabIndex={0} className={cn("inline-flex cursor-help rounded px-1 py-px text-[10px] font-semibold uppercase tracking-wide",
        timing === "during_market" ? "bg-warn-soft text-warn" : "bg-surface-3 text-muted")}>
        {t.short}
      </span>
    </Tip>
  );
}

export function StageBadge({ stage, rules }: { stage: Stage; rules?: Record<string, string> }) {
  const s = STAGE[stage];
  return (
    <Tip content={rules?.[stage] ?? s.label}>
      <span tabIndex={0}><Badge tone={s.tone}>{s.label}</Badge></span>
    </Tip>
  );
}

export function SueCell({ v, flags, reason, n }: { v: number | null | undefined; flags?: string | null; reason?: string | null; n?: number | null }) {
  if (!isNum(v)) return <Dash why={reason ?? "SUE not available"} />;
  const list = (flags ?? "").split(",").filter(Boolean);
  return (
    <Tip content={
      <div className="space-y-1">
        <div className="font-semibold">SUE {fmtNumber(v, 2, "international")}</div>
        <div className="text-muted">(EPS this quarter − same quarter last year) ÷ standard deviation of the previous {n ?? 8} YoY changes.</div>
        {list.length ? <ul className="list-disc pl-4 text-warn">{list.map((f) => <li key={f}>{SUE_FLAGS[f] ?? f}</li>)}</ul> : null}
      </div>
    }>
      <span tabIndex={0} className={cn("num cursor-help", v > 0 ? "text-up" : v < 0 ? "text-down" : "")}>
        {v > 0 ? "+" : v < 0 ? "−" : ""}{fmtNumber(Math.abs(v), 2, "international")}
        {list.length ? <sup className="ml-0.5 text-[9px] text-warn">!</sup> : null}
      </span>
    </Tip>
  );
}

/** Header tooltip from the formula catalogue. */
export function FormulaTip({ id, children }: { id: string; children?: ReactNode }) {
  const f = useFormulas()[id];
  if (!f) return <>{children}</>;
  return (
    <div className="max-w-[340px] space-y-1">
      <div className="font-semibold">{f.name}</div>
      <div className="text-muted">{f.meaning}</div>
      <div><span className="text-faint">Formula: </span>{f.formula}</div>
      {f.notes ? <div className="text-faint">{f.notes}</div> : null}
      {children}
    </div>
  );
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Exchange times are IST wall clock without an offset ("2026-10-08T15:40:12"): shown as that clock time. */
export function when(iso: string | null | undefined): string {
  if (!iso) return DASH;
  const m = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/.exec(iso);
  if (!m) return fmtDateTime(iso);
  return `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}, ${m[4]}:${m[5]} IST`;
}

export function day(iso: string | null | undefined): string {
  return iso ? fmtDate(iso) : DASH;
}

export const PCT_TICK = (v: number) => `${v > 0 ? "+" : ""}${fmtNumber(v, Math.abs(v) >= 10 ? 0 : 1, "international")}%`;

export const SERIES = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)"];
