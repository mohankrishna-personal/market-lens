import { ShieldAlert } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Tip } from "@/components/ui/tooltip";
import { DASH, fmtMoney, fmtPct, fmtRate, isNum } from "@/lib/format";
import { cn } from "@/lib/utils";

export const KIND_LABELS: Record<string, string> = {
  buy: "Buy", sell: "Sell", opening: "Opening balance", bonus: "Bonus shares", split: "Split", dividend: "Dividend",
};

export const SOURCE_LABELS: Record<string, string> = {
  manual: "Entered by hand", "import:zerodha": "Zerodha tradebook", "import:groww": "Groww order history", "import:upstox": "Upstox trade book",
  "import:file": "Imported file", "import:contract_note": "Contract note", "import:cas": "CAS statement",
};

/** A missing number: "—" with the reason on hover. */
export function Missing({ reason }: { reason?: string | null }) {
  return reason ? (
    <Tip content={reason}><span className="cursor-help text-faint">{DASH}</span></Tip>
  ) : <span className="text-faint">{DASH}</span>;
}

/** A rupee amount coloured by sign (the sign is always written too). */
export function Money({ v, signed, colored, reason, className, paise }: {
  v: number | null | undefined; signed?: boolean; colored?: boolean; reason?: string | null; className?: string; paise?: boolean;
}) {
  if (!isNum(v)) return <Missing reason={reason} />;
  return (
    <span className={cn("num", colored && (v > 0 ? "text-up" : v < 0 ? "text-down" : ""), className)}>{fmtMoney(v, { signed, paise })}</span>
  );
}

export function Pct({ v, rate, colored = true, reason, decimals = 1 }: {
  v: number | null | undefined; rate?: boolean; colored?: boolean; reason?: string | null; decimals?: number;
}) {
  if (!isNum(v)) return <Missing reason={reason} />;
  const x = rate ? v * 100 : v;
  return <span className={cn("num", colored && (x > 0 ? "text-up" : x < 0 ? "text-down" : ""))}>{rate ? fmtRate(v, decimals) : fmtPct(x, decimals, true)}</span>;
}

export function Stat({ label, children, hint, tip }: { label: string; children: ReactNode; hint?: ReactNode; tip?: ReactNode }) {
  const head = <div className="text-[11px] font-medium uppercase tracking-wide text-muted">{label}</div>;
  return (
    <div className="min-w-[128px] flex-1 rounded-lg border border-line bg-surface px-3 py-2">
      {tip ? <Tip content={tip}><div className="cursor-help">{head}</div></Tip> : head}
      <div className="mt-0.5 text-[17px] font-semibold tracking-tight text-ink">{children}</div>
      {hint ? <div className="mt-0.5 text-[11px] leading-snug text-faint">{hint}</div> : null}
    </div>
  );
}

/** Spec 6.14: a clear warning before personal portfolio data leaves the app as a file. */
export function PersonalExportDialog({ open, onOpenChange, what, onConfirm, busy }: {
  open: boolean; onOpenChange: (v: boolean) => void; what: string; onConfirm: () => void; busy?: boolean;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title="Export personal data?">
        <div className="flex gap-3 text-[12.5px] leading-relaxed text-muted">
          <ShieldAlert className="mt-0.5 size-5 shrink-0 text-warn" />
          <div>
            <p>{what} contains your holdings, trades, amounts and gains. Once saved, the file is outside Market Lens: anyone who can open it can read it.</p>
            <p className="mt-2">Keep it somewhere private, and think twice before emailing it or putting it in a shared folder.</p>
          </div>
        </div>
        <div className="mt-4 flex justify-end gap-2">
          <Button onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button variant="primary" disabled={busy} onClick={onConfirm}>Export</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

export const TERM_LABEL: Record<string, string> = { short: "Short term", long: "Long term", intraday: "Intraday", unmatched: "No purchase recorded" };
export const ASSET_SHORT: Record<string, string> = { equity: "Shares", equity_fund: "Equity fund", other_fund: "Other fund" };
