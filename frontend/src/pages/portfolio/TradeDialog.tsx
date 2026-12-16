import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { api, patch, post, qs } from "@/lib/api";
import type { PortfolioTxn, SearchResult } from "@/lib/types";
import { cn } from "@/lib/utils";
import { KIND_LABELS } from "./shared";

/** Type a company name, symbol, BSE code or ISIN (a mutual fund's INF… ISIN also works). */
export function SecurityPicker({ value, label, onChange }: { value: string; label: string; onChange: (isin: string, label: string) => void }) {
  const [text, setText] = useState(label);
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  useEffect(() => setText(label), [label]);
  useEffect(() => {
    const t = setTimeout(() => setQ(text.trim()), 150);
    return () => clearTimeout(t);
  }, [text]);
  const res = useQuery({ queryKey: ["search", q], queryFn: () => api<SearchResult>(`/api/search${qs({ q })}`), enabled: open && q.length > 0 });
  const hits = (res.data?.securities ?? []).slice(0, 7);
  const fund = /^INF[0-9A-Z]{9}$/i.test(text.trim());
  return (
    <div className="relative">
      <Input value={text} placeholder="Company, symbol, ISIN or fund ISIN" aria-label="Security"
        onChange={(e) => { setText(e.target.value); setOpen(true); if (/^IN[EF][0-9A-Z]{9}$/i.test(e.target.value.trim())) onChange(e.target.value.trim().toUpperCase(), e.target.value.trim().toUpperCase()); }}
        onFocus={() => setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)} />
      {open && (hits.length || fund) ? (
        <ul className="absolute z-[70] mt-1 max-h-60 w-full overflow-auto rounded-md border border-line-strong bg-surface py-1 shadow-pop" role="listbox">
          {fund ? <li className="px-2.5 py-1 text-[12px] text-muted">Mutual fund ISIN {text.trim().toUpperCase()}: valued with AMFI's NAV</li> : null}
          {hits.map((h) => (
            <li key={h.isin}>
              <button type="button" role="option" aria-selected={h.isin === value} onMouseDown={(e) => e.preventDefault()}
                onClick={() => { const l = `${h.symbol ?? h.isin} · ${h.name}`; setText(l); onChange(h.isin, l); setOpen(false); }}
                className={cn("flex w-full items-center justify-between gap-2 px-2.5 py-1 text-left text-[12.5px] hover:bg-surface-2", h.isin === value && "bg-accent-soft")}>
                <span className="font-medium text-ink">{h.symbol ?? h.isin}</span><span className="truncate text-muted">{h.name}</span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

export function Field({ label, hint, children, className }: { label: string; hint?: string; children: React.ReactNode; className?: string }) {
  return (
    <label className={cn("block", className)}>
      <span className="mb-1 block text-[11.5px] font-medium text-muted">{label}</span>
      {children}
      {hint ? <span className="mt-0.5 block text-[11px] text-faint">{hint}</span> : null}
    </label>
  );
}

const today = () => new Date().toISOString().slice(0, 10);

export function TradeDialog({ open, onOpenChange, portfolioId, editing }: {
  open: boolean; onOpenChange: (v: boolean) => void; portfolioId: number; editing?: PortfolioTxn | null;
}) {
  const qc = useQueryClient();
  const [isin, setIsin] = useState("");
  const [label, setLabel] = useState("");
  const [kind, setKind] = useState<PortfolioTxn["kind"]>("buy");
  const [d, setD] = useState(today());
  const [qty, setQty] = useState("");
  const [price, setPrice] = useState("");
  const [charges, setCharges] = useState("");
  const [stt, setStt] = useState("");
  const [note, setNote] = useState("");
  const [asset, setAsset] = useState("");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!open) return;
    setError(null);
    setIsin(editing?.isin ?? "");
    setLabel(editing ? `${editing.symbol} · ${editing.name ?? ""}` : "");
    setKind(editing?.kind ?? "buy");
    setD(editing?.trade_date ?? today());
    setQty(editing?.quantity ?? "");
    setPrice(editing?.price ?? "");
    setCharges(editing && editing.charges !== "0" ? editing.charges : "");
    setStt(editing && editing.stt !== "0" ? editing.stt : "");
    setNote(editing?.note ?? "");
    setAsset(editing && editing.isin.startsWith("INF") ? editing.asset : "");
  }, [open, editing]);
  const save = useMutation({
    mutationFn: () => {
      const body = { isin, kind, trade_date: d, quantity: kind === "dividend" ? "1" : qty, price: price || null, charges: charges || "0", stt: stt || "0",
        note: note || null, ...(asset ? { asset } : {}) };
      return editing ? patch(`/api/portfolios/${portfolioId}/transactions/${editing.id}`, body) : post(`/api/portfolios/${portfolioId}/transactions`, body);
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["portfolio"] });
      void qc.invalidateQueries({ queryKey: ["portfolios"] });
      onOpenChange(false);
    },
    onError: (e) => setError(e instanceof Error ? e.message : "Could not save."),
  });
  const priceLabel = kind === "dividend" ? "Amount received (₹)" : kind === "opening" ? "Cost per share (if known)" : "Price per share (₹)";
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={editing ? "Edit transaction" : "Add a transaction"} description="Kept on this Mac only. Splits and bonuses in the exchange's records are applied for you.">
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
          <Field label="Security"><SecurityPicker value={isin} label={label} onChange={(i, l) => { setIsin(i); setLabel(l); }} /></Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Kind">
              <Select value={kind} onChange={(e) => setKind(e.target.value as PortfolioTxn["kind"])} aria-label="Kind" className="w-full">
                {Object.entries(KIND_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </Select>
            </Field>
            <Field label="Date"><Input type="date" value={d} max={today()} onChange={(e) => setD(e.target.value)} aria-label="Date" /></Field>
          </div>
          {kind === "split" ? (
            <Field label="New shares for each old share" hint="For example 2 for a face-value split from ₹10 to ₹5. Only needed when the exchange's records miss it.">
              <Input inputMode="decimal" value={qty} onChange={(e) => setQty(e.target.value)} aria-label="Split ratio" />
            </Field>
          ) : (
            <div className="grid grid-cols-2 gap-3">
              {kind !== "dividend" ? (
                <Field label={kind === "bonus" ? "Bonus shares received" : "Quantity"}>
                  <Input inputMode="decimal" value={qty} onChange={(e) => setQty(e.target.value)} aria-label="Quantity" />
                </Field>
              ) : null}
              {kind !== "bonus" ? (
                <Field label={priceLabel} hint={kind === "opening" ? "Leave empty if unknown: gains then show —." : undefined}>
                  <Input inputMode="decimal" value={price} onChange={(e) => setPrice(e.target.value)} aria-label={priceLabel} />
                </Field>
              ) : null}
            </div>
          )}
          {kind === "buy" || kind === "sell" ? (
            <div className="grid grid-cols-2 gap-3">
              <Field label="All charges (₹)" hint="Brokerage, STT, stamp duty, exchange, SEBI, GST, DP: from the contract note.">
                <Input inputMode="decimal" value={charges} onChange={(e) => setCharges(e.target.value)} aria-label="Charges" />
              </Field>
              <Field label="of which STT (₹)" hint="Kept apart: STT is not deductible for capital gains.">
                <Input inputMode="decimal" value={stt} onChange={(e) => setStt(e.target.value)} aria-label="STT" />
              </Field>
            </div>
          ) : null}
          {isin.startsWith("INF") ? (
            <Field label="Fund type (for tax)" hint="Automatic uses AMFI's scheme category: equity schemes, Nifty/Sensex index funds and ETFs, ELSS, arbitrage, aggressive hybrid and equity savings count as equity-oriented.">
              <Select value={asset} onChange={(e) => setAsset(e.target.value)} aria-label="Fund type" className="w-full">
                <option value="">Automatic</option>
                <option value="equity_fund">Equity-oriented fund (taxed like shares)</option>
                <option value="other_fund">Other fund (debt, gold, overseas…)</option>
                <option value="equity">Listed equity ETF</option>
              </Select>
            </Field>
          ) : null}
          <Field label="Note"><Input value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} aria-label="Note" /></Field>
          {error ? <div className="rounded-md bg-down-soft px-2.5 py-1.5 text-[12px] text-down" role="alert">{error}</div> : null}
          <div className="flex justify-end gap-2 pt-1">
            <Button type="button" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="submit" variant="primary" disabled={!isin || save.isPending}>{editing ? "Save" : "Add"}</Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
