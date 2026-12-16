import { Check, ChevronDown, Copy, FileDown, FileImage, FileText, ImageDown, Loader2, Share2, TriangleAlert } from "lucide-react";
import { type ReactNode, type RefObject, useEffect, useRef, useState } from "react";
import { Button, type ButtonProps } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { isNative } from "@/lib/native";
import { canCopyImage, findChartSvg, readTheme, type ShareFormat, type ShareMode, type ShareOutcome, type ShareSpec, shareCard, svgToImage } from "@/lib/share";
import { type ChartShare, chartSpec } from "@/lib/share/specs";
import { cn } from "@/lib/utils";
import { PersonalExportDialog } from "@/pages/portfolio/shared";

type State = { kind: "idle" } | { kind: "busy" } | { kind: "done"; text: string } | { kind: "failed"; text: string };

const DONE: Record<ShareOutcome, string> = { shared: "Shared", saved: "Saved", copied: "Copied", cancelled: "" };

export interface ShareMenuProps {
  /** Builds the card when an item is chosen, so the picture shows what is on screen at that moment. */
  spec: () => ShareSpec | Promise<ShareSpec>;
  /** File name without an extension, for example "RELIANCE_snapshot". */
  filename: string;
  label?: string;
  /** What the card shows, for the button's tooltip ("the screen results"). */
  what?: string;
  disabled?: boolean;
  /** Only the icon (for chart corners). */
  compact?: boolean;
  size?: ButtonProps["size"];
  variant?: ButtonProps["variant"];
  className?: string;
  /**
   * Set when the card holds personal data (a portfolio). Nothing is made or shared until the privacy warning
   * has been confirmed. The text names the thing, for example "The picture".
   */
  personal?: string;
  /** More menu items, shown under the image and PDF ones. */
  children?: ReactNode;
}

/**
 * One button for sharing any card as a picture or a PDF. In the Mac app "Share" opens the macOS share sheet
 * and "Save" a Save panel; in a plain browser there is no share sheet, so files are downloaded and the menu says so.
 */
export function ShareMenu({ spec, filename, label = "Share", what, disabled, compact, size, variant, className, personal, children }: ShareMenuProps) {
  const [state, setState] = useState<State>({ kind: "idle" });
  const [pending, setPending] = useState<{ format: ShareFormat; mode: ShareMode } | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      if (timer.current) clearTimeout(timer.current);
    };
  }, []);

  const inApp = isNative();
  const copy = canCopyImage();
  const settle = (next: State) => {
    if (!alive.current) return;
    setState(next);
    if (timer.current) clearTimeout(timer.current);
    if (next.kind === "done" || next.kind === "failed") {
      timer.current = setTimeout(() => alive.current && setState({ kind: "idle" }), next.kind === "failed" ? 6000 : 2500);
    }
  };

  const run = async (format: ShareFormat, mode: ShareMode) => {
    settle({ kind: "busy" });
    try {
      const outcome = await shareCard(await spec(), { format, mode, filename });
      settle(outcome === "cancelled" ? { kind: "idle" } : { kind: "done", text: !inApp && outcome === "saved" ? "Downloaded" : DONE[outcome] });
    } catch (e) {
      settle({ kind: "failed", text: e instanceof Error && e.message ? e.message : "The picture could not be made." });
    }
  };
  /** Personal data never leaves without the warning first. */
  const choose = (format: ShareFormat, mode: ShareMode) => {
    if (personal) setPending({ format, mode });
    else void run(format, mode);
  };

  const busy = state.kind === "busy";
  const icon = busy ? <Loader2 className="animate-spin" /> : state.kind === "done" ? <Check /> : state.kind === "failed" ? <TriangleAlert /> : <Share2 />;
  const text = busy ? "Preparing…" : state.kind === "done" ? state.text : state.kind === "failed" ? "Could not share" : label;
  const tip = state.kind === "failed" ? state.text : `Share ${what ?? "this"} as a picture or a PDF`;

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button size={compact ? "icon" : size} variant={variant} disabled={disabled || busy} title={tip} aria-label={compact ? `${label}: ${text}` : undefined}
            className={cn("no-print", state.kind === "failed" && "text-down", className)}>
            {icon}
            {compact ? null : <>{text}<ChevronDown /></>}
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent className="w-[232px]">
          {inApp ? (
            <>
              <DropdownMenuItem onSelect={() => choose("png", "share")}><Share2 className="size-3.5 text-muted" />Share image</DropdownMenuItem>
              <DropdownMenuItem onSelect={() => choose("pdf", "share")}><FileText className="size-3.5 text-muted" />Share PDF</DropdownMenuItem>
              <DropdownMenuSeparator />
            </>
          ) : null}
          <DropdownMenuItem onSelect={() => choose("png", "save")}><ImageDown className="size-3.5 text-muted" />Save image…</DropdownMenuItem>
          <DropdownMenuItem onSelect={() => choose("pdf", "save")}><FileDown className="size-3.5 text-muted" />Save PDF…</DropdownMenuItem>
          {copy ? <DropdownMenuItem onSelect={() => choose("png", "copy")}><Copy className="size-3.5 text-muted" />Copy image</DropdownMenuItem> : null}
          {children ? (
            <>
              <DropdownMenuSeparator />
              {children}
            </>
          ) : null}
          <DropdownMenuSeparator />
          <DropdownMenuLabel className="flex items-start gap-1.5 normal-case tracking-normal font-normal leading-snug">
            <FileImage className="mt-px size-3.5 shrink-0" />
            <span>
              {inApp ? "Share opens the Mac share sheet (Mail, Messages, AirDrop, Notes)." : "In a browser the files are downloaded. The Mac share sheet is in the Market Lens app."}
              {personal ? " This card holds personal data: you are asked first." : ""}
            </span>
          </DropdownMenuLabel>
        </DropdownMenuContent>
      </DropdownMenu>
      <span className="sr-only" role="status" aria-live="polite">
        {state.kind === "done" ? state.text : state.kind === "failed" ? `Could not share: ${state.text}` : ""}
      </span>
      {state.kind === "failed" && !compact ? <span className="no-print max-w-[260px] truncate text-[11.5px] text-down" title={state.text}>{state.text}</span> : null}
      {personal ? (
        <PersonalExportDialog open={pending !== null} onOpenChange={(v) => { if (!v) setPending(null); }} what={personal}
          onConfirm={() => {
            const p = pending;
            setPending(null);
            if (p) void run(p.format, p.mode);
          }} />
      ) : null}
    </>
  );
}

/** What a chart's share card needs to say about it. */
export interface ChartShareInfo extends ChartShare {
  /** File name without an extension. */
  filename: string;
}

/**
 * A small share button for a chart drawn as SVG (the Recharts charts). The chart inside `target` is turned into
 * an image with its colours and fonts written in, then framed as a card with its source and date.
 */
export function ChartShareButton({ target, info, className }: { target: RefObject<HTMLElement | null>; info: ChartShareInfo; className?: string }) {
  const spec = async () => {
    const svg = findChartSvg(target.current);
    if (!svg) throw new Error("The chart is not on screen yet.");
    const picture = await svgToImage(svg, { background: readTheme().surface });
    return chartSpec({ source: picture.image, width: picture.width, height: picture.height }, info);
  };
  return <ShareMenu compact variant="ghost" label="Share chart" what="this chart" spec={spec} filename={info.filename} className={cn("size-5 shrink-0", className)} />;
}
