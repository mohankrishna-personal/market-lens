import { useQuery } from "@tanstack/react-query";
import { AlertCircle, Check, ListTree } from "lucide-react";
import { type KeyboardEvent, useEffect, useMemo, useRef, useState } from "react";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { post } from "@/lib/api";
import { useFormulas } from "@/lib/hooks";
import type { CustomRatio, QueryErrorDetail, ScreenerField } from "@/lib/types";
import { cn } from "@/lib/utils";

export interface Suggestion {
  kind: "field" | "custom" | "keyword";
  label: string;
  insert: string;
  detail: string;
  category: string;
  unit?: string;
  available: boolean;
  note?: string;
  score: number;
}

export interface Completion {
  from: number;
  to: number;
  items: Suggestion[];
}

const UNIT_LABEL: Record<string, string> = {
  pct: "%", x: "times", INR_CR: "Rs crore", INR: "Rs", days: "days", score: "score", count: "count", flag: "0 / 1", text: "text",
};
export const unitLabel = (unit: string | undefined) => (unit ? (UNIT_LABEL[unit] ?? unit) : "");

const KEYWORDS: { word: string; detail: string }[] = [
  { word: "AND", detail: "Both conditions must hold" },
  { word: "OR", detail: "Either condition may hold" },
  { word: "NOT", detail: "Reverses the condition that follows" },
];

/** A "word-ish" token as the server sees it (several words, stopping at AND / OR / NOT), except that a
 *  lone "/" or "-" between words ends it, so a suggestion replaces only the misspelt name. */
const WORDISH = /^[A-Za-z0-9_%/&.\-]+(?:[ \t]+(?!(?:and|or|not)\b)(?![/\-](?:\s|$))[A-Za-z0-9_%/&.\-]+)*/i;
const DELIMITER = /[><=!()+*\n]|\s-\s?|\s\/\s|(?:^|\s)(?:and|or|not)\s/gi;

const norm = (s: string) => s.toLowerCase().replace(/\s+/g, " ").trim();

function keywordItems(prefix: string, words: string[]): Suggestion[] {
  const p = prefix.toLowerCase();
  if (!p) return [];
  return KEYWORDS.filter((k) => words.includes(k.word) && k.word.toLowerCase().startsWith(p)).map((k) => ({
    kind: "keyword" as const, label: k.word, insert: k.word, detail: k.detail, category: "Keyword", available: true, score: 50,
  }));
}

function scoreLabel(label: string, prefix: string, isAlias: boolean): number {
  const l = norm(label);
  if (l === prefix) return isAlias ? 92 : 110;
  if (l.startsWith(prefix)) return (isAlias ? 84 : 100) - Math.min(l.length - prefix.length, 40) / 2;
  if (` ${l}`.includes(` ${prefix}`)) return isAlias ? 52 : 60;
  if (prefix.length >= 3 && l.includes(prefix)) return isAlias ? 34 : 40;
  return 0;
}

/** `continuing`: the text ends with a space, so only names that carry on from it are offered. */
function fieldItems(prefix: string, fields: ScreenerField[], customs: CustomRatio[], continuing: boolean): Suggestion[] {
  const score = (label: string, isAlias: boolean) => {
    if (continuing) return norm(label).startsWith(`${prefix} `) ? scoreLabel(label, prefix, isAlias) : 0;
    return scoreLabel(label, prefix, isAlias);
  };
  const out: Suggestion[] = [];
  for (const f of fields) {
    let best = score(f.name, false);
    for (const a of f.aliases) best = Math.max(best, score(a, true));
    if (!best) continue;
    out.push({
      kind: "field", label: f.name, insert: f.name, detail: f.available ? f.description : f.note || f.description,
      category: f.category, unit: f.unit, available: f.available, note: f.note, score: best - (f.available ? 0 : 30),
    });
  }
  for (const c of customs) {
    const s = score(c.name, false);
    if (!s) continue;
    out.push({ kind: "custom", label: c.name, insert: c.name, detail: `Custom ratio: ${c.expression}`, category: "My ratios", unit: "x", available: true, score: s + 1 });
  }
  return out.sort((a, b) => b.score - a.score || a.label.length - b.label.length).slice(0, 8);
}

