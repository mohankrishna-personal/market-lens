import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { ArrowLeft, ArrowRight, ArrowUpDown, CalendarRange, CircleHelp, LayoutDashboard, Loader2, SlidersHorizontal, Sparkles, Square, Star, Table2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { StockPicker } from "@/components/StockPicker";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Segmented } from "@/components/ui/segmented";
import { Select } from "@/components/ui/select";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Tip } from "@/components/ui/tooltip";
import { api, del, post, put, qs } from "@/lib/api";
import { fmtDate, fmtNumber } from "@/lib/format";
import { useLocalState } from "@/lib/hooks";
import { cn } from "@/lib/utils";
import { CHANGES, countFilters, direction, filterCompanies, type GridFilters, latestRead, NO_FILTERS, ROWS, type SortKey, sortCompanies, summarise } from "./gridLogic";
import { HowToUse } from "./GuidanceHelp";
import { ChangeTag, MARK } from "./GuidanceTag";
import { markWords, useJob } from "./shared";
import type { AiJob, GridCell, GridChange, GridCompany, GridRow, GridStatement, GuidanceGridData, QueueResult } from "./types";

const SHOWN = 4;                                             // quarters on screen at once
const TINT: Partial<Record<GridChange, string>> = { raised: "bg-up-soft/60 shadow-[inset_2px_0_0_var(--up-fill)]", lowered: "bg-down-soft/60 shadow-[inset_2px_0_0_var(--down-fill)]" };
const EDGE = { up: "var(--up-fill)", down: "var(--down-fill)", mixed: "var(--warn)", flat: "var(--border-strong)" };
const edgeStyle = (c: GridCompany, q: number) => ({ boxShadow: `inset 3px 0 0 ${EDGE[direction(c, q)]}` });

/** Why the tag is what it is, in a sentence. */
export function explain(c: GridCell): string {
  if (c.said) return `Management said so on this call (p. ${c.said.page}): “${c.said.sentence}”${c.change === "maintained" && c.earlier && c.earlier !== c.text ? ` The last figure read here was ${c.earlier} (${c.against}).` : ""}`;
  const was = c.earlier && c.against ? `${c.against}: ${c.earlier}` : "";
  const note = c.why ? ` ${c.why}.` : "";
  if (c.change === "new") return was ? `First figure of this kind. ${was} was a different kind of figure.${note}` : "No earlier call read here gave this figure.";
  if (c.change) return `${was}, now ${c.text}.${c.rolled ? " The two are for different financial years." : ""}${note}`;
  return c.text ? "The first call read, so there is nothing to compare it with." : "Management gave a direction but no figure.";
}

function Hover({ cell, where }: { cell: GridCell; where: string }) {
  return (
    <div className="max-w-[360px] space-y-1.5">
      <div className="font-semibold">{where}: {cell.text || "in words only"} {cell.suffix}{cell.year ? <span className="font-normal text-muted"> for {cell.year}</span> : cell.period_said ? <span className="font-normal text-muted"> ({cell.period_said})</span> : null}</div>
      <div className="text-muted">“{cell.sentence}”</div>
      <div className="text-faint">{explain(cell)}</div>
      <div className="text-faint">{cell.speaker ?? "Management"}, p. {cell.page}. Click for {cell.statements.length > 1 ? `all ${cell.statements.length} statements` : "the full statement"}.</div>
    </div>
  );
}

