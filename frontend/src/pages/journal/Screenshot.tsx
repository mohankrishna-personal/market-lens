import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { getToken } from "@/lib/api";

/** A journal screenshot, fetched with the session token in a header (never in a URL) and shown from a blob. */
export function Screenshot({ id, version, className }: { id: number; version: string; className?: string }) {
  const q = useQuery({
    queryKey: ["journal-shot", id, version],
    queryFn: async () => {
      const res = await fetch(`/api/journal/${id}/screenshot`, { headers: { "X-ML-Token": getToken() ?? "" } });
      if (!res.ok) throw new Error("No screenshot");
      return res.blob();
    },
    staleTime: Infinity,
  });
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!q.data) return;
    const u = URL.createObjectURL(q.data);
    setUrl(u);
    return () => URL.revokeObjectURL(u);
  }, [q.data]);
  return url ? <img src={url} alt="Chart screenshot" className={className} /> : null;
}
