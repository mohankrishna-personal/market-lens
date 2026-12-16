/**
 * Share cards (spec 6.14): a small declarative description of a picture is laid out by a pure function
 * (spec + a text measurer -> positioned drawing operations, testable without a canvas) and then painted
 * on a Canvas2D at 2x. One look for every card: Market Lens's own, read from the design tokens in index.css.
 *
 * Rules every card keeps: missing values are drawn as "—" (never 0); the footer always names the data
 * source, the "as of" date, the S/C basis where it matters, Market Lens and the disclaimer; long tables are
 * cut to a sensible number of rows with an honest "Showing 25 of 312" line. Numbers arrive already formatted
 * by lib/format.ts, so they follow the Indian / international setting.
 */
import { DASH, fmtDate, fmtNumber, isNum } from "@/lib/format";

export const CARD_WIDTH = 1200;
export const CARD_SCALE = 2;
export const BRAND = "Market Lens";
export const DISCLAIMER = "For education and research only. Not investment advice.";
export const DEFAULT_MAX_ROWS = 25;

// ----------------------------------------------------------------------------- the spec

export type CardTone = "up" | "down" | "warn" | "muted" | "accent";
export type Align = "left" | "right" | "center";
export type LightTone = "green" | "amber" | "red" | null;

export interface CardBadge {
  text: string;
  tone?: "neutral" | "accent" | "up" | "down" | "warn";
}

export interface CardFooter {
  /** Where the numbers come from, in the words the app uses elsewhere. */
  source: string;
  /** Already formatted for reading ("15 Dec 2026"). Missing is drawn as "—". */
  asOf: string | null | undefined;
  /** Standalone or consolidated, where the card shows fundamentals. */
  basis?: "C" | "S" | null;
}

export interface StatItem {
  label: string;
  value: string | null | undefined;
  tone?: CardTone;
  note?: string | null;
}
/** A grid of label / value tiles. */
export interface StatsBlock {
  type: "stats";
  title?: string;
  items: StatItem[];
  columns?: number;
}

export interface CellObj {
  text: string | null | undefined;
  tone?: CardTone;
  bold?: boolean;
  /** A soft background behind the cell (for example "at or above the price"). */
  fill?: "up" | "accent" | "warn";
  /** An accent outline (for example "your inputs"). */
  outline?: boolean;
}
export type Cell = string | null | undefined | CellObj;
export interface TableColumn {
  header: string;
  /** Right-aligned columns are numbers: drawn in the monospaced face. */
  align?: Align;
  mono?: boolean;
  /** Widest this column may be before its text is cut with "…". */
  maxWidth?: number;
  minWidth?: number;
}
export interface TableBlock {
  type: "table";
  title?: string;
  columns: TableColumn[];
  rows: Cell[][];
  /** A tone for a whole row: a marker at its left edge and a soft tint. */
  rowTones?: (CardTone | null | undefined)[];
  /** Rows drawn at most (default 25). */
  maxRows?: number;
  /** How many rows exist in all, when `rows` is already a first page of them. */
  total?: number;
  /** What a row is, for the "Showing 25 of 312 matches" line. */
  unit?: string;
  note?: string;
}

/** A picture that is already drawn: a chart canvas or a chart turned into an image. */
export interface ImageBlock {
  type: "image";
  title?: string;
  source: CanvasImageSource | null;
  /** Its size in CSS pixels (not device pixels). */
  width: number;
  height: number;
  maxHeight?: number;
  legend?: { label: string; color: string; dashed?: boolean }[];
  caption?: string;
}

export interface TextBlock {
  type: "text";
  title?: string;
  text: string;
  tone?: "ink" | "muted" | "warn";
  /** Drawn inside a soft box, as a note that must not be missed. */
  boxed?: boolean;
  maxLines?: number;
}

/** One big figure with its change and a line under it (a price). */
export interface HeroBlock {
  type: "hero";
  label?: string;
  value: string | null | undefined;
  change?: { text: string; tone?: CardTone } | null;
  note?: string | null;
}

/** A line drawn from a series: gaps stay gaps. */
export interface LineBlock {
  type: "line";
  title?: string;
  points: { t: string; v: number | null }[];
  height?: number;
  format?: (v: number) => string;
  caption?: string;
  /** Said in place of the line when there is nothing to draw. */
  empty?: string;
}

/** Where a value sits between a low and a high (the 52-week range). */
export interface RangeBlock {
  type: "range";
  title?: string;
  low: number | null | undefined;
  high: number | null | undefined;
  value: number | null | undefined;
  lowText: string;
  highText: string;
  note?: string | null;
  /** Shown in place of the bar when a figure is missing. */
  reason?: string | null;
}

export interface Chip {
  label: string;
  value?: string | null;
  light?: LightTone;
  tone?: "neutral" | "up" | "down" | "warn" | "accent";
}
export interface ChipsBlock {
  type: "chips";
  title?: string;
  chips: Chip[];
}

/** Blocks side by side (for example a price beside its key figures). */
export interface RowBlock {
  type: "row";
  blocks: Block[];
  weights?: number[];
}

export type Block = StatsBlock | TableBlock | ImageBlock | TextBlock | HeroBlock | LineBlock | RangeBlock | ChipsBlock | RowBlock;

export interface ShareSpec {
  title: string;
  subtitle?: string;
  badges?: CardBadge[];
  blocks: Block[];
  footer: CardFooter;
}

// ----------------------------------------------------------------------------- theme (the design tokens)

export interface Theme {
  dark: boolean;
  bg: string; surface: string; surface2: string; surface3: string;
  border: string; borderStrong: string;
  ink: string; muted: string; faint: string;
  accent: string; accentFg: string; accentSoft: string;
  up: string; down: string; upFill: string; downFill: string; upSoft: string; downSoft: string;
  warn: string; warnSoft: string; grid: string;
  s1: string; s2: string; s3: string; s4: string;
  sans: string; mono: string;
}
export type ColorKey = Exclude<keyof Theme, "dark" | "sans" | "mono">;

