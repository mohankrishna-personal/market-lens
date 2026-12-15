import { cn } from "@/lib/utils";

/** A compact single-choice control (timeframes, C/S, annual/quarterly...). */
export function Segmented<T extends string>({ value, onChange, options, className, size = "sm", label }: {
  value: T; onChange: (v: T) => void; options: { value: T; label: string; title?: string; disabled?: boolean }[];
  className?: string; size?: "sm" | "md"; label?: string;
}) {
  return (
    <div role="radiogroup" aria-label={label} className={cn("inline-flex rounded-md border border-line-strong bg-surface-2 p-0.5", className)}>
      {options.map((o) => (
        <button
          key={o.value}
          role="radio"
          type="button"
          aria-checked={o.value === value}
          title={o.title}
          disabled={o.disabled}
          onClick={() => onChange(o.value)}
          className={cn(
            "rounded px-2 font-medium transition-colors disabled:opacity-40",
            size === "sm" ? "h-6 text-[11.5px]" : "h-7 text-[12.5px]",
            o.value === value ? "bg-surface text-ink shadow-sm" : "text-muted hover:text-ink",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
