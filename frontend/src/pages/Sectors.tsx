import { useSearch } from "@tanstack/react-router";
import { useSettings } from "@/lib/settings";
import { SectorDetailView } from "./sectors/Detail";
import { SectorsOverview } from "./sectors/Overview";
import { SectorStages } from "./sectors/Stages";
import { Trackers } from "./sectors/Trackers";

/** /sectors is the overview (heatmap, rotation, table); /sectors?name=… is one sector's page; /sectors?view=stages the stage of each group; /sectors?view=trackers the trackers. */
export function Sectors() {
  useSettings();
  const search = useSearch({ strict: false }) as { name?: string; view?: string; series?: string };
  const name = search.name?.trim();
  if (search.view === "trackers") return <Trackers series={search.series} />;
  if (search.view === "stages") return <SectorStages />;
  return name ? <SectorDetailView key={name} name={name} /> : <SectorsOverview />;
}
