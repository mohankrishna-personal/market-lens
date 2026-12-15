import { AlertTriangle, Hourglass, Inbox } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export function EmptyState({ title, children, icon, action, className }: {
  title: string; children?: ReactNode; icon?: ReactNode; action?: ReactNode; className?: string;
}) {
  return (
    <div className={cn("flex flex-col items-center justify-center gap-2 px-6 py-12 text-center", className)}>
      <div className="flex size-10 items-center justify-center rounded-full bg-surface-2 text-faint">{icon ?? <Inbox className="size-5" />}</div>
      <div className="text-[14px] font-semibold text-ink">{title}</div>
      {children ? <div className="max-w-[520px] text-[12.5px] leading-relaxed text-muted">{children}</div> : null}
      {action ? <div className="mt-1">{action}</div> : null}
    </div>
  );
}

export function ErrorState({ error, retry, className }: { error: unknown; retry?: () => void; className?: string }) {
  const message = error instanceof Error ? error.message : "Something went wrong.";
  return (
    <EmptyState
      className={className}
      icon={<AlertTriangle className="size-5 text-warn" />}
      title="This could not be loaded"
      action={retry ? <Button onClick={retry}>Try again</Button> : undefined}
    >
      {message}
    </EmptyState>
  );
}

/** For features scheduled in a later phase: says so plainly instead of showing a mock screen. */
export function PlannedState({ title, phase, children }: { title: string; phase: number; children?: ReactNode }) {
  return (
    <EmptyState icon={<Hourglass className="size-5" />} title={`${title} arrives in Phase ${phase}`}>
      {children}
    </EmptyState>
  );
}

export function Card({ title, right, children, className, bodyClassName }: {
  title?: ReactNode; right?: ReactNode; children: ReactNode; className?: string; bodyClassName?: string;
}) {
  return (
    <section className={cn("rounded-xl border border-line bg-surface", className)}>
      {title || right ? (
        <header className="flex min-h-9 items-center justify-between gap-3 border-b border-line px-3.5 py-1.5">
          <h3 className="text-[12.5px] font-semibold text-ink">{title}</h3>
          <div className="flex items-center gap-2 text-[11.5px] text-muted">{right}</div>
        </header>
      ) : null}
      <div className={cn("p-3.5", bodyClassName)}>{children}</div>
    </section>
  );
}

export function PageHeader({ title, subtitle, right }: { title: string; subtitle?: ReactNode; right?: ReactNode }) {
  return (
    <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-[18px] font-semibold tracking-tight text-ink">{title}</h1>
        {subtitle ? <div className="mt-0.5 text-[12.5px] text-muted">{subtitle}</div> : null}
      </div>
      {right ? <div className="flex flex-wrap items-center gap-2">{right}</div> : null}
    </div>
  );
}

export function FreshnessChip({ label, date }: { label: string; date?: string | null }) {
  const tone: Record<string, string> = {
    "end-of-day": "bg-info-soft text-ink", delayed: "bg-warn-soft text-warn", imported: "bg-accent-soft text-accent",
    demo: "bg-down-soft text-down", live: "bg-up-soft text-up", "n/a": "bg-surface-3 text-muted",
  };
  const names: Record<string, string> = { "end-of-day": "EOD", delayed: "Delayed", imported: "Imported", demo: "DEMO", live: "Live", "n/a": "n/a" };
  return (
    <span className={cn("inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10.5px] font-semibold uppercase tracking-wide", tone[label] ?? tone["n/a"])}>
      {names[label] ?? label}
      {date ? <span className="font-medium normal-case tracking-normal">{date}</span> : null}
    </span>
  );
}