/** What could be completed at the caret: the range to replace and the candidates. */
export function completionAt(text: string, caret: number, fields: ScreenerField[], customs: CustomRatio[]): Completion | null {
  const before = text.slice(0, caret);
  let start = 0;
  DELIMITER.lastIndex = 0;
  for (let m = DELIMITER.exec(before); m; m = DELIMITER.exec(before)) {
    start = m.index + m[0].length;
    if (m[0].length === 0) DELIMITER.lastIndex++;
  }
  let raw = before.slice(start);
  let from = start + (raw.length - raw.trimStart().length);
  raw = raw.trimStart();
  while (raw.startsWith("-")) {
    raw = raw.slice(1);
    from += 1;
  }
  if (!raw) return null;
  // After a finished number or quoted text only a joining keyword makes sense.
  const afterValue = /^(?:\d[\d,]*\.?\d*%?|\.\d+%?|(['"])(?:(?!\1).)*\1)\s+(.*)$/.exec(raw);
  if (afterValue) {
    const rest = afterValue[2];
    const items = keywordItems(rest, ["AND", "OR"]);
    return items.length ? { from: caret - rest.length, to: caret, items } : null;
  }
  if (/^['"]/.test(raw)) return null;                 // typing quoted text
  if (/^[\d.,%\s]+$/.test(raw)) return null;          // typing a number
  const prefix = norm(raw);
  const endsWithSpace = /\s$/.test(raw);
  const items = fieldItems(prefix, fields, customs, endsWithSpace);
  if (!raw.includes(" ")) items.push(...keywordItems(raw, ["NOT"]));
  if (items.length) return { from, to: caret, items };
  const lastWord = /(\S+)$/.exec(raw)?.[1] ?? "";
  if (lastWord && lastWord !== raw) {
    const kw = keywordItems(lastWord, ["AND", "OR"]);
    if (kw.length) return { from: caret - lastWord.length, to: caret, items: kw };
  }
  return null;
}

/** The offending token at an error position (so a suggestion can replace exactly that). */
export function tokenAt(text: string, pos: number): { from: number; to: number } {
  const p = Math.max(0, Math.min(pos, text.length));
  const m = WORDISH.exec(text.slice(p));
  return { from: p, to: p + (m ? m[0].length : Math.min(1, text.length - p)) };
}

function ErrorLine({ text, error, onReplace }: { text: string; error: QueryErrorDetail; onReplace: (from: number, to: number, value: string) => void }) {
  const hasPos = typeof error.position === "number" && error.position >= 0;
  const pos = hasPos ? Math.min(error.position as number, text.length) : 0;
  const tok = tokenAt(text, pos);
  const lineStart = text.lastIndexOf("\n", pos - 1) + 1;
  const nl = text.indexOf("\n", pos);
  const lineEnd = nl < 0 ? text.length : nl;
  const badEnd = Math.min(tok.to, lineEnd);
  const lineNo = text.slice(0, pos).split("\n").length;
  return (
    <div className="rounded-md border border-line bg-down-soft px-2.5 py-2 text-[12px]" role="alert">
      <div className="flex items-start gap-1.5 text-down">
        <AlertCircle className="mt-px size-3.5 shrink-0" />
        <span>{error.message}</span>
      </div>
      {hasPos && text.trim() ? (
        <div className="num mt-1.5 overflow-x-auto whitespace-pre rounded bg-surface px-2 py-1 text-[12px] text-muted">
          {text.includes("\n") ? <span className="mr-2 text-faint">line {lineNo}</span> : null}
          <span>{text.slice(lineStart, pos)}</span>
          <span className="rounded-sm bg-down-soft font-semibold text-down underline decoration-wavy decoration-[var(--down)] underline-offset-4">
            {badEnd > pos ? text.slice(pos, badEnd) : "▯"}
          </span>
          <span>{text.slice(badEnd, lineEnd)}</span>
        </div>
      ) : null}
      {error.suggestions?.length ? (
        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
          <span className="text-muted">Use instead:</span>
          {error.suggestions.map((s) => (
            <button
              key={s}
              type="button"
              className="rounded border border-line-strong bg-surface px-1.5 py-0.5 text-[11.5px] font-medium text-ink hover:border-accent hover:text-accent"
              onClick={() => onReplace(tok.from, tok.to, s)}
            >
              {s}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function FieldBrowser({ open, onOpenChange, fields, customs, onPick }: {
  open: boolean; onOpenChange: (v: boolean) => void; fields: ScreenerField[]; customs: CustomRatio[]; onPick: (name: string) => void;
}) {
  const formulas = useFormulas();
  const [filter, setFilter] = useState("");
  useEffect(() => {
    if (!open) setFilter("");
  }, [open]);
  const groups = useMemo(() => {
    const f = norm(filter);
    const map = new Map<string, ScreenerField[]>();
    for (const field of fields) {
      if (f && !norm(`${field.name} ${field.aliases.join(" ")} ${field.description} ${field.category}`).includes(f)) continue;
      const list = map.get(field.category) ?? [];
      list.push(field);
      map.set(field.category, list);
    }
    return [...map.entries()];
  }, [fields, filter]);
  const mine = customs.filter((c) => !filter || norm(c.name).includes(norm(filter)));
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent wide title="Fields you can screen on" description="Click a field to put it in the query. Amounts are in Rs crore; ratios are in % or times.">
        <Input autoFocus value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter fields (name, alias or meaning)…" className="mb-3" />
        {mine.length ? (
          <div className="mb-3">
            <div className="mb-1 text-[10.5px] font-semibold uppercase tracking-wide text-faint">My ratios</div>
            <div className="grid grid-cols-1 gap-1 md:grid-cols-2">
              {mine.map((c) => (
                <button key={c.id} type="button" onClick={() => onPick(c.name)} className="rounded-md border border-line px-2.5 py-1.5 text-left hover:border-accent hover:bg-accent-soft">
                  <div className="text-[12.5px] font-semibold text-ink">{c.name}</div>
                  <div className="num truncate text-[11.5px] text-muted">{c.expression}</div>
                </button>
              ))}
            </div>
          </div>
        ) : null}
        {groups.map(([category, list]) => (
          <div key={category} className="mb-3">
            <div className="mb-1 text-[10.5px] font-semibold uppercase tracking-wide text-faint">{category}</div>
            <div className="grid grid-cols-1 gap-1 md:grid-cols-2">
              {list.map((f) => {
                const formula = f.formula_id ? formulas[f.formula_id]?.formula : undefined;
                return (
                  <button
                    key={f.key}
                    type="button"
                    disabled={!f.available}
                    onClick={() => onPick(f.name)}
                    className={cn("rounded-md border border-line px-2.5 py-1.5 text-left", f.available ? "hover:border-accent hover:bg-accent-soft" : "cursor-not-allowed opacity-55")}
                  >
                    <div className="flex items-baseline gap-2">
                      <span className="text-[12.5px] font-semibold text-ink">{f.name}</span>
                      <span className="text-[10.5px] text-faint">{unitLabel(f.unit)}</span>
                      {!f.available ? <span className="rounded bg-surface-3 px-1 text-[10px] font-semibold text-muted">later</span> : null}
                    </div>
                    <div className="text-[11.5px] leading-snug text-muted">{f.available ? f.description : f.note || f.description}</div>
                    {formula ? <div className="mt-0.5 text-[11px] leading-snug text-faint">Formula: {formula}</div> : null}
                    {f.aliases.length ? <div className="mt-0.5 truncate text-[11px] text-faint">Also: {f.aliases.slice(0, 4).join(", ")}</div> : null}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
        {!groups.length && !mine.length ? <div className="py-8 text-center text-[12.5px] text-muted">No field matches “{filter}”.</div> : null}
      </DialogContent>
    </Dialog>
  );
}

/**
 * The query box: monospaced, with field autocomplete, a browsable field list (Ctrl+Space),
 * live validation with the bad token marked, and one-click fixes from the server's suggestions.
 */
export function QueryEditor({
  value, onChange, onRun, onSave, fields, customRatios, rows = 3, placeholder, validate = true, error = null, unitsNote, autoFocus, ariaLabel,
}: {
  value: string;
  onChange: (v: string) => void;
  onRun?: () => void;
  onSave?: () => void;
  fields: ScreenerField[];
  customRatios: CustomRatio[];
  rows?: number;
  placeholder?: string;
  /** Check the text as a full screen (true/false condition) while typing. Off for formulas. */
  validate?: boolean;
  /** An error from running or saving, shown in place of the live check. */
  error?: QueryErrorDetail | null;
  unitsNote?: string;
  autoFocus?: boolean;
  ariaLabel?: string;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const [caret, setCaret] = useState(value.length);
  const [focused, setFocused] = useState(false);
  const [dismissed, setDismissed] = useState(false);
  const [active, setActive] = useState(0);
  const [browser, setBrowser] = useState(false);
  const [debounced, setDebounced] = useState(value);

  useEffect(() => {
    const t = setTimeout(() => setDebounced(value), 350);
    return () => clearTimeout(t);
  }, [value]);

  const ratioKey = customRatios.map((c) => `${c.name}=${c.expression}`).join("|");
  const check = useQuery({
    queryKey: ["screener-validate", debounced, ratioKey],
    queryFn: () => post<{ ok: boolean; error?: QueryErrorDetail; fields_used?: string[] }>("/api/screener/validate", { query: debounced }),
    enabled: validate && debounced.trim().length > 0,
    staleTime: 30_000,
  });

  const completion = useMemo(
    () => (focused && !dismissed ? completionAt(value, Math.min(caret, value.length), fields, customRatios) : null),
    [focused, dismissed, value, caret, fields, customRatios],
  );
  const items = completion?.items ?? [];
  const open = items.length > 0;
  useEffect(() => setActive(0), [completion?.from, items.length]);

  const setText = (next: string, nextCaret: number) => {
    onChange(next);
    setCaret(nextCaret);
    requestAnimationFrame(() => {
      const el = ref.current;
      if (el) {
        el.focus();
        el.setSelectionRange(nextCaret, nextCaret);
      }
    });
  };

  const replaceRange = (from: number, to: number, insert: string) => {
    const tail = value.slice(to);
    const pad = tail.startsWith(" ") || tail.startsWith("\n") ? "" : " ";
    setText(value.slice(0, from) + insert + pad + tail, from + insert.length + 1);
  };

  const accept = (s: Suggestion) => {
    if (!completion || !s.available) return;
    replaceRange(completion.from, completion.to, s.insert);
  };

  const insertAtCaret = (name: string) => {
    const pos = Math.min(caret, value.length);
    const c = completionAt(value, pos, fields, customRatios);
    const from = c && c.items.some((i) => i.kind !== "keyword") ? c.from : pos;
    const lead = from > 0 && !/[\s(]$/.test(value.slice(0, from)) ? " " : "";
    const tail = value.slice(pos);
    const pad = tail.startsWith(" ") ? "" : " ";
    setBrowser(false);
    setText(value.slice(0, from) + lead + name + pad + tail, from + lead.length + name.length + 1);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      onRun?.();
      return;
    }
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
      if (onSave) {
        e.preventDefault();
        e.stopPropagation();
        onSave();
      }
      return;
    }
    if (e.ctrlKey && e.code === "Space") {
      e.preventDefault();
      setBrowser(true);
      return;
    }
    if (!open) {
      if (e.key === "Escape") setDismissed(true);
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((i) => (i + 1) % items.length);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((i) => (i - 1 + items.length) % items.length);
    } else if (e.key === "Enter" || e.key === "Tab") {
      const pick = items[Math.min(active, items.length - 1)];
      if (pick?.available) {
        e.preventDefault();
        accept(pick);
      }
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      setDismissed(true);
    }
  };

  const syncCaret = () => {
    const el = ref.current;
    if (el) setCaret(el.selectionStart ?? value.length);
  };

  const settled = debounced === value;
  const liveError = validate && settled && check.data && !check.data.ok ? (check.data.error ?? null) : null;
  const shown = error ?? liveError;
  const valid = validate && settled && value.trim().length > 0 && check.data?.ok === true && !error;

  return (
    <div className="space-y-1.5">
      <div className="relative">
        <textarea
          ref={ref}
          value={value}
          rows={rows}
          autoFocus={autoFocus}
          spellCheck={false}
          autoCapitalize="off"
          autoCorrect="off"
          aria-label={ariaLabel ?? "Screen query"}
          aria-invalid={Boolean(shown)}
          aria-autocomplete="list"
          aria-expanded={open}
          placeholder={placeholder}
          onChange={(e) => {
            onChange(e.target.value);
            setCaret(e.target.selectionStart ?? e.target.value.length);
            setDismissed(false);
          }}
          onKeyDown={onKeyDown}
          onKeyUp={syncCaret}
          onClick={syncCaret}
          onSelect={syncCaret}
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          className={cn(
            "num block w-full resize-y rounded-md border bg-surface px-2.5 py-2 text-[13px] leading-relaxed text-ink placeholder:text-faint",
            "focus:outline-none focus:ring-2 focus:ring-accent/25",
            shown ? "border-[var(--down)]" : "border-line-strong focus:border-accent",
          )}
        />
        {open ? (
          <div role="listbox" className="fade-in absolute left-0 top-full z-50 mt-1 w-[min(100%,560px)] overflow-hidden rounded-lg border border-line-strong bg-surface shadow-pop">
            {items.map((s, i) => (
              <button
                key={`${s.kind}-${s.label}`}
                type="button"
                role="option"
                aria-selected={i === active}
                onMouseDown={(e) => {
                  e.preventDefault();
                  accept(s);
                }}
                onMouseEnter={() => setActive(i)}
                className={cn("flex w-full items-baseline gap-2 px-2.5 py-1.5 text-left text-[12.5px]", i === active ? "bg-accent-soft" : "", !s.available && "opacity-55")}
              >
                <span className={cn("shrink-0 font-semibold", s.kind === "keyword" ? "num text-accent" : "text-ink")}>{s.label}</span>
                {s.unit ? <span className="shrink-0 text-[10.5px] text-faint">{unitLabel(s.unit)}</span> : null}
                <span className="min-w-0 flex-1 truncate text-[11.5px] text-muted">{s.detail}</span>
                <span className="shrink-0 text-[10.5px] text-faint">{s.available ? s.category : "later"}</span>
              </button>
            ))}
            <div className="flex justify-between border-t border-line bg-surface-2 px-2.5 py-1 text-[10.5px] text-faint">
              <span>↑ ↓ move · Tab or Enter accept · Esc close</span>
              <span>Ctrl+Space: all fields</span>
            </div>
          </div>
        ) : null}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-[11.5px] text-faint">
        <div className="flex items-center gap-2">
          {valid ? (
            <span className="flex items-center gap-1 text-up"><Check className="size-3.5" /> Valid query</span>
          ) : validate && value.trim() && !settled ? (
            <span>checking…</span>
          ) : null}
          {unitsNote ? <span>{unitsNote}</span> : null}
        </div>
        <button type="button" onClick={() => setBrowser(true)} className="flex items-center gap-1 rounded px-1 py-0.5 text-muted hover:bg-surface-2 hover:text-ink">
          <ListTree className="size-3.5" /> Browse fields <kbd className="num rounded border border-line-strong bg-surface px-1 text-[10px]">Ctrl Space</kbd>
        </button>
      </div>
      {shown ? <ErrorLine text={value} error={shown} onReplace={replaceRange} /> : null}
      <FieldBrowser open={browser} onOpenChange={setBrowser} fields={fields} customs={customRatios} onPick={insertAtCaret} />
    </div>
  );
}