const SANS = '-apple-system, BlinkMacSystemFont, "SF Pro Text", "Inter", "Segoe UI", system-ui, sans-serif';
const MONO = 'ui-monospace, "SF Mono", SFMono-Regular, Menlo, Consolas, monospace';

/** The light and dark tokens of index.css, used only when the stylesheet cannot be read (tests keep them in step). */
export const LIGHT_THEME: Theme = {
  dark: false,
  bg: "#f5f6f8", surface: "#ffffff", surface2: "#f2f4f7", surface3: "#e7eaef", border: "#e0e4ea", borderStrong: "#c9d0da",
  ink: "#141a22", muted: "#566070", faint: "#8791a0", accent: "#4252d6", accentFg: "#ffffff", accentSoft: "#eceefc",
  up: "#0a7a33", down: "#c22a2b", upFill: "#1ea457", downFill: "#dc3c3d", upSoft: "#e6f5ec", downSoft: "#fdecec",
  warn: "#8a5a00", warnSoft: "#fff3d1", grid: "#eceff3", s1: "#257de0", s2: "#f47230", s3: "#00b894", s4: "#f2a600",
  sans: SANS, mono: MONO,
};
export const DARK_THEME: Theme = {
  dark: true,
  bg: "#0c0f13", surface: "#13161b", surface2: "#191d24", surface3: "#222730", border: "#252b35", borderStrong: "#38404d",
  ink: "#e8ecf1", muted: "#98a2b0", faint: "#697383", accent: "#8793f6", accentFg: "#0c0f13", accentSoft: "#1c2140",
  up: "#43cf72", down: "#f17475", upFill: "#2bb866", downFill: "#e25556", upSoft: "#12301f", downSoft: "#3a1b1c",
  warn: "#e3b341", warnSoft: "#33290f", grid: "#1c2129", s1: "#338ced", s2: "#e76624", s3: "#00a888", s4: "#d28e05",
  sans: SANS, mono: MONO,
};

const TOKENS: Record<ColorKey, string> = {
  bg: "--bg", surface: "--surface", surface2: "--surface-2", surface3: "--surface-3", border: "--border", borderStrong: "--border-strong",
  ink: "--text", muted: "--text-muted", faint: "--text-faint", accent: "--accent", accentFg: "--accent-fg", accentSoft: "--accent-soft",
  up: "--up", down: "--down", upFill: "--up-fill", downFill: "--down-fill", upSoft: "--up-soft", downSoft: "--down-soft",
  warn: "--warn", warnSoft: "--warn-soft", grid: "--grid", s1: "--s1", s2: "--s2", s3: "--s3", s4: "--s4",
};

/** The app's current theme, accent and up/down colours, read from the CSS variables on <html>. */
export function readTheme(root: Element = document.documentElement): Theme {
  const dark = root.classList.contains("dark");
  const base = dark ? DARK_THEME : LIGHT_THEME;
  const style = getComputedStyle(root);
  const out: Theme = { ...base };
  for (const key of Object.keys(TOKENS) as ColorKey[]) {
    const v = style.getPropertyValue(TOKENS[key]).trim();
    if (v) out[key] = v;
  }
  return out;
}

// ----------------------------------------------------------------------------- drawing operations

export interface FontSpec {
  size: number;
  weight: 400 | 500 | 600 | 700;
  mono?: boolean;
}
/** Width of a piece of text in CSS pixels. The canvas provides the real one; tests pass a simple one. */
export type Measure = (text: string, font: FontSpec) => number;
/** A theme colour by name, or any CSS colour (a chart's own series colour). */
export type Paint = ColorKey | (string & {});

export type Op =
  | { op: "rect"; x: number; y: number; w: number; h: number; fill?: Paint; stroke?: Paint; radius?: number; alpha?: number; lineWidth?: number }
  | { op: "text"; x: number; y: number; text: string; font: FontSpec; color: Paint; align: Align }
  | { op: "line"; x1: number; y1: number; x2: number; y2: number; color: Paint; width: number; dash?: number[] }
  | { op: "poly"; points: [number, number][]; color: Paint; width: number; fillTo?: number; fillAlpha?: number }
  | { op: "circle"; cx: number; cy: number; r: number; fill?: Paint; stroke?: Paint; lineWidth?: number }
  | { op: "image"; x: number; y: number; w: number; h: number; source: CanvasImageSource }
  | { op: "logo"; x: number; y: number; size: number; color: Paint };

export interface Section {
  kind: "header" | "footer" | Block["type"];
  /** Position in `spec.blocks` (top-level blocks only). */
  index?: number;
  x: number;
  y: number;
  w: number;
  h: number;
}
export interface CardLayout {
  width: number;
  height: number;
  sections: Section[];
  ops: Op[];
}

export function fontCss(font: FontSpec, theme: Pick<Theme, "sans" | "mono">): string {
  return `${font.weight} ${font.size}px ${font.mono ? theme.mono : theme.sans}`;
}

// ----------------------------------------------------------------------------- text helpers

const ELLIPSIS = "…";

/** `text`, cut with "…" so that it is no wider than `max`. */
export function fitText(text: string, font: FontSpec, max: number, measure: Measure): string {
  if (max <= 0) return "";
  if (measure(text, font) <= max) return text;
  let lo = 0;
  let hi = text.length;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (measure(text.slice(0, mid).trimEnd() + ELLIPSIS, font) <= max) lo = mid;
    else hi = mid - 1;
  }
  return lo === 0 ? ELLIPSIS : text.slice(0, lo).trimEnd() + ELLIPSIS;
}

/** Word-wrap to `max` wide; past `maxLines` the last line ends with "…". */
export function wrapText(text: string, font: FontSpec, max: number, measure: Measure, maxLines = 6): string[] {
  const lines: string[] = [];
  for (const para of text.split(/\n+/)) {
    const words = para.trim().split(/\s+/).filter(Boolean);
    let line = "";
    for (const word of words) {
      const next = line ? `${line} ${word}` : word;
      if (measure(next, font) <= max || !line) line = next;
      else {
        lines.push(line);
        line = word;
      }
    }
    if (line) lines.push(line);
  }
  const fitted = lines.map((l) => fitText(l, font, max, measure));
  if (fitted.length <= maxLines) return fitted;
  const kept = fitted.slice(0, maxLines);
  kept[maxLines - 1] = fitText(`${kept[maxLines - 1]} ${ELLIPSIS}`, font, max, measure);
  if (!kept[maxLines - 1].endsWith(ELLIPSIS)) kept[maxLines - 1] += ELLIPSIS;
  return kept;
}