function Cell({ cell, where, onOpen, unread }: { cell: GridCell | null; where: string; onOpen: () => void; unread: string | null }) {
  if (!cell) return <span className="dash cursor-default text-faint" title={unread ?? "No company-wide figure or direction was found in this call"}>—</span>;
  return (
    <Tip side="bottom" content={<Hover cell={cell} where={where} />}>
      <button type="button" onClick={onOpen} aria-label={`${where}: ${[cell.text || "in words only", cell.suffix].filter(Boolean).join(" ")}${cell.change ? `, ${MARK[cell.change].label.toLowerCase()}` : ""}. Show what was said`}
        className="flex h-full w-full min-w-0 items-center justify-end gap-1 px-1.5 text-right hover:underline hover:decoration-dotted hover:underline-offset-4">
        {cell.others.length ? <span className="num text-[10.5px] text-accent" title={`${cell.others.length} other figure${cell.others.length > 1 ? "s" : ""} on this call`}>+{cell.others.length}</span> : null}
        {(cell.horizon === "next" || cell.horizon === "quarter") && cell.text ? <span className="num shrink-0 rounded bg-surface-3 px-1 text-[9.5px] text-muted" title={cell.horizon === "next" ? "For the year after this one" : "For one quarter only"}>{cell.horizon === "next" ? cell.year ?? "next yr" : "1 qtr"}</span> : null}
        {cell.horizon === "long" && cell.text ? <CalendarRange className="size-3 shrink-0 text-muted" aria-label="A target for several years ahead" /> : null}
        <span className={cn("truncate text-[12px]", cell.text ? "font-semibold" : "italic text-muted", cell.change === "raised" ? "text-up" : cell.change === "lowered" ? "text-down" : "text-ink")}>
          {cell.text || "in words"}{cell.suffix ? <span className="font-medium"> {cell.suffix.split(",")[0]}</span> : null}
        </span>
        {cell.basis === "S" ? <span className="shrink-0 rounded bg-warn-soft px-1 text-[9.5px] font-semibold text-warn" title="Stand-alone: the parent company without its subsidiaries">S</span> : null}
        {cell.change ? <ChangeTag change={cell.change} /> : null}
      </button>
    </Tip>
  );
}

function StatementRow({ s, docId }: { s: GridStatement; docId: string }) {
  return (
    <li className="space-y-0.5 border-b border-line pb-2.5 last:border-0 last:pb-0">
      <div className="flex flex-wrap items-baseline gap-x-2 text-[12.5px]">
        <span className="font-semibold text-ink">{s.text || "In words"}{s.approx && s.figure ? <span className="font-normal text-muted"> (usually {s.figure.bound === "min" ? `${s.figure.low}% or more` : `about ${s.figure.low}-${s.figure.high}%`})</span> : null}</span>
        <span className="text-muted">{s.label}{s.year ? `, ${s.year}` : s.period_said ? `, “${s.period_said}”` : ""}{s.horizon === "long" ? ", several years ahead" : ""}{s.basis ? `, ${s.basis === "S" ? "stand-alone" : "consolidated"}` : ""}</span>
        {s.not_committed ? <span className="text-[11.5px] text-warn">not a commitment</span> : null}
      </div>
      <p className="text-[12.5px] leading-relaxed text-ink">“{s.sentence}{s.after ? <span className="text-faint"> {s.after}</span> : null}”</p>
      <div className="text-[11.5px] text-muted">{s.speaker ?? "Management"} · <Link to="/documents" search={{ doc: docId, page: s.page, q: markWords(s.sentence) || undefined, from: "guidance" }} className="text-accent hover:underline">page {s.page} of the transcript</Link></div>
    </li>
  );
}

interface Opened { company: GridCompany; row: GridRow; q: number }

function CellDialog({ at, period, onClose }: { at: Opened | null; period: string; onClose: () => void }) {
  const cell = at ? at.company.rows[at.row][at.q] : null;
  const docId = at?.company.calls[at.q]?.doc_id;
  return (
    <Dialog open={Boolean(cell)} onOpenChange={(o) => { if (!o) onClose(); }}>
      {cell && at && docId ? (
        <DialogContent title={`${at.company.name}: ${ROWS.find((r) => r.key === at.row)?.label.toLowerCase()} guidance, ${period} call`} className="w-[min(94vw,640px)]">
          <div className="mb-3 flex flex-wrap items-center gap-2 rounded-lg bg-surface-2 px-3 py-2 text-[12.5px]">
            <span className="text-[15px] font-semibold text-ink">{cell.text || "In words only"} {cell.suffix}</span>
            {cell.change ? <ChangeTag change={cell.change} /> : null}
            <span className="w-full text-muted">{explain(cell)}</span>
          </div>
          <ul className="space-y-2.5">{cell.statements.map((s, i) => <StatementRow key={i} s={s} docId={docId} />)}</ul>
          <div className="mt-3 flex justify-between gap-2 border-t border-line pt-2.5 text-[11.5px] text-muted">
            <span>Only statements about the whole company are used here.</span>
            <Link to="/guidance" search={{ company: at.company.symbol ?? at.company.isin }} className="shrink-0 text-accent hover:underline">Everything they said</Link>
          </div>
        </DialogContent>
      ) : null}
    </Dialog>
  );
}

