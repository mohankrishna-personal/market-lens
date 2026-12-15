import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Star } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuCheckboxItem, DropdownMenuContent, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { api, del, post } from "@/lib/api";
import { useWatchlists } from "@/lib/hooks";
import { native } from "@/lib/native";
import type { Watchlist } from "@/lib/types";

/** Add or remove a company from any watchlist (or make a new list on the spot). */
export function WatchlistButton({ isin, compact }: { isin: string; compact?: boolean }) {
  const qc = useQueryClient();
  const lists = useWatchlists();
  const member = useQuery({ queryKey: ["watch-membership", isin], queryFn: () => api<{ watchlist_ids: number[] }>(`/api/watchlists/membership/${isin}`) });
  const [name, setName] = useState("");
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["watch-membership", isin] });
    qc.invalidateQueries({ queryKey: ["watchlists"] });
    qc.invalidateQueries({ queryKey: ["watchlist-table"] });
    native.refreshMenuBar();
  };
  const toggle = useMutation({
    mutationFn: ({ id, on }: { id: number; on: boolean }) => (on ? post(`/api/watchlists/${id}/items`, { isin }) : del(`/api/watchlists/${id}/items/${isin}`)),
    onSuccess: refresh,
  });
  const create = useMutation({
    mutationFn: async (n: string) => {
      const wl = await post<Watchlist>("/api/watchlists", { name: n });
      await post(`/api/watchlists/${wl.id}/items`, { isin });
    },
    onSuccess: () => {
      setName("");
      refresh();
    },
  });
  const ids = new Set(member.data?.watchlist_ids ?? []);
  const inAny = ids.size > 0;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant={inAny ? "soft" : "outline"} size={compact ? "icon" : "sm"} aria-label="Watchlists" title="Add to a watchlist (W)">
          <Star className={inAny ? "fill-current" : ""} />
          {compact ? null : inAny ? "Watching" : "Watchlist"}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent className="w-60">
        <DropdownMenuLabel>Watchlists</DropdownMenuLabel>
        {(lists.data?.watchlists ?? []).map((w) => (
          <DropdownMenuCheckboxItem key={w.id} checked={ids.has(w.id)} onCheckedChange={(on) => toggle.mutate({ id: w.id, on: Boolean(on) })} onSelect={(e) => e.preventDefault()}>
            <span className="truncate">{w.name}</span>
            <span className="num ml-auto text-faint">{w.items}</span>
          </DropdownMenuCheckboxItem>
        ))}
        {lists.data?.watchlists.length === 0 ? <div className="px-2 py-1.5 text-[12px] text-muted">No watchlists yet. Make one below.</div> : null}
        <DropdownMenuSeparator />
        <form
          className="flex gap-1 p-1"
          onSubmit={(e) => {
            e.preventDefault();
            if (name.trim()) create.mutate(name.trim());
          }}
        >
          <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="New watchlist" className="h-7" onKeyDown={(e) => e.stopPropagation()} />
          <Button type="submit" size="icon" variant="primary" aria-label="Create watchlist" disabled={!name.trim()}><Plus /></Button>
        </form>
        {create.error ? <div className="px-2 pb-1 text-[11.5px] text-down">{(create.error as Error).message}</div> : null}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