/** What a cell or a value shows: "—" for anything missing or blank, never an invented 0. */
export function shown(value: string | null | undefined): string {
  if (value === null || value === undefined) return DASH;
  const t = String(value).trim();
  return t === "" || t === "NaN" || t === "Infinity" || t === "-Infinity" || t === "undefined" || t === "null" ? DASH : t;
}
const isMissing = (text: string) => text === DASH;

function cellOf(cell: Cell): CellObj {
  return cell !== null && typeof cell === "object" ? cell : { text: cell };
}

const TONE_COLOR: Record<CardTone, ColorKey> = { up: "up", down: "down", warn: "warn", muted: "muted", accent: "accent" };
const LIGHT_COLOR: Record<"green" | "amber" | "red", ColorKey> = { green: "upFill", amber: "warn", red: "downFill" };

// ----------------------------------------------------------------------------- fonts and spacing

const PAD = 44;
const STRIPE = 6;
const GAP = 26;
const F = {
  brand: { size: 15, weight: 600 } as FontSpec,
  title: { size: 30, weight: 700 } as FontSpec,
  subtitle: { size: 15.5, weight: 400 } as FontSpec,
  badge: { size: 12.5, weight: 600 } as FontSpec,
  blockTitle: { size: 12, weight: 600 } as FontSpec,
  statLabel: { size: 12.5, weight: 500 } as FontSpec,
  statValue: { size: 21, weight: 600, mono: true } as FontSpec,
  statValueSmall: { size: 17, weight: 600, mono: true } as FontSpec,
  statNote: { size: 12, weight: 400 } as FontSpec,
  th: { size: 12, weight: 600 } as FontSpec,
  td: { size: 14, weight: 400 } as FontSpec,
  tdMono: { size: 13.5, weight: 400, mono: true } as FontSpec,
  text: { size: 14.5, weight: 400 } as FontSpec,
  small: { size: 12.5, weight: 400 } as FontSpec,
  axis: { size: 11.5, weight: 400, mono: true } as FontSpec,
  heroValue: { size: 40, weight: 700, mono: true } as FontSpec,
  heroChange: { size: 18, weight: 600, mono: true } as FontSpec,
  chip: { size: 13, weight: 500 } as FontSpec,
  chipValue: { size: 13, weight: 600, mono: true } as FontSpec,
};

interface Ctx {
  ops: Op[];
  measure: Measure;
}

function text(c: Ctx, x: number, y: number, str: string, font: FontSpec, color: Paint, align: Align = "left") {
  if (str) c.ops.push({ op: "text", x, y, text: str, font, color, align });
}

/** A block's small heading. Returns the height it used. */
function blockTitle(c: Ctx, title: string | undefined, x: number, y: number, w: number): number {
  if (!title) return 0;
  text(c, x, y + 8, fitText(title.toUpperCase(), F.blockTitle, w, c.measure), F.blockTitle, "faint");
  return 26;
}

// ----------------------------------------------------------------------------- blocks

function layoutStats(c: Ctx, b: StatsBlock, x: number, y: number, w: number): number {
  let h = blockTitle(c, b.title, x, y, w);
  const n = b.items.length;
  if (n === 0) return h;
  const most = Math.max(1, Math.min(6, Math.floor((w + 12) / 172)));
  const rowsWanted = Math.ceil(n / most);
  const cols = Math.max(1, Math.min(most, b.columns ?? Math.ceil(n / rowsWanted)));
  const gap = 12;
  const cellW = (w - gap * (cols - 1)) / cols;
  const hasNote = b.items.some((i) => i.note);
  const cellH = hasNote ? 88 : 68;
  b.items.forEach((item, i) => {
    const cx = x + (i % cols) * (cellW + gap);
    const cy = y + h + Math.floor(i / cols) * (cellH + gap);
    c.ops.push({ op: "rect", x: cx, y: cy, w: cellW, h: cellH, fill: "surface2", radius: 10 });
    const inner = cellW - 28;
    text(c, cx + 14, cy + 20, fitText(item.label, F.statLabel, inner, c.measure), F.statLabel, "muted");
    const value = shown(item.value);
    const font = c.measure(value, F.statValue) <= inner ? F.statValue : F.statValueSmall;
    const color: Paint = isMissing(value) ? "faint" : item.tone ? TONE_COLOR[item.tone] : "ink";
    text(c, cx + 14, cy + 46, fitText(value, font, inner, c.measure), font, color);
    if (item.note) text(c, cx + 14, cy + 71, fitText(item.note, F.statNote, inner, c.measure), F.statNote, "faint");
  });
  const rows = Math.ceil(n / cols);
  return h + rows * cellH + (rows - 1) * gap;
}

const CELL_PAD = 12;
const ROW_H = 30;
const HEAD_H = 32;

interface TablePlan {
  widths: number[];
  shownCols: number;
  rows: Cell[][];
  note: string | null;
}