function StarButton({ c, onStar }: { c: GridCompany; onStar: (c: GridCompany) => void }) {
  return (
    <button type="button" onClick={() => onStar(c)} aria-pressed={c.starred} aria-label={`${c.starred ? "Remove" : "Add"} ${c.name} ${c.starred ? "from" : "to"} the shortlist`} className="shrink-0 rounded p-0.5 hover:bg-surface-3">
      <Star className={cn("size-3.5", c.starred ? "fill-[var(--warn)] text-[var(--warn)]" : "text-faint")} />
    </button>
  );
}

function CompanyName({ c, onStar }: { c: GridCompany; onStar: (c: GridCompany) => void }) {
  return (
    <div className="flex min-w-0 items-center gap-1.5">
      <Link to="/guidance" search={{ company: c.symbol ?? c.isin }} className="min-w-0 flex-1 truncate text-[12.5px] font-semibold text-accent hover:underline" title={`${c.name}: everything management said, topic by topic`}>
        {c.name.replace(/\s+(limited|ltd\.?)$/i, "")}
      </Link>
      <StarButton c={c} onStar={onStar} />
    </div>
  );
}

const unreadNote = (c: GridCompany, q: number) => (!c.calls[q] ? "No transcript of this call is in your library" : !c.calls[q]?.read ? "This call has not been read yet" : null);

function SortHead({ label, k, sort, onSort }: { label: string; k: SortKey; sort: SortKey; onSort: (k: SortKey) => void }) {
  return (
    <button type="button" onClick={() => onSort(sort === k ? "az" : k)} aria-pressed={sort === k} title={`Sort by ${label.toLowerCase()} guidance, highest first`}
      className={cn("inline-flex items-center gap-0.5 rounded border px-1.5 py-0.5 text-[10px] font-medium normal-case", sort === k ? "border-accent text-accent" : "border-line text-muted hover:text-ink")}>
      {label}<ArrowUpDown className="size-2.5" />
    </button>
  );
}

