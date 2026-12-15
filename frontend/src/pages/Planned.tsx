import { useLocation } from "@tanstack/react-router";
import { PageHeader, PlannedState } from "@/components/States";
import { NAV } from "@/lib/nav";

/** Honest placeholder for a page whose phase has not been built yet. No mock screens. */
export function Planned() {
  const { pathname } = useLocation();
  const item = NAV.find((n) => n.path !== "/" && pathname.startsWith(n.path));
  if (!item) return null;
  return (
    <div className="p-4">
      <PageHeader title={item.title} />
      <div className="rounded-xl border border-dashed border-line-strong bg-surface">
        <PlannedState title={item.title} phase={item.phase ?? 2}>
          <p>{item.summary}</p>
          <p className="mt-2 text-faint">Nothing is shown here until it works with real data.</p>
        </PlannedState>
      </div>
    </div>
  );
}