/** Column widths that fit `w`: text columns are narrowed first, then trailing columns are left out (and counted). */
export function planTable(b: TableBlock, w: number, measure: Measure): TablePlan {
  const maxRows = Math.max(1, b.maxRows ?? DEFAULT_MAX_ROWS);
  const rows = b.rows.slice(0, maxRows);
  const total = Math.max(b.total ?? b.rows.length, b.rows.length);
  const natural = b.columns.map((col, j) => {
    const mono = col.mono ?? col.align === "right";
    let widest = measure(col.header.toUpperCase(), F.th);
    for (const row of rows) {
      const cell = cellOf(row[j]);
      const base = mono ? F.tdMono : F.td;
      widest = Math.max(widest, measure(shown(cell.text), cell.bold ? { ...base, weight: 600 } : base));
    }
    const padded = Math.ceil(widest) + CELL_PAD * 2;
    return Math.max(col.minWidth ?? 0, Math.min(padded, col.maxWidth ?? Infinity));
  });
  const widths = [...natural];
  const sum = () => widths.reduce((a, v) => a + v, 0);
  if (sum() > w) {
    // 1. narrow the text columns (their text is cut with "…") down to a readable minimum
    const floor = (j: number) => Math.min(natural[j], b.columns[j].minWidth ?? 120);
    const flexible = b.columns.map((col, j) => ((col.align ?? "left") === "left" ? j : -1)).filter((j) => j >= 0);
    let over = sum() - w;
    const room = flexible.reduce((a, j) => a + (natural[j] - floor(j)), 0);
    if (room > 0) {
      const take = Math.min(1, over / room);
      for (const j of flexible) widths[j] = natural[j] - (natural[j] - floor(j)) * take;
      over = sum() - w;
    }
    // 2. still too wide: leave out columns from the right, never the first one
    while (over > 0.5 && widths.length > 1) {
      widths.pop();
      over = sum() - w;
    }
    if (widths.length === 1 && widths[0] > w) widths[0] = w;
  }
  const shownCols = widths.length;
  const extra = w - sum();
  if (extra > 0) {
    const share = widths.map((v) => v / sum());
    for (let j = 0; j < widths.length; j++) widths[j] += extra * share[j];
  }
  const unit = b.unit ?? "rows";
  const parts: string[] = [];
  if (rows.length < total) parts.push(`Showing ${fmtNumber(rows.length, 0)} of ${fmtNumber(total, 0)} ${unit}`);
  if (shownCols < b.columns.length) parts.push(`${parts.length ? "" : "Showing "}${shownCols} of ${b.columns.length} columns`);
  const note = [parts.join(" and "), b.note].filter(Boolean).join(". ");
  return { widths, shownCols, rows, note: note ? (/[.!?]$/.test(note) ? note : `${note}.`) : null };
}

function layoutTable(c: Ctx, b: TableBlock, x: number, y: number, w: number): number {
  let h = blockTitle(c, b.title, x, y, w);
  const plan = planTable(b, w, c.measure);
  const cols = b.columns.slice(0, plan.shownCols);
  const top = y + h;
  const tableH = HEAD_H + plan.rows.length * ROW_H;
  c.ops.push({ op: "rect", x, y: top, w, h: HEAD_H, fill: "surface2", radius: 8 });
  const edge = (j: number) => x + plan.widths.slice(0, j).reduce((a, v) => a + v, 0);
  const anchor = (j: number, align: Align) =>
    align === "right" ? edge(j) + plan.widths[j] - CELL_PAD : align === "center" ? edge(j) + plan.widths[j] / 2 : edge(j) + CELL_PAD;
  cols.forEach((col, j) => {
    const align = col.align ?? "left";
    text(c, anchor(j, align), top + HEAD_H / 2, fitText(col.header.toUpperCase(), F.th, plan.widths[j] - CELL_PAD * 2, c.measure), F.th, "muted", align);
  });
  plan.rows.forEach((row, i) => {
    const ry = top + HEAD_H + i * ROW_H;
    const tone = b.rowTones?.[i];
    if (tone === "up" || tone === "down") {
      c.ops.push({ op: "rect", x, y: ry, w, h: ROW_H, fill: tone === "up" ? "upSoft" : "downSoft", alpha: 0.55 });
      c.ops.push({ op: "rect", x, y: ry + 5, w: 3, h: ROW_H - 10, fill: tone === "up" ? "upFill" : "downFill", radius: 1.5 });
    }
    cols.forEach((col, j) => {
      const cell = cellOf(row[j]);
      const align = col.align ?? "left";
      const mono = col.mono ?? align === "right";
      const base = mono ? F.tdMono : F.td;
      const font = cell.bold ? { ...base, weight: 600 as const } : base;
      const value = shown(cell.text);
      if (cell.fill) {
        const fill: ColorKey = cell.fill === "up" ? "upSoft" : cell.fill === "warn" ? "warnSoft" : "accentSoft";
        c.ops.push({ op: "rect", x: edge(j) + 2, y: ry + 2, w: plan.widths[j] - 4, h: ROW_H - 4, fill, radius: 5 });
      }
      if (cell.outline) c.ops.push({ op: "rect", x: edge(j) + 2, y: ry + 2, w: plan.widths[j] - 4, h: ROW_H - 4, stroke: "accent", lineWidth: 2, radius: 5 });
      const color: Paint = isMissing(value) ? "faint" : cell.tone ? TONE_COLOR[cell.tone] : j === 0 || cell.bold ? "ink" : mono ? "ink" : "muted";
      text(c, anchor(j, align), ry + ROW_H / 2, fitText(value, font, plan.widths[j] - CELL_PAD * 2, c.measure), font, color, align);
    });
    if (i < plan.rows.length - 1) c.ops.push({ op: "line", x1: x, y1: ry + ROW_H, x2: x + w, y2: ry + ROW_H, color: "border", width: 1 });
  });
  h += tableH;
  if (plan.rows.length === 0) {
    text(c, x + CELL_PAD, top + HEAD_H + 16, "Nothing to show.", F.small, "muted");
    h += 32;
  }
  c.ops.push({ op: "line", x1: x, y1: y + h, x2: x + w, y2: y + h, color: "border", width: 1 });
  if (plan.note) {
    const lines = wrapText(plan.note, F.small, w, c.measure, 2);
    lines.forEach((l, i) => text(c, x, y + h + 18 + i * 18, l, F.small, "faint"));
    h += 10 + lines.length * 18;
  }
  return h;
}

