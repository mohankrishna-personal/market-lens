import * as SwitchPrimitive from "@radix-ui/react-switch";
import { cn } from "@/lib/utils";

export function Switch({ checked, onCheckedChange, label, id }: { checked: boolean; onCheckedChange: (v: boolean) => void; label?: string; id?: string }) {
  return (
    <SwitchPrimitive.Root
      id={id}
      checked={checked}
      onCheckedChange={onCheckedChange}
      aria-label={label}
      className={cn("relative h-[18px] w-8 shrink-0 rounded-full border border-line-strong transition-colors", checked ? "bg-accent border-accent" : "bg-surface-3")}
    >
      <SwitchPrimitive.Thumb className={cn("block size-3.5 rounded-full bg-white shadow transition-transform", checked ? "translate-x-[15px]" : "translate-x-px")} />
    </SwitchPrimitive.Root>
  );
}
