/**
 * Turn a chart that is on screen as SVG (the Recharts charts) into a picture a share card can hold.
 *
 * The chart is cloned, every colour and font it gets from the stylesheet is written onto the clone itself
 * (CSS variables and `currentColor` resolved to real colours), and the clone is serialised and loaded as an
 * ordinary <img>. No DOM screenshot and no <foreignObject>, both of which WebKit handles unreliably.
 */

/** Presentation properties copied from the live chart onto the clone. */
const PAINT_PROPS = [
  "fill", "stroke", "stroke-width", "stroke-dasharray", "stroke-linecap", "stroke-linejoin", "opacity", "fill-opacity", "stroke-opacity",
  "font-family", "font-size", "font-weight", "font-style", "text-anchor", "dominant-baseline", "letter-spacing", "visibility", "display",
] as const;
const COLOR_PROPS = new Set(["fill", "stroke"]);

export interface InlineOptions {
  /** Look up a CSS variable for an element. Default: the element's computed style, then <html>'s. */
  resolveVar?: (name: string, el: Element) => string;
}

function defaultResolveVar(name: string, el: Element): string {
  const own = getComputedStyle(el).getPropertyValue(name).trim();
  return own || getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/** Replace every `var(--x)` / `var(--x, fallback)` in a value, innermost first. Unknown variables use the fallback. */
export function resolveCssVars(value: string, lookup: (name: string) => string): string {
  let out = value;
  for (let guard = 0; guard < 12 && out.includes("var("); guard++) {
    const next = out.replace(/var\(\s*(--[\w-]+)\s*(?:,\s*([^()]*(?:\([^()]*\)[^()]*)*))?\)/g, (_m, name: string, fallback?: string) => {
      const v = lookup(name).trim();
      return v || (fallback ?? "").trim();
    });
    if (next === out) break;
    out = next;
  }
  return out.trim();
}

function resolved(prop: string, live: Element, opts: InlineOptions): string | null {
  const lookup = (name: string) => (opts.resolveVar ?? defaultResolveVar)(name, live);
  const style = getComputedStyle(live);
  let value = style.getPropertyValue(prop).trim();
  // Some engines (and the test DOM) leave a presentation attribute's var() unresolved: resolve it by hand.
  if (!value || value.includes("var(")) {
    const raw = value || (live as SVGElement).style?.getPropertyValue(prop) || live.getAttribute(prop) || "";
    if (!raw) return null;
    value = resolveCssVars(raw, lookup);
  }
  if (COLOR_PROPS.has(prop) && /^currentcolor$/i.test(value)) value = style.getPropertyValue("color").trim() || value;
  return value || null;
}

/**
 * A detached copy of `svg` that looks the same without the page's stylesheet: computed paint and font
 * properties are written as attributes, classes are dropped, and anything a plain image cannot show is removed.
 */
export function inlineSvgStyles(svg: SVGSVGElement, opts: InlineOptions = {}): SVGSVGElement {
  const clone = svg.cloneNode(true) as SVGSVGElement;
  const live = [svg, ...Array.from(svg.querySelectorAll("*"))];
  const copy = [clone, ...Array.from(clone.querySelectorAll("*"))];
  for (let i = 0; i < live.length; i++) {
    const from = live[i];
    const to = copy[i];
    if (!(to instanceof Element)) continue;
    for (const prop of PAINT_PROPS) {
      const value = resolved(prop, from, opts);
      if (value === null) continue;
      if (prop === "display" && value !== "none") continue;
      if (prop === "visibility" && value !== "hidden") continue;
      to.setAttribute(prop, value);
    }
    to.removeAttribute("class");
    to.removeAttribute("style");
    to.removeAttribute("tabindex");
  }
  clone.querySelectorAll("foreignObject, script, title, desc").forEach((n) => n.remove());
  const box = svg.getBoundingClientRect();
  const width = Math.round(box.width || Number(svg.getAttribute("width")) || 0);
  const height = Math.round(box.height || Number(svg.getAttribute("height")) || 0);
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  clone.setAttribute("xmlns:xlink", "http://www.w3.org/1999/xlink");
  if (width && height) {
    if (!clone.getAttribute("viewBox")) clone.setAttribute("viewBox", `0 0 ${width} ${height}`);
    clone.setAttribute("width", String(width));
    clone.setAttribute("height", String(height));
  }
  return clone;
}

/** The styled copy as SVG text, with a solid background so the picture is never transparent. */
export function serializeSvg(svg: SVGSVGElement, opts: InlineOptions & { background?: string } = {}): { text: string; width: number; height: number } {
  const clone = inlineSvgStyles(svg, opts);
  const width = Number(clone.getAttribute("width")) || 0;
  const height = Number(clone.getAttribute("height")) || 0;
  if (opts.background && width && height) {
    const bg = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    bg.setAttribute("x", "0");
    bg.setAttribute("y", "0");
    bg.setAttribute("width", String(width));
    bg.setAttribute("height", String(height));
    bg.setAttribute("fill", opts.background);
    clone.insertBefore(bg, clone.firstChild);
  }
  return { text: new XMLSerializer().serializeToString(clone), width, height };
}

export interface SvgImage {
  image: HTMLImageElement;
  /** Size in CSS pixels. */
  width: number;
  height: number;
}

/** Load the chart as an <img> (a data URL, so the canvas it is drawn on stays readable). */
export function svgToImage(svg: SVGSVGElement, opts: InlineOptions & { background?: string } = {}): Promise<SvgImage> {
  const { text, width, height } = serializeSvg(svg, opts);
  if (!width || !height) return Promise.reject(new Error("The chart is not on screen, so it cannot be turned into an image."));
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.decoding = "sync";
    image.onload = () => resolve({ image, width, height });
    image.onerror = () => reject(new Error("The chart could not be turned into an image."));
    image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(text)}`;
  });
}

/** The first chart drawing inside an element (Recharts draws one <svg class="recharts-surface"> per chart). */
export function findChartSvg(root: Element | null): SVGSVGElement | null {
  if (!root) return null;
  return (root.querySelector("svg.recharts-surface") ?? root.querySelector("svg")) as SVGSVGElement | null;
}