function layoutImage(c: Ctx, b: ImageBlock, x: number, y: number, w: number): number {
  let h = blockTitle(c, b.title, x, y, w);
  if (b.source && b.width > 0 && b.height > 0) {
    const scale = Math.min(w / b.width, (b.maxHeight ?? 680) / b.height);
    const iw = b.width * scale;
    const ih = b.height * scale;
    const ix = x + (w - iw) / 2;
    c.ops.push({ op: "image", x: ix, y: y + h, w: iw, h: ih, source: b.source });
    c.ops.push({ op: "rect", x: ix, y: y + h, w: iw, h: ih, stroke: "border", lineWidth: 1, radius: 8 });
    h += ih;
  } else {
    c.ops.push({ op: "rect", x, y: y + h, w, h: 72, fill: "surface2", radius: 10 });
    text(c, x + w / 2, y + h + 36, "The chart could not be drawn into this image.", F.small, "muted", "center");
    h += 72;
  }
  if (b.legend?.length) {
    let lx = x;
    let ly = y + h + 20;
    for (const item of b.legend) {
      const label = fitText(item.label, F.small, w - 30, c.measure);
      const need = 26 + c.measure(label, F.small) + 20;
      if (lx > x && lx + need - 20 > x + w) {
        lx = x;
        ly += 22;
      }
      c.ops.push({ op: "line", x1: lx, y1: ly, x2: lx + 18, y2: ly, color: item.color, width: 3, dash: item.dashed ? [5, 3] : undefined });
      text(c, lx + 26, ly, label, F.small, "muted");
      lx += need;
    }
    h = ly + 12 - y;
  }
  if (b.caption) {
    const lines = wrapText(b.caption, F.small, w, c.measure, 3);
    lines.forEach((l, i) => text(c, x, y + h + 16 + i * 18, l, F.small, "faint"));
    h += 8 + lines.length * 18;
  }
  return h;
}

function layoutText(c: Ctx, b: TextBlock, x: number, y: number, w: number): number {
  let h = blockTitle(c, b.title, x, y, w);
  const color: Paint = b.tone === "warn" ? "warn" : b.tone === "ink" ? "ink" : "muted";
  const pad = b.boxed ? 14 : 0;
  const lines = wrapText(b.text, F.text, w - pad * 2 - (b.boxed ? 6 : 0), c.measure, b.maxLines ?? 6);
  const lineH = 21;
  const boxH = lines.length * lineH + pad * 2;
  if (b.boxed) {
    c.ops.push({ op: "rect", x, y: y + h, w, h: boxH, fill: b.tone === "warn" ? "warnSoft" : "accentSoft", radius: 10 });
    c.ops.push({ op: "rect", x, y: y + h, w: 4, h: boxH, fill: b.tone === "warn" ? "warn" : "accent", radius: 2 });
  }
  lines.forEach((l, i) => text(c, x + pad + (b.boxed ? 6 : 0), y + h + pad + i * lineH + lineH / 2, l, F.text, b.boxed && b.tone !== "warn" ? "ink" : color));
  return h + boxH;
}

function layoutHero(c: Ctx, b: HeroBlock, x: number, y: number, w: number): number {
  let h = 0;
  if (b.label) {
    text(c, x, y + 8, fitText(b.label.toUpperCase(), F.blockTitle, w, c.measure), F.blockTitle, "faint");
    h += 24;
  }
  const value = shown(b.value);
  const valueText = fitText(value, F.heroValue, w, c.measure);
  text(c, x, y + h + 24, valueText, F.heroValue, isMissing(value) ? "faint" : "ink");
  const valueW = c.measure(valueText, F.heroValue);
  h += 50;
  if (b.change) {
    const tone: Paint = b.change.tone ? TONE_COLOR[b.change.tone] : "muted";
    if (valueW + 16 + c.measure(b.change.text, F.heroChange) <= w) text(c, x + valueW + 16, y + h - 22, b.change.text, F.heroChange, tone);
    else {
      text(c, x, y + h + 12, fitText(b.change.text, F.heroChange, w, c.measure), F.heroChange, tone);
      h += 26;
    }
  }
  if (b.note) {
    text(c, x, y + h + 12, fitText(b.note, F.small, w, c.measure), F.small, "muted");
    h += 24;
  }
  return h;
}

/** Round steps for an axis: about `count` ticks between lo and hi. */
export function niceTicks(lo: number, hi: number, count = 4): number[] {
  if (!(hi > lo)) return [lo];
  const raw = (hi - lo) / count;
  const pow = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * pow).find((s) => s >= raw) ?? raw;
  const ticks: number[] = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) ticks.push(Number(v.toPrecision(12)));
  return ticks;
}

