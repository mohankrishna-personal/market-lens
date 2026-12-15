import { ExternalLink as ExternalIcon } from "lucide-react";
import type { ReactNode } from "react";
import { isNative, native } from "@/lib/native";
import { cn } from "@/lib/utils";

const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

/** A link that leaves the app: the default browser in the Mac app, a new tab in a browser. Only http(s) addresses are linked. */
export function OutsideLink({ href, children, className, title }: { href: string; children: ReactNode; className?: string; title?: string }) {
  if (!/^https?:\/\//i.test(href)) return <span className={className}>{children}</span>;
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      title={title ?? href}
      className={cn("inline-flex items-baseline gap-1 text-accent hover:underline", className)}
      onClick={(e) => {
        if (!isNative()) return;
        e.preventDefault();
        void native.openExternal(href);
      }}
    >
      <span>{children}</span>
      <ExternalIcon className="size-3 shrink-0 self-center" aria-hidden />
      <span className="sr-only"> (opens outside Market Lens)</span>
    </a>
  );
}

/** "2026-12-14" -> "Mon"; worked out in UTC so the local time zone cannot shift the day. */
export function weekday(day: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day);
  if (!m) return "";
  return WEEKDAYS[new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]))).getUTCDay()];
}

/** The clock time printed in an exchange timestamp ("2026-12-14T20:06:30+05:30" -> "20:06"). It is already IST. */
export function clock(at: string | null | undefined): string | null {
  const m = /^\d{4}-\d{2}-\d{2}T(\d{2}:\d{2})/.exec(at ?? "");
  return m ? m[1] : null;
}
