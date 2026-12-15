import { useSearch } from "@tanstack/react-router";
import { useSettings } from "@/lib/settings";
import { SectorDetailView } from "./sectors/Detail";
import { SectorsOverview } from "./sectors/Overview";

/** /sectors is the overview (heatmap, rotation, table); /sectors?name=… is one sector's page. */
export function Sectors() {
  useSettings();
  const search = useSearch({ strict: false }) as { name?: string };
  const name = search.name?.trim();
  return name ? <SectorDetailView key={name} name={name} /> : <SectorsOverview />;
}
