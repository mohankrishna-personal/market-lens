import type * as React from "react";
import { cn } from "@/lib/utils";

/** Native select, styled: fast, keyboard-friendly and fine for long lists. */
export function Select({ className, children, ...props }: React.SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select
      className={cn(
        "h-8 rounded-md border border-line-strong bg-surface px-2 text-[12.5px] text-ink focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25",
        className,
      )}
      {...props}
    >
      {children}
    </select>
  );
}
