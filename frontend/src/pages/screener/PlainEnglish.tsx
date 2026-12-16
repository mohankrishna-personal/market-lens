import { useMutation } from "@tanstack/react-query";
import { Loader2, Sparkles, X } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { post } from "@/lib/api";
import { ScreenProposal } from "@/pages/documents/Assistant";
import { useAiStatus } from "@/pages/documents/shared";
import type { ScreenTranslation } from "@/pages/documents/types";

/**
 * Ask in plain English: the local AI writes a query in the screener language. The query is checked by the same compiler
 * as a typed one, then shown; it goes into the query box only when I press the button, and runs only when I press Run.
 */
export function PlainEnglish({ onUse }: { onUse: (query: string) => void }) {
  const [text, setText] = useState("");
  const status = useAiStatus();
  const write = useMutation({ mutationFn: (t: string) => post<ScreenTranslation>("/api/ai/screen", { text: t }) });
  const state = status.data?.state;
  const unavailable = state === "not_installed" || state === "no_model";
  return (
    <div className="mb-2 rounded-lg border border-line bg-surface-2/60 p-2">
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (text.trim().length >= 4 && !write.isPending) write.mutate(text.trim());
        }}
      >
        <Sparkles className="size-4 shrink-0 text-accent" />
        <Input
          value={text}
          onChange={(e) => setText(e.target.value)}
          maxLength={600}
          placeholder="Ask in plain English, e.g. profitable small caps with low debt and improving margins"
          aria-label="Describe the screen in plain English"
          className="h-8 min-w-[260px] flex-1 text-[12.5px]"
        />
        <Button type="submit" disabled={text.trim().length < 4 || write.isPending || unavailable}
          title={unavailable ? status.data?.message : "The local AI writes the query; you check it before it runs"}>
          {write.isPending ? <Loader2 className="animate-spin" /> : null}{write.isPending ? "Writing the query…" : "Write the query"}
        </Button>
        {write.data || write.error ? (
          <Button variant="ghost" size="icon" aria-label="Close the proposal" onClick={() => write.reset()}><X /></Button>
        ) : null}
      </form>
      {unavailable ? <div className="mt-1.5 text-[11.5px] text-muted">{status.data?.message} Set it up in Settings → AI assistant.</div> : null}
      {write.isPending ? <div className="mt-1.5 text-[11.5px] text-muted">The model runs on this Mac; the first request after a pause takes longer while it loads.</div> : null}
      {write.error ? <div className="mt-1.5 text-[12px] text-down">{(write.error as Error).message}</div> : null}
      {write.data ? (
        <div className="mt-2">
          <ScreenProposal tr={write.data} onUse={(q) => {
            onUse(q);
            write.reset();
          }} />
        </div>
      ) : null}
    </div>
  );
}