function layoutLine(c: Ctx, b: LineBlock, x: number, y: number, w: number): number {
  let h = blockTitle(c, b.title, x, y, w);
  const height = b.height ?? 230;
  const present = b.points.filter((p) => isNum(p.v));
  const top = y + h;
  if (present.length < 2) {
    c.ops.push({ op: "rect", x, y: top, w, h: 64, fill: "surface2", radius: 10 });
    text(c, x + w / 2, top + 32, fitText(b.empty ?? "Not enough prices are loaded to draw this line.", F.small, w - 24, c.measure), F.small, "muted", "center");
    return h + 64;
  }
  const format = b.format ?? ((v: number) => fmtNumber(v, Math.abs(v) >= 1000 ? 0 : 2));
  const values = present.map((p) => p.v as number);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const padV = (max - min || Math.abs(max) || 1) * 0.08;
  const lo = min - padV;
  const hi = max + padV;
  const ticks = niceTicks(lo, hi, 4).filter((t) => t >= lo && t <= hi);
  const axisW = Math.ceil(Math.max(...ticks.map((t) => c.measure(format(t), F.axis)), 0)) + 12;
  const plotW = w - axisW;
  const plotH = height - 26;
  const n = b.points.length;
  const px = (i: number) => x + (n === 1 ? 0 : (i / (n - 1)) * plotW);
  const py = (v: number) => top + plotH - ((v - lo) / (hi - lo)) * plotH;
  for (const t of ticks) {
    c.ops.push({ op: "line", x1: x, y1: py(t), x2: x + plotW, y2: py(t), color: "grid", width: 1 });
    text(c, x + w, py(t), format(t), F.axis, "muted", "right");
  }
  c.ops.push({ op: "line", x1: x, y1: top + plotH, x2: x + plotW, y2: top + plotH, color: "border", width: 1 });
  // one polyline per unbroken run: a missing day is a gap, never a zero
  let run: [number, number][] = [];
  const flush = () => {
    if (run.length > 1) c.ops.push({ op: "poly", points: run, color: "accent", width: 2, fillTo: top + plotH, fillAlpha: 0.1 });
    else if (run.length === 1) c.ops.push({ op: "circle", cx: run[0][0], cy: run[0][1], r: 1.5, fill: "accent" });
    run = [];
  };
  b.points.forEach((p, i) => {
    if (isNum(p.v)) run.push([px(i), py(p.v)]);
    else flush();
  });
  flush();
  let lastIndex = n - 1;
  while (lastIndex > 0 && !isNum(b.points[lastIndex].v)) lastIndex--;
  const last = b.points[lastIndex];
  if (isNum(last.v)) c.ops.push({ op: "circle", cx: px(lastIndex), cy: py(last.v), r: 4, fill: "accent", stroke: "surface", lineWidth: 2 });
  const marks = [0, Math.round((n - 1) / 4), Math.round((n - 1) / 2), Math.round(((n - 1) * 3) / 4), n - 1];
  marks.forEach((i, k) => {
    const align: Align = k === 0 ? "left" : k === marks.length - 1 ? "right" : "center";
    text(c, px(i), top + plotH + 15, fmtDate(b.points[i].t), F.axis, "muted", align);
  });
  h += height;
  if (b.caption) {
    const lines = wrapText(b.caption, F.small, w, c.measure, 2);
    lines.forEach((l, i) => text(c, x, y + h + 14 + i * 18, l, F.small, "faint"));
    h += 6 + lines.length * 18;
  }
  return h;
}

function layoutRange(c: Ctx, b: RangeBlock, x: number, y: number, w: number): number {
  let h = 0;
  if (b.title) {
    text(c, x, y + 8, b.title.toUpperCase(), F.blockTitle, "faint");
    if (b.note) text(c, x + w, y + 8, fitText(b.note, F.small, w - c.measure(b.title.toUpperCase(), F.blockTitle) - 16, c.measure), F.small, "muted", "right");
    h += 26;
  }
  if (!isNum(b.low) || !isNum(b.high) || !isNum(b.value)) {
    text(c, x, y + h + 10, fitText(`${DASH}  ${b.reason ?? "Not available: a full year of prices is not loaded."}`, F.small, w, c.measure), F.small, "faint");
    return h + 24;
  }
  const span = b.high - b.low;
  const pos = span > 0 ? Math.min(1, Math.max(0, (b.value - b.low) / span)) : 0.5;
  const ty = y + h + 8;
  c.ops.push({ op: "rect", x, y: ty - 4, w, h: 8, fill: "surface3", radius: 4 });
  if (pos > 0) c.ops.push({ op: "rect", x, y: ty - 4, w: Math.max(8, w * pos), h: 8, fill: "accent", radius: 4, alpha: 0.35 });
  c.ops.push({ op: "circle", cx: x + w * pos, cy: ty, r: 8, fill: "accent", stroke: "surface", lineWidth: 3 });
  text(c, x, ty + 26, b.lowText, F.tdMono, "ink");
  text(c, x + w, ty + 26, b.highText, F.tdMono, "ink", "right");
  return h + 44;
}

function layoutChips(c: Ctx, b: ChipsBlock, x: number, y: number, w: number): number {
  let h = blockTitle(c, b.title, x, y, w);
  if (b.chips.length === 0) return h;
  const chipH = 30;
  const gap = 8;
  let cx = x;
  let cy = y + h;
  for (const chip of b.chips) {
    const hasDot = chip.light !== undefined;
    const tone = chip.tone ?? "neutral";
    const value = chip.value === undefined ? null : shown(chip.value);
    const room = w - 24 - (hasDot ? 16 : 0) - (value ? c.measure(value, F.chipValue) + 8 : 0);
    const label = fitText(chip.label, F.chip, room, c.measure);
    const chipW = 12 + (hasDot ? 16 : 0) + c.measure(label, F.chip) + (value ? 8 + c.measure(value, F.chipValue) : 0) + 12;
    if (cx > x && cx + chipW > x + w + 0.5) {
      cx = x;
      cy += chipH + gap;
    }
    const fill: ColorKey = tone === "up" ? "upSoft" : tone === "down" ? "downSoft" : tone === "warn" ? "warnSoft" : tone === "accent" ? "accentSoft" : "surface2";
    const ink: ColorKey = tone === "up" ? "up" : tone === "down" ? "down" : tone === "warn" ? "warn" : tone === "accent" ? "accent" : "muted";
    c.ops.push({ op: "rect", x: cx, y: cy, w: chipW, h: chipH, fill, radius: chipH / 2 });
    let tx = cx + 12;
    if (hasDot) {
      if (chip.light) c.ops.push({ op: "circle", cx: tx + 4, cy: cy + chipH / 2, r: 4.5, fill: LIGHT_COLOR[chip.light] });
      else c.ops.push({ op: "circle", cx: tx + 4, cy: cy + chipH / 2, r: 4, stroke: "borderStrong", lineWidth: 1.5 });
      tx += 16;
    }
    text(c, tx, cy + chipH / 2, label, F.chip, ink);
    if (value) text(c, tx + c.measure(label, F.chip) + 8, cy + chipH / 2, value, F.chipValue, isMissing(value) ? "faint" : tone === "neutral" ? "ink" : ink);
    cx += chipW + gap;
  }
  return cy + chipH - y;
}

function layoutRow(c: Ctx, b: RowBlock, x: number, y: number, w: number): number {
  const n = b.blocks.length;
  if (n === 0) return 0;
  const gap = 32;
  const weights = b.blocks.map((_, i) => Math.max(0.1, b.weights?.[i] ?? 1));
  const sum = weights.reduce((a, v) => a + v, 0);
  const free = w - gap * (n - 1);
  let cx = x;
  let tallest = 0;
  b.blocks.forEach((child, i) => {
    const cw = (free * weights[i]) / sum;
    tallest = Math.max(tallest, layoutBlock(c, child, cx, y, cw));
    cx += cw + gap;
  });
  return tallest;
}

