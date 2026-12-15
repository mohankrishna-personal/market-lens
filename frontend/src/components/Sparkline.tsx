import { useMemo } from "react";

/** A tiny trend line. Direction is coloured, and the caller always shows the number beside it. */
export function Sparkline({ values, width = 96, height = 28, className }: { values: number[]; width?: number; height?: number; className?: string }) {
  const path = useMemo(() => {
    const pts = values.filter((v) => Number.isFinite(v));
    if (pts.length < 2) return null;
    const min = Math.min(...pts);
    const max = Math.max(...pts);
    const span = max - min || 1;
    const step = (width - 2) / (pts.length - 1);
    const y = (v: number) => height - 2 - ((v - min) / span) * (height - 4);
    const d = pts.map((v, i) => `${i === 0 ? "M" : "L"}${(1 + i * step).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
    return { d, up: pts[pts.length - 1] >= pts[0], lastX: 1 + (pts.length - 1) * step, lastY: y(pts[pts.length - 1]) };
  }, [values, width, height]);
  if (!path) return <svg width={width} height={height} className={className} aria-hidden />;
  const color = path.up ? "var(--up-fill)" : "var(--down-fill)";
  return (
    <svg width={width} height={height} className={className} role="img" aria-label={path.up ? "Rising over the period" : "Falling over the period"}>
      <path d={path.d} fill="none" stroke={color} strokeWidth={1.5} strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={path.lastX} cy={path.lastY} r={2} fill={color} />
    </svg>
  );
}
