import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn } from "@/lib/utils";

/** Tag colours are the app's chart series colours, stored by slot name so they follow the theme. */
export const TAG_COLORS: { key: string; name: string }[] = [
  { key: "s1", name: "Blue" }, { key: "s2", name: "Orange" }, { key: "s3", name: "Aqua" }, { key: "s4", name: "Yellow" },
  { key: "s5", name: "Pink" }, { key: "s6", name: "Green" }, { key: "s7", name: "Violet" }, { key: "s8", name: "Red" },
];

export function tagCss(key: string | null | undefined): string | undefined {
  if (!key) return undefined;
  return /^s[1-8]$/.test(key) ? `var(--${key})` : key;
}

export function tagName(key: string | null | undefined): string {
  return TAG_COLORS.find((c) => c.key === key)?.name ?? "";
}

/** A colour dot that opens a small palette. Colour is a personal marker; the name is in the tooltip. */
export function ColorDot({ value, onChange, label, size = "md" }: {
  value: string | null | undefined; onChange: (key: string) => void; label: string; size?: "sm" | "md";
}) {
  const css = tagCss(value);
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={`${label}${value ? `: ${tagName(value) || "set"}` : ": none"}`}
          title={`${label}${value ? ` (${tagName(value) || "set"})` : ""}`}
          onClick={(e) => e.stopPropagation()}
          className={cn("shrink-0 rounded-full border", size === "sm" ? "size-3" : "size-3.5", css ? "border-transparent" : "border-dashed border-line-strong hover:border-accent")}
          style={css ? { background: css } : undefined}
        />
      </PopoverTrigger>
      <PopoverContent className="w-auto p-2" onClick={(e) => e.stopPropagation()}>
        <div className="mb-1.5 text-[11px] font-semibold text-muted">{label}</div>
        <div className="flex items-center gap-1.5">
          {TAG_COLORS.map((c) => (
            <button
              key={c.key}
              type="button"
              title={c.name}
              aria-label={c.name}
              onClick={() => onChange(c.key)}
              className={cn("size-5 rounded-full border-2", value === c.key ? "border-[var(--text)]" : "border-transparent hover:border-line-strong")}
              style={{ background: `var(--${c.key})` }}
            />
          ))}
          <button
            type="button"
            title="No colour"
            aria-label="No colour"
            onClick={() => onChange("")}
            className="flex size-5 items-center justify-center rounded-full border border-dashed border-line-strong text-[10px] text-faint hover:border-accent"
          >
            ×
          </button>
        </div>
      </PopoverContent>
    </Popover>
  );
}