function layoutBlock(c: Ctx, b: Block, x: number, y: number, w: number): number {
  switch (b.type) {
    case "stats": return layoutStats(c, b, x, y, w);
    case "table": return layoutTable(c, b, x, y, w);
    case "image": return layoutImage(c, b, x, y, w);
    case "text": return layoutText(c, b, x, y, w);
    case "hero": return layoutHero(c, b, x, y, w);
    case "line": return layoutLine(c, b, x, y, w);
    case "range": return layoutRange(c, b, x, y, w);
    case "chips": return layoutChips(c, b, x, y, w);
    case "row": return layoutRow(c, b, x, y, w);
  }
}

// ----------------------------------------------------------------------------- the card

const BASIS_WORDS: Record<string, string> = { C: "Consolidated (C)", S: "Standalone (S)" };

function layoutBadges(c: Ctx, badges: CardBadge[], x: number, yMid: number, maxRight: number): number {
  let bx = x;
  for (const badge of badges) {
    const tone = badge.tone ?? "neutral";
    const bw = c.measure(badge.text, F.badge) + 18;
    if (bx + bw > maxRight) break;
    const fill: ColorKey = tone === "accent" ? "accentSoft" : tone === "up" ? "upSoft" : tone === "down" ? "downSoft" : tone === "warn" ? "warnSoft" : "surface3";
    const ink: ColorKey = tone === "accent" ? "accent" : tone === "up" ? "up" : tone === "down" ? "down" : tone === "warn" ? "warn" : "muted";
    c.ops.push({ op: "rect", x: bx, y: yMid - 12, w: bw, h: 24, fill, radius: 6 });
    text(c, bx + 9, yMid, badge.text, F.badge, ink);
    bx += bw + 8;
  }
  return bx - x;
}

/**
 * The whole card as positioned drawing operations. Pure: the same spec and measurer always give the same layout.
 * `sections` are the boxes of the header, each top-level block and the footer, top to bottom.
 */
export function layoutCard(spec: ShareSpec, measure: Measure, opts: { width?: number } = {}): CardLayout {
  const width = opts.width ?? CARD_WIDTH;
  const c: Ctx = { ops: [], measure };
  const x = PAD;
  const w = width - PAD * 2;
  const sections: Section[] = [];

  // ---- header: title and badges on the left, the Market Lens mark on the right
  let y = STRIPE + 34;
  const headerTop = y;
  const brandW = 30 + measure(BRAND, F.brand);
  c.ops.push({ op: "logo", x: x + w - brandW, y: y + 4, size: 24, color: "accent" });
  text(c, x + w, y + 16, BRAND, F.brand, "ink", "right");
  const titleRoom = w - brandW - 28;
  const badges = spec.badges ?? [];
  const badgesW = badges.reduce((a, b) => a + measure(b.text, F.badge) + 26, 0);
  const title = fitText(spec.title, F.title, titleRoom, measure);
  const titleW = measure(title, F.title);
  text(c, x, y + 17, title, F.title, "ink");
  if (badges.length && titleW + 14 + badgesW <= titleRoom) {
    layoutBadges(c, badges, x + titleW + 14, y + 18, x + titleRoom);
    y += 40;
  } else if (badges.length) {
    y += 46;
    layoutBadges(c, badges, x, y + 12, x + w);
    y += 30;
  } else y += 40;
  if (spec.subtitle) {
    const lines = wrapText(spec.subtitle, F.subtitle, w, measure, 4);
    lines.forEach((l, i) => text(c, x, y + 16 + i * 22, l, F.subtitle, "muted"));
    y += 8 + lines.length * 22;
  }
  y += 14;
  c.ops.push({ op: "line", x1: x, y1: y, x2: x + w, y2: y, color: "border", width: 1 });
  sections.push({ kind: "header", x, y: headerTop, w, h: y - headerTop });
  y += GAP;

  // ---- blocks, one under another
  spec.blocks.forEach((block, index) => {
    const h = layoutBlock(c, block, x, y, w);
    sections.push({ kind: block.type, index, x, y, w, h });
    y += h + GAP;
  });

  // ---- footer: source, as-of date, basis, Market Lens and the disclaimer. Always there.
  const footerTop = y;
  c.ops.push({ op: "line", x1: x, y1: y, x2: x + w, y2: y, color: "border", width: 1 });
  y += 14;
  const right = [`As of ${shown(spec.footer.asOf)}`, spec.footer.basis ? BASIS_WORDS[spec.footer.basis] : null].filter(Boolean).join("  ·  ");
  const rightW = measure(right, F.small);
  text(c, x + w, y + 10, right, { ...F.small, weight: 600 }, "muted", "right");
  const sourceLines = wrapText(`Source: ${shown(spec.footer.source)}`, F.small, w - rightW - 40, measure, 2);
  sourceLines.forEach((l, i) => text(c, x, y + 10 + i * 18, l, F.small, "muted"));
  y += 6 + sourceLines.length * 18;
  c.ops.push({ op: "logo", x, y: y + 2, size: 16, color: "accent" });
  text(c, x + 22, y + 10, `${BRAND}  ·  ${DISCLAIMER}`, F.small, "faint");
  y += 22;
  sections.push({ kind: "footer", x, y: footerTop, w, h: y - footerTop });
  y += PAD - 14;

  const ops: Op[] = [
    { op: "rect", x: 0, y: 0, w: width, h: y, fill: "surface" },
    { op: "rect", x: 0, y: 0, w: width, h: STRIPE, fill: "accent" },
    ...c.ops,
  ];
  return { width, height: Math.ceil(y), sections, ops };
}

// ----------------------------------------------------------------------------- the painter

