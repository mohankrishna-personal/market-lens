/**
 * Share a card as a PNG or a one-page PDF: through the macOS share sheet or a Save panel inside the app,
 * as a download in a plain browser, or to the clipboard where the platform allows it.
 */
import { isNative, native } from "@/lib/native";
import { canvasMeasure, CARD_SCALE, layoutCard, paintCard, readTheme, type ShareSpec, type Theme } from "./card";
import { dataUrlBytes, pdfFromJpeg } from "./pdf";

export * from "./card";
export { dataUrlBytes, jpegInfo, pdfFromJpeg } from "./pdf";
export { findChartSvg, inlineSvgStyles, svgToImage } from "./svg";

export type ShareFormat = "png" | "pdf";
export type ShareMode = "share" | "save" | "copy";
export type ShareOutcome = "shared" | "saved" | "copied" | "cancelled";

/** CSS pixels to PDF points (96 px = 72 pt = 1 inch). */
const PX_TO_PT = 0.75;

/** Draw the card in the app's current theme and accent. */
export function renderCard(spec: ShareSpec, opts: { theme?: Theme; scale?: number } = {}): HTMLCanvasElement {
  const theme = opts.theme ?? readTheme();
  const layout = layoutCard(spec, canvasMeasure(theme));
  return paintCard(layout, theme, { scale: opts.scale ?? CARD_SCALE });
}

function pngBlob(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("The image could not be made."))), "image/png");
  });
}

/** The card as a file: a PNG, or a PDF whose single page is the card. */
export async function cardBlob(spec: ShareSpec, format: ShareFormat, opts: { theme?: Theme } = {}): Promise<Blob> {
  const canvas = renderCard(spec, opts);
  if (format === "png") return pngBlob(canvas);
  const jpeg = dataUrlBytes(canvas.toDataURL("image/jpeg", 0.92));
  const scale = CARD_SCALE;
  const pdf = pdfFromJpeg(jpeg, { widthPt: (canvas.width / scale) * PX_TO_PT, heightPt: (canvas.height / scale) * PX_TO_PT, title: spec.title });
  return new Blob([pdf as BlobPart], { type: "application/pdf" });
}

/** A safe file name: letters, digits, dot, dash and underscore only. */
export function shareFilename(base: string, format: ShareFormat): string {
  const clean = base.normalize("NFKD").replace(/[^\w.-]+/g, "_").replace(/_+/g, "_").replace(/^[_.]+|[_.]+$/g, "").slice(0, 80);
  return `${clean || "market_lens"}.${format}`;
}

/** Whether a picture can be put on the clipboard here. */
export function canCopyImage(): boolean {
  return typeof ClipboardItem !== "undefined" && typeof navigator !== "undefined" && typeof navigator.clipboard?.write === "function";
}

export interface ShareOptions {
  format: ShareFormat;
  mode: ShareMode;
  /** File name without the extension. */
  filename: string;
}

/**
 * Make the card and hand it over. In the Mac app "share" opens the share sheet and "save" a Save panel; in a
 * plain browser both download the file. "copy" puts the PNG on the clipboard.
 */
export async function shareCard(spec: ShareSpec, opts: ShareOptions): Promise<ShareOutcome> {
  if (opts.mode === "copy") {
    if (!canCopyImage()) throw new Error("Copying a picture is not available here. Save the image instead.");
    // The promise goes straight into the clipboard item so the click still counts as the user's action in WebKit.
    await navigator.clipboard.write([new ClipboardItem({ "image/png": cardBlob(spec, "png") })]);
    return "copied";
  }
  const blob = await cardBlob(spec, opts.format);
  const name = shareFilename(opts.filename, opts.format);
  if (opts.mode === "share" && isNative()) {
    if (!(await native.shareBlob(blob, name))) throw new Error("The Mac share sheet could not be opened.");
    return "shared";
  }
  return (await native.saveBlob(blob, name)) ? "saved" : "cancelled";
}
