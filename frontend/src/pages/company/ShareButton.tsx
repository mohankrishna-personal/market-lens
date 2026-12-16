import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { ClipboardCopy, FileText, Share2 } from "lucide-react";
import { useState } from "react";
import { ShareMenu } from "@/components/ShareMenu";
import { DropdownMenuItem } from "@/components/ui/dropdown-menu";
import { api } from "@/lib/api";
import { arrow, fmtCrore, fmtNumber, fmtPrice, fmtUnit, isNum } from "@/lib/format";
import { useFormulas } from "@/lib/hooks";
import { isNative, native } from "@/lib/native";
import { companySnapshotSpec } from "@/lib/share/specs";
import type { CompanyHeader, PriceSeries } from "@/lib/types";

/** The short text summary the Share button has always offered (kept as one menu item). */
export function shareText(h: CompanyHeader, names: Record<string, string>): string {
  const symbol = h.nse_symbol ?? h.bse_code ?? h.isin;
  const lines = [`${h.name} (${symbol})`];
  if (isNum(h.price.v)) {
    const chg = h.change_pct?.v;
    lines.push(`Price: ${fmtPrice(h.price.v)}${isNum(chg) ? ` (${arrow(chg)} ${chg > 0 ? "+" : ""}${fmtNumber(chg, 2)}%)` : ""} · ${h.as_of_label ?? ""}`);
  }
  if (isNum(h.market_cap?.v)) lines.push(`Market cap: ${fmtCrore(h.market_cap?.v)}`);
  const ratios = Object.entries(h.key_ratios ?? {}).filter(([, m]) => isNum(m.v)).slice(0, 6)
    .map(([k, m]) => `${names[k] ?? k} ${fmtUnit(m.v, m.unit)}`);
  if (ratios.length) lines.push(ratios.join(" · "));
  if (h.fundamentals_source) lines.push(`Fundamentals: ${h.basis === "S" ? "standalone" : "consolidated"}, source ${h.fundamentals_source}`);
  lines.push("From Market Lens (NSE/BSE end-of-day data). For education and research only. Not investment advice.");
  return lines.join("\n");
}

/**
 * The company header's Share button: the company snapshot as a picture or a PDF (price, key figures, scorecard,
 * red flags, the 52-week range and a one-year price line), the text summary, and the one-page report.
 */
export function ShareButton({ head }: { head: CompanyHeader }) {
  const formulas = useFormulas();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [summary, setSummary] = useState<"idle" | "done" | "failed">("idle");
  const symbol = head.nse_symbol ?? head.bse_symbol ?? head.bse_code ?? head.isin;
  const names = Object.fromEntries(Object.values(formulas).map((f) => [f.id, f.name]));
  const inApp = isNative();

  const spec = async () => {
    try {
      const prices = await qc.fetchQuery({
        queryKey: ["prices", head.isin, "share-daily-adjusted"], staleTime: 5 * 60_000,
        queryFn: () => api<PriceSeries>(`/api/company/${encodeURIComponent(head.isin)}/prices?tf=D&adjusted=true`),
      });
      return companySnapshotSpec(head, names, prices);
    } catch (e) {
      return companySnapshotSpec(head, names, null, e instanceof Error ? e.message : "the request failed");
    }
  };

  const onText = async () => {
    const text = shareText(head, names);
    try {
      if (inApp) await native.shareBlob(new Blob([text], { type: "text/plain" }), `${symbol}_summary.txt`);
      else await navigator.clipboard.writeText(text);
      setSummary("done");
    } catch {
      setSummary("failed");
    }
    setTimeout(() => setSummary("idle"), 2500);
  };

  return (
    <>
      <ShareMenu spec={spec} filename={`${symbol}_snapshot`} what="this company snapshot">
        <DropdownMenuItem onSelect={() => void onText()} title="A few lines of text: price, market cap and key ratios">
          {inApp ? <Share2 className="size-3.5 text-muted" /> : <ClipboardCopy className="size-3.5 text-muted" />}
          {inApp ? "Share text summary" : "Copy text summary"}
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => void navigate({ to: "/report/$id", params: { id: head.isin } })} title="A print-ready A4 page: key numbers, ten years, quarters, scorecard, red flags, shareholding">
          <FileText className="size-3.5 text-muted" />One-page report
        </DropdownMenuItem>
      </ShareMenu>
      {summary !== "idle" ? (
        <span className={summary === "failed" ? "text-[11.5px] text-down" : "text-[11.5px] text-muted"} role="status">
          {summary === "failed" ? "The summary could not be shared" : inApp ? "Summary shared" : "Summary copied"}
        </span>
      ) : null}
    </>
  );
}