/** Three rows a company (sales, margin, profit), one column a quarter. */
function AllQuarters({ d, companies, visible, sort, onSort, onOpen, onStar }: {
  d: GuidanceGridData; companies: GridCompany[]; visible: number[]; sort: SortKey; onSort: (k: SortKey) => void; onOpen: (o: Opened) => void; onStar: (c: GridCompany) => void;
}) {
  const last = visible[visible.length - 1];
  return (
    <table className="w-full table-fixed border-separate border-spacing-0 text-left" aria-label="Guidance by company and quarter" style={{ minWidth: 250 + visible.length * 215 }}>
      <thead className="sticky top-0 z-20 bg-surface-2 text-[11px] font-semibold uppercase tracking-wide text-muted">
        <tr>
          <th className="sticky left-0 z-30 w-[172px] border-b border-line-strong bg-surface-2 px-3 py-2">Company</th>
          <th className="w-[54px] border-b border-line-strong px-2 py-2">Metric</th>
          {visible.map((q) => (
            <th key={d.quarters[q].period_end} className="border-b border-l border-line-strong px-2 py-1.5 text-center">
              <div className="num text-ink">{d.quarters[q].period}</div>
              <div className="mt-1 flex justify-center gap-1">{ROWS.map((r) => <SortHead key={r.key} label={r.label} k={`${r.key}:${q}`} sort={sort} onSort={onSort} />)}</div>
            </th>
          ))}
        </tr>
      </thead>
      {companies.map((c) => (
        <tbody key={c.isin}>
          {ROWS.map((r, i) => {
            const edge = i === ROWS.length - 1 ? "border-b-2 border-b-line-strong" : "border-b border-b-line";
            return (
              <tr key={r.key}>
                {i === 0 ? (
                  <th scope="rowgroup" rowSpan={3} style={edgeStyle(c, last)} className="sticky left-0 z-10 border-b-2 border-b-line-strong bg-surface pl-3 pr-2 align-middle">
                    <CompanyName c={c} onStar={onStar} />
                    <div className="truncate text-[10.5px] font-normal text-faint">{c.symbol}{c.unread ? ` · ${c.unread} call${c.unread > 1 ? "s" : ""} not read` : ""}</div>
                  </th>
                ) : null}
                <th scope="row" className={cn("px-2 text-[11.5px] font-normal italic text-muted", edge)}>{r.label}</th>
                {visible.map((q) => {
                  const cell = c.rows[r.key][q];
                  return (
                    <td key={d.quarters[q].period_end} className={cn("h-[31px] border-l border-l-line p-0 text-right", !cell && "pr-3", edge, cell?.change && TINT[cell.change])}>
                      <Cell cell={cell} where={`${c.symbol ?? c.name} ${r.label.toLowerCase()}, ${d.quarters[q].period} call`} unread={unreadNote(c, q)} onOpen={() => onOpen({ company: c, row: r.key, q })} />
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      ))}
    </table>
  );
}

/** One line a company: the chosen quarter only. */
function OneQuarter({ d, companies, q, sort, onSort, onOpen, onStar }: {
  d: GuidanceGridData; companies: GridCompany[]; q: number; sort: SortKey; onSort: (k: SortKey) => void; onOpen: (o: Opened) => void; onStar: (c: GridCompany) => void;
}) {
  return (
    <table className="w-full table-fixed border-separate border-spacing-0 text-left" aria-label={`Guidance on the ${d.quarters[q].period} calls`} style={{ minWidth: 860 }}>
      <thead className="sticky top-0 z-20 bg-surface-2 text-[11px] font-semibold uppercase tracking-wide text-muted">
        <tr>
          <th className="sticky left-0 z-30 w-[230px] border-b border-line-strong bg-surface-2 px-3 py-2">Company</th>
          {ROWS.map((r) => <th key={r.key} className="border-b border-l border-line-strong px-2 py-2 text-center"><SortHead label={r.label} k={`${r.key}:${q}`} sort={sort} onSort={onSort} /></th>)}
          <th className="w-[110px] border-b border-l border-line-strong px-3 py-2 text-right">Filed</th>
        </tr>
      </thead>
      <tbody>
        {companies.map((c) => (
          <tr key={c.isin}>
            <th scope="row" style={edgeStyle(c, q)} className="sticky left-0 z-10 h-[34px] border-b border-b-line bg-surface pl-3 pr-2"><CompanyName c={c} onStar={onStar} /></th>
            {ROWS.map((r) => {
              const cell = c.rows[r.key][q];
              return (
                <td key={r.key} className={cn("h-[34px] border-b border-l border-b-line border-l-line p-0 text-right", !cell && "pr-3", cell?.change && TINT[cell.change])}>
                  <Cell cell={cell} where={`${c.symbol ?? c.name} ${r.label.toLowerCase()}, ${d.quarters[q].period} call`} unread={unreadNote(c, q)} onOpen={() => onOpen({ company: c, row: r.key, q })} />
                </td>
              );
            })}
            <td className="num border-b border-l border-b-line border-l-line px-3 text-right text-[11.5px] text-muted">{c.calls[q]?.published_at ? fmtDate(c.calls[q]?.published_at) : "—"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** The quarter at a glance: how many raised and lowered, and who. */
function GuidanceDashboard({ d, companies, q, onOpen, onPick }: {
  d: GuidanceGridData; companies: GridCompany[]; q: number; onOpen: (o: Opened) => void; onPick: (change: GridChange, metric: GridFilters["metric"]) => void;
}) {
  const s = useMemo(() => summarise(companies, q), [companies, q]);
  const period = d.quarters[q].period;
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {CHANGES.map((c) => (
          <button key={c.key} type="button" onClick={() => onPick(c.key, "any")} className="rounded-xl border border-line bg-surface p-3 text-left hover:border-accent" title={`Show these companies in the grid`}>
            <div className="flex items-center justify-between"><ChangeTag change={c.key} /><span className="text-[11px] text-faint">{period}</span></div>
            <div className="num mt-1.5 text-[22px] font-semibold text-ink">{s.companies[c.key].length}</div>
            <div className="text-[11.5px] text-muted">{s.companies[c.key].length === 1 ? "company" : "companies"}</div>
          </button>
        ))}
      </div>
      <div className="grid gap-3 lg:grid-cols-2">
        {(["raised", "lowered"] as const).map((k) => (
          <Card key={k} title={`${MARK[k].label} on the ${period} call`} right={<span>{s.companies[k].length} of {s.read} read</span>} bodyClassName="p-0">
            {s.companies[k].length ? (
              <ul className="divide-y divide-line">
                {s.companies[k].map(({ company, cells }) => (
                  <li key={company.isin} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3.5 py-2">
                    <Link to="/guidance" search={{ company: company.symbol ?? company.isin }} className="w-[170px] truncate text-[12.5px] font-semibold text-accent hover:underline" title={company.name}>{company.name.replace(/\s+(limited|ltd\.?)$/i, "")}</Link>
                    {cells.map(({ row, cell }) => (
                      <Tip key={row} content={<Hover cell={cell} where={`${ROWS.find((r) => r.key === row)?.label}, ${period} call`} />}>
                        <button type="button" onClick={() => onOpen({ company, row, q })} className="text-[12px] text-ink hover:underline">
                          <span className="text-muted">{ROWS.find((r) => r.key === row)?.label} </span>
                          {cell.earlier && !cell.said ? <span className="text-faint">{cell.earlier} → </span> : null}
                          <span className={cn("font-semibold", k === "raised" ? "text-up" : "text-down")}>{cell.text || "in words"} {cell.suffix}</span>
                        </button>
                      </Tip>
                    ))}
                  </li>
                ))}
              </ul>
            ) : <div className="px-3.5 py-5 text-center text-[12.5px] text-muted">None among the calls read.</div>}
          </Card>
        ))}
      </div>
      <div className="grid gap-3 lg:grid-cols-2">
        <Card title="By metric" right={<span>{period} calls</span>} bodyClassName="p-0">
          <table className="w-full text-[12.5px]" aria-label="Changes by metric">
            <thead className="border-b border-line text-[11px] text-faint"><tr><th className="px-3.5 py-1.5 text-left font-medium">Metric</th>{CHANGES.map((c) => <th key={c.key} className="px-2 py-1.5 text-right font-medium">{c.label}</th>)}</tr></thead>
            <tbody>
              {ROWS.map((r) => (
                <tr key={r.key} className="border-b border-line last:border-0">
                  <td className="px-3.5 py-1.5 text-ink">{r.label}</td>
                  {CHANGES.map((c) => (
                    <td key={c.key} className="num px-2 py-1.5 text-right">
                      {s.counts[r.key][c.key] ? <button type="button" onClick={() => onPick(c.key, r.key)} className="text-accent hover:underline">{s.counts[r.key][c.key]}</button> : <span className="text-faint">0</span>}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
        <Card title="Coverage" right={<span>{period} calls</span>}>
          <div className="space-y-1.5 text-[12.5px] text-muted">
            <div><span className="num font-semibold text-ink">{s.read}</span> of <span className="num">{companies.length}</span> companies' calls read; <span className="num font-semibold text-ink">{s.spoke}</span> gave a company-wide figure for sales, margin or profit.</div>
            {s.silent.length ? <div>No figure found: {s.silent.slice(0, 12).map((c) => c.symbol ?? c.name).join(", ")}{s.silent.length > 12 ? ` and ${s.silent.length - 12} more` : ""}. Many managements give none, and the AI can also miss one.</div> : null}
          </div>
        </Card>
      </div>
    </div>
  );
}

function Filters({ value, onChange, sectors, period }: { value: GridFilters; onChange: (f: GridFilters) => void; sectors: string[]; period: string }) {
  const n = countFilters(value);
  const toggle = (k: GridChange) => onChange({ ...value, changes: value.changes.includes(k) ? value.changes.filter((x) => x !== k) : [...value.changes, k] });
  return (
    <Popover>
      <PopoverTrigger asChild><Button size="sm" className={cn(n && "border-accent text-accent")}><SlidersHorizontal />Filters{n ? ` (${n})` : ""}</Button></PopoverTrigger>
      <PopoverContent className="w-[290px] space-y-3 text-[12.5px]" aria-label="Filters">
        <div>
          <div className="mb-1 font-medium text-ink">Changed on the {period} call</div>
          <div className="flex flex-wrap gap-1.5">
            {CHANGES.map((c) => (
              <button key={c.key} type="button" aria-pressed={value.changes.includes(c.key)} onClick={() => toggle(c.key)}
                className={cn("h-7 rounded-md border px-2 text-[12px]", value.changes.includes(c.key) ? "border-accent bg-accent-soft text-accent" : "border-line-strong text-muted hover:text-ink")}>{c.mark} {c.label}</button>
            ))}
          </div>
        </div>
        <label className="flex items-center justify-between gap-2 text-ink">Metric
          <Select value={value.metric} onChange={(e) => onChange({ ...value, metric: e.target.value as GridFilters["metric"] })} className="w-40" aria-label="Metric">
            <option value="any">Any</option>{ROWS.map((r) => <option key={r.key} value={r.key}>{r.label}</option>)}
          </Select>
        </label>
        <label className="flex items-center justify-between gap-2 text-ink">Sector
          <Select value={value.sector} onChange={(e) => onChange({ ...value, sector: e.target.value })} className="w-40" aria-label="Sector">
            <option value="">Any</option>{sectors.map((s) => <option key={s} value={s}>{s}</option>)}
          </Select>
        </label>
        <label className="flex items-center justify-between gap-2 text-ink">Only companies that gave a figure<Switch checked={value.figuresOnly} onCheckedChange={(v) => onChange({ ...value, figuresOnly: v })} label="Only companies that gave a figure" /></label>
        <Button size="sm" variant="ghost" disabled={!n} onClick={() => onChange(NO_FILTERS)}>Clear filters</Button>
      </PopoverContent>
    </Popover>
  );
}

/** Reading a whole list in the background: how far it is, how to stop it, and what went wrong at the end. */
function ReadingQueue({ d, unread }: { d: GuidanceGridData; unread: number }) {
  const qc = useQueryClient();
  const [jobId, setJobId] = useState<string | null>(d.queue?.id ?? null);
  const [ended, setEnded] = useState<QueueResult | null>(null);
  useEffect(() => { if (d.queue?.id) setJobId(d.queue.id); }, [d.queue?.id]);
  const job = useJob<QueueResult>(jobId);
  const j = job.data;
  const step = j?.progress?.match(/^(.*?) \((\d+) of \d+\)/)?.[2];
  useEffect(() => { if (step) void qc.invalidateQueries({ queryKey: ["guidance", "grid"] }); }, [step, qc]);          // a company was finished
  useEffect(() => {
    if (!j || j.status === "running") return;
    if (j.result) setEnded(j.result);
    if (j.status === "done") setJobId(null);
    void qc.invalidateQueries({ queryKey: ["guidance"] });
  }, [j, qc]);
  const start = useMutation({
    mutationFn: () => post<AiJob<QueueResult>>("/api/guidance/queue", { source: d.list, quarters: 5 }),
    onMutate: () => setEnded(null), onSuccess: (x) => setJobId(x.id),
  });
  const stop = useMutation({ mutationFn: () => post("/api/guidance/queue/stop") });
  const running = Boolean(jobId) && (!j || j.status === "running");
  const never = d.companies.filter((c) => !c.read && !c.none_on).length;
  const none = d.companies.filter((c) => c.none_on);
  const failed = j && (j.status === "error" || j.status === "unavailable") ? j.error : null;
  if (!running && !unread && !never && !none.length && !ended && !failed && !start.isError) return null;
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-lg border border-line bg-surface px-3 py-2 text-[12px] text-muted" role="status">
      {running ? (
        <>
          <Loader2 className="size-3.5 animate-spin text-accent" />
          <span className="text-ink">{j?.progress ?? "Starting"}</span>
          {j ? <span className="num text-faint">{fmtNumber(j.elapsed / 60, 0)} min so far</span> : null}
          <span>You can use the rest of the app. Finished calls are kept.</span>
          <Button size="sm" className="ml-auto" onClick={() => stop.mutate()} disabled={stop.isPending || stop.isSuccess}><Square />{stop.isSuccess ? "Stopping" : "Stop"}</Button>
        </>
      ) : (
        <>
          {ended ? <span className="text-ink">{ended.stopped ? "Stopped." : "Finished."} {ended.done.length} of {ended.asked} companies checked{ended.failed.length ? `; could not read ${ended.failed.map((f) => `${f.symbol} (${f.reason})`).join(", ")}` : ""}.</span> : null}
          {none.length ? <span>No call transcript on NSE for {none.map((c) => c.symbol ?? c.name).join(", ")} (last checked {fmtDate(none.map((c) => c.none_on as string).sort()[0])}).</span> : null}
          {failed ? <span className="text-down">{failed}</span> : null}
          {start.isError ? <span className="text-down">{(start.error as Error).message}</span> : null}
          {never || unread ? (
            <>
              <span>{never ? `${never} of ${d.companies.length} companies in this list have not been read` : `${unread} call${unread > 1 ? "s" : ""} not read yet`}. {never ? `Allow about 12-15 minutes a company the first time${never > 3 ? `, so roughly ${fmtNumber((never * 13.5) / 60, 0)} hours for all of them` : ""}. The Mac must stay awake.` : "Allow about 3 minutes a call."}</span>
              <Button size="sm" variant="primary" className="ml-auto" onClick={() => start.mutate()} disabled={start.isPending}><Sparkles />Read them</Button>
            </>
          ) : none.length ? <Button size="sm" className="ml-auto" onClick={() => start.mutate()} disabled={start.isPending}>Check again</Button> : null}
        </>
      )}
    </div>
  );
}

export function GuidanceGrid() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [list, setList] = useLocalState("ml.guidance.list", "read");
  const [mode, setMode] = useLocalState<"one" | "all">("ml.guidance.mode", "all");
  const [view, setView] = useState<"grid" | "dashboard">("grid");
  const [text, setText] = useState("");
  const [starred, setStarred] = useState(false);
  const [filters, setFilters] = useState<GridFilters>(NO_FILTERS);
  const [sort, setSort] = useState<SortKey>("az");
  const [end, setEnd] = useState<number | null>(null);        // the last quarter shown; null means the latest one read
  const [opened, setOpened] = useState<Opened | null>(null);
  const [help, setHelp] = useState(false);
  const q = useQuery({ queryKey: ["guidance", "grid", list], queryFn: () => api<GuidanceGridData>(`/api/guidance/grid${qs({ list })}`), placeholderData: (p) => p });
  const star = useMutation({
    mutationFn: (c: GridCompany) => (c.starred ? del : put)(`/api/guidance/shortlist/${encodeURIComponent(c.isin)}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["guidance", "grid"] }),
  });
  const d = q.data;
  const last = d ? Math.min(end ?? latestRead(d), d.quarters.length - 1) : -1;
  const visible = useMemo(() => Array.from({ length: Math.min(SHOWN, last + 1) }, (_, i) => last - Math.min(SHOWN, last + 1) + 1 + i), [last]);
  const sectors = useMemo(() => [...new Set((d?.companies ?? []).map((c) => c.sector).filter((x): x is string => Boolean(x)))].sort(), [d]);
  const shown = useMemo(() => (d ? sortCompanies(filterCompanies(d.companies, last, filters, text, starred), sort, last) : []), [d, last, filters, text, starred, sort]);

  if (q.isLoading) return <Card><SkeletonRows rows={8} /></Card>;
  if (q.error && !d) return <Card><ErrorState error={q.error} retry={() => q.refetch()} /></Card>;
  if (!d) return null;
  const period = last >= 0 ? d.quarters[last].period : "";
  const unread = d.companies.reduce((n, c) => n + c.unread, 0);
  const columnSort = sort.includes(":");
  return (
    <div className="space-y-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <StockPicker onPick={(h) => navigate({ to: "/guidance", search: { company: h.symbol || h.isin } })} />
        <Select aria-label="Which companies" value={list} onChange={(e) => { setList(e.target.value); setStarred(false); }} className="w-[210px]">
          {d.lists.map((l) => <option key={l.key} value={l.key}>{l.label}</option>)}
        </Select>
        <div className="ml-auto flex gap-2">
          <Button onClick={() => setView(view === "grid" ? "dashboard" : "grid")} aria-pressed={view === "dashboard"}>{view === "grid" ? <><LayoutDashboard />Dashboard</> : <><Table2 />Grid</>}</Button>
          <Button variant="primary" onClick={() => setHelp(true)}><CircleHelp />How to use</Button>
        </div>
      </div>
      <ReadingQueue key={list} d={d} unread={unread} />
      {!d.companies.length || last < 0 ? (
        <Card>
          <EmptyState title={list === "shortlist" ? "Your shortlist is empty" : d.companies.length ? "None of these companies has been read yet" : "No company here yet"}>
            {list === "shortlist" ? "Press the star beside a company in the grid to add it here." : d.companies.length ? "Press Read them above, or open one company with the search box to read it on its own."
              : "Search for a company above and read its last five calls, or choose one of your portfolios or watchlists and read them all."}
          </EmptyState>
        </Card>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2">
            {view === "grid" ? <Segmented label="Quarters shown" value={mode} onChange={setMode} options={[{ value: "one", label: "Current quarter" }, { value: "all", label: "All quarters" }]} /> : null}
            <Input value={text} onChange={(e) => setText(e.target.value)} placeholder="Filter list…" aria-label="Filter list" className="h-7 w-[140px] text-[12px]" />
            <Button size="sm" aria-pressed={starred} onClick={() => setStarred(!starred)} className={cn(starred && "border-accent text-accent")}><Star className={cn(starred && "fill-current")} />Shortlist ({d.companies.filter((c) => c.starred).length})</Button>
            <Filters value={filters} onChange={setFilters} sectors={sectors} period={period} />
            <div className="flex items-center gap-1">
              <Button size="icon" aria-label="Earlier quarters" disabled={last <= 0} onClick={() => setEnd(last - 1)}><ArrowLeft /></Button>
              <span className="num rounded-md border border-line-strong bg-surface px-2 py-1 text-[12px] text-ink" aria-label="Quarters in view">{mode === "all" && view === "grid" && visible.length > 1 ? `${d.quarters[visible[0]].period} → ${period}` : period}</span>
              <Button size="icon" aria-label="Later quarters" disabled={last >= d.quarters.length - 1} onClick={() => setEnd(last + 1)}><ArrowRight /></Button>
            </div>
            {view === "grid" ? (
              <Select aria-label="Sort" value={columnSort ? "column" : sort} onChange={(e) => setSort(e.target.value as SortKey)} className="h-7 w-[190px] text-[12px]">
                <option value="az">Sort: Company A→Z</option>
                <option value="za">Sort: Company Z→A</option>
                <option value="raised">Sort: Most raised, {period}</option>
                <option value="lowered">Sort: Most lowered, {period}</option>
                <option value="recent">Sort: Latest call first</option>
                {columnSort ? <option value="column">Sort: a column</option> : null}
              </Select>
            ) : null}
            <span className="text-[12px] text-muted">{shown.length} {shown.length === 1 ? "company" : "companies"}</span>
          </div>
          {view === "dashboard" ? (
            <GuidanceDashboard d={d} companies={filterCompanies(d.companies, last, { ...NO_FILTERS, sector: filters.sector }, text, starred)} q={last} onOpen={setOpened}
              onPick={(change, metric) => { setFilters({ ...NO_FILTERS, sector: filters.sector, changes: [change], metric }); setView("grid"); }} />
          ) : (
            <Card bodyClassName="p-0">
              <div className="max-h-[calc(100vh-245px)] min-h-[260px] overflow-auto rounded-xl">
                {!shown.length ? <div className="px-4 py-10 text-center text-[12.5px] text-muted">No company matches. {countFilters(filters) || starred || text ? <button type="button" className="text-accent hover:underline" onClick={() => { setFilters(NO_FILTERS); setStarred(false); setText(""); }}>Clear the filters</button> : null}</div>
                  : mode === "all" ? <AllQuarters d={d} companies={shown} visible={visible} sort={sort} onSort={setSort} onOpen={setOpened} onStar={(c) => star.mutate(c)} />
                    : <OneQuarter d={d} companies={shown} q={last} sort={sort} onSort={setSort} onOpen={setOpened} onStar={(c) => star.mutate(c)} />}
              </div>
            </Card>
          )}
          <p className="px-1 text-[11.5px] text-muted">
            Hover a figure for the sentence it comes from; click it for every statement and its page. Read by the AI on this Mac from transcripts filed with NSE: it can miss or misfile a figure. What management said, not a forecast by Market Lens.
          </p>
        </>
      )}
      <CellDialog at={opened} period={opened ? d.quarters[opened.q].period : ""} onClose={() => setOpened(null)} />
      <HowToUse open={help} onOpenChange={setHelp} />
    </div>
  );
}