function roundRectPath(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  const radius = Math.max(0, Math.min(r, w / 2, h / 2));
  ctx.beginPath();
  ctx.moveTo(x + radius, y);
  ctx.arcTo(x + w, y, x + w, y + h, radius);
  ctx.arcTo(x + w, y + h, x, y + h, radius);
  ctx.arcTo(x, y + h, x, y, radius);
  ctx.arcTo(x, y, x + w, y, radius);
  ctx.closePath();
}

/** The Market Lens mark (a lens with a rising line), the same drawing as the sidebar logo. */
function drawLogo(ctx: CanvasRenderingContext2D, x: number, y: number, size: number, color: string) {
  const k = size / 24;
  ctx.save();
  ctx.translate(x, y);
  ctx.scale(k, k);
  ctx.strokeStyle = color;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.lineWidth = 2.2;
  ctx.beginPath();
  ctx.arc(10.5, 10.5, 7, 0, Math.PI * 2);
  ctx.stroke();
  ctx.lineWidth = 1.8;
  ctx.beginPath();
  ctx.moveTo(6.6, 12.4);
  ctx.lineTo(9.1, 9.8);
  ctx.lineTo(11.1, 11.5);
  ctx.lineTo(14, 7.9);
  ctx.stroke();
  ctx.lineWidth = 2.4;
  ctx.beginPath();
  ctx.moveTo(15.8, 15.8);
  ctx.lineTo(21, 21);
  ctx.stroke();
  ctx.restore();
}

/** A measurer backed by a real canvas, using the same fonts the painter draws with. */
export function canvasMeasure(theme: Pick<Theme, "sans" | "mono"> = LIGHT_THEME): Measure {
  const ctx = document.createElement("canvas").getContext("2d");
  if (!ctx) throw new Error("This browser cannot draw images (no 2D canvas).");
  return (str, font) => {
    ctx.font = fontCss(font, theme);
    return ctx.measureText(str).width;
  };
}

/** Paint a layout. `scale` 2 gives a sharp picture on Retina screens and in print. */
export function paintCard(layout: CardLayout, theme: Theme, opts: { scale?: number; canvas?: HTMLCanvasElement } = {}): HTMLCanvasElement {
  const scale = opts.scale ?? CARD_SCALE;
  const canvas = opts.canvas ?? document.createElement("canvas");
  canvas.width = Math.round(layout.width * scale);
  canvas.height = Math.round(layout.height * scale);
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("This browser cannot draw images (no 2D canvas).");
  const paint = (p: Paint): string => (p in theme ? (theme as unknown as Record<string, string>)[p] : p);
  ctx.setTransform(scale, 0, 0, scale, 0, 0);
  ctx.textBaseline = "middle";
  for (const op of layout.ops) {
    ctx.globalAlpha = 1;
    ctx.setLineDash([]);
    switch (op.op) {
      case "rect": {
        ctx.globalAlpha = op.alpha ?? 1;
        if (op.radius) roundRectPath(ctx, op.x, op.y, op.w, op.h, op.radius);
        else {
          ctx.beginPath();
          ctx.rect(op.x, op.y, op.w, op.h);
        }
        if (op.fill) {
          ctx.fillStyle = paint(op.fill);
          ctx.fill();
        }
        if (op.stroke) {
          ctx.strokeStyle = paint(op.stroke);
          ctx.lineWidth = op.lineWidth ?? 1;
          ctx.stroke();
        }
        break;
      }
      case "text":
        ctx.font = fontCss(op.font, theme);
        ctx.fillStyle = paint(op.color);
        ctx.textAlign = op.align;
        ctx.fillText(op.text, op.x, op.y);
        break;
      case "line":
        ctx.strokeStyle = paint(op.color);
        ctx.lineWidth = op.width;
        ctx.lineCap = "round";
        if (op.dash) ctx.setLineDash(op.dash);
        ctx.beginPath();
        // hairlines land on a pixel centre so they stay crisp
        ctx.moveTo(op.x1, op.y1 === op.y2 && op.width === 1 ? Math.round(op.y1) + 0.5 / scale : op.y1);
        ctx.lineTo(op.x2, op.y1 === op.y2 && op.width === 1 ? Math.round(op.y2) + 0.5 / scale : op.y2);
        ctx.stroke();
        break;
      case "poly": {
        if (op.points.length < 2) break;
        const color = paint(op.color);
        if (op.fillTo !== undefined) {
          ctx.globalAlpha = op.fillAlpha ?? 0.1;
          ctx.fillStyle = color;
          ctx.beginPath();
          ctx.moveTo(op.points[0][0], op.fillTo);
          for (const [px, py] of op.points) ctx.lineTo(px, py);
          ctx.lineTo(op.points[op.points.length - 1][0], op.fillTo);
          ctx.closePath();
          ctx.fill();
          ctx.globalAlpha = 1;
        }
        ctx.strokeStyle = color;
        ctx.lineWidth = op.width;
        ctx.lineJoin = "round";
        ctx.lineCap = "round";
        ctx.beginPath();
        ctx.moveTo(op.points[0][0], op.points[0][1]);
        for (const [px, py] of op.points.slice(1)) ctx.lineTo(px, py);
        ctx.stroke();
        break;
      }
      case "circle":
        ctx.beginPath();
        ctx.arc(op.cx, op.cy, op.r, 0, Math.PI * 2);
        if (op.fill) {
          ctx.fillStyle = paint(op.fill);
          ctx.fill();
        }
        if (op.stroke) {
          ctx.strokeStyle = paint(op.stroke);
          ctx.lineWidth = op.lineWidth ?? 1;
          ctx.stroke();
        }
        break;
      case "image":
        ctx.save();
        roundRectPath(ctx, op.x, op.y, op.w, op.h, 8);
        ctx.clip();
        ctx.imageSmoothingEnabled = true;
        ctx.imageSmoothingQuality = "high";
        ctx.drawImage(op.source, op.x, op.y, op.w, op.h);
        ctx.restore();
        break;
      case "logo":
        drawLogo(ctx, op.x, op.y, op.size, paint(op.color));
        break;
    }
  }
  ctx.globalAlpha = 1;
  return canvas;
}
