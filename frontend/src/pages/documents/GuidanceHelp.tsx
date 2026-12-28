import type { ReactNode } from "react";
import { CalendarRange } from "lucide-react";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { ChangeTag } from "./GuidanceTag";

function Part({ title, children }: { title: string; children: ReactNode }) {
  return <section className="space-y-1.5"><h3 className="text-[13px] font-semibold text-ink">{title}</h3>{children}</section>;
}

const Item = ({ head, children }: { head: ReactNode; children: ReactNode }) => (
  <div className="grid grid-cols-[118px_1fr] gap-3"><dt className="text-ink">{head}</dt><dd className="text-muted">{children}</dd></div>
);

export function HowToUse({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title="How to use Concall guidance" description="What managements said about sales, margin and profit on their earnings calls, and how it changed." className="w-[min(94vw,680px)] top-[7%] max-h-[86vh]">
        <div className="space-y-4 text-[12.5px] leading-relaxed">
          <Part title="1. Choose the companies">
            <p className="text-muted">Pick a portfolio, a watchlist or your shortlist, then press <b className="text-ink">Read them</b>. The app fetches each company's last five call transcripts from NSE and the AI on this Mac reads them. That takes about 12-15 minutes a company the first time, in the background. To read one company, find it in the search box. After each results season, press it again: only new calls are read.</p>
          </Part>
          <Part title="2. Read the grid">
            <dl className="space-y-1.5">
              <Item head={<ChangeTag change="raised" />}>Higher than the last call that gave this figure. Example: 25-30%, then over 40%.</Item>
              <Item head={<ChangeTag change="lowered" />}>Lower than the last call that gave it, or one end of the range fell.</Item>
              <Item head={<ChangeTag change="maintained" />}>The same figure, or words that mean about the same.</Item>
              <Item head={<ChangeTag change="new" />}>No earlier call read here gave this kind of figure.</Item>
              <Item head="No tag">The first call read, so there is nothing to compare it with.</Item>
              <Item head="+2">Two other figures were given on the same call. Click to see them.</Item>
              <Item head="S">A stand-alone figure, without the subsidiaries. The group's figure is used when both were given, and the two are never compared.</Item>
              <Item head="in words">They gave a direction ("we will grow faster than the industry") but no figure.</Item>
              <Item head={<CalendarRange className="size-3.5" aria-label="Calendar mark" />}>A target several years out. It is never compared with one for this year.</Item>
              <Item head="FY28">A small year beside a figure means it is for the year after, not this one. It is not set against this year's.</Item>
              <Item head="—">Nothing found for the whole company. Hover to see if the call has not been read.</Item>
              <Item head="Coloured edge">The company's last call shown: green mostly raised, red lowered, amber both.</Item>
            </dl>
          </Part>
          <Part title="3. See what was really said">
            <p className="text-muted">Hover a figure for the sentence behind it. Click it for every statement, with a link to the page of the transcript. Click a company's name for all its topics, including capex, debt and new plants.</p>
          </Part>
          <Part title="4. Narrow it down">
            <p className="text-muted"><b className="text-ink">Current quarter</b> shows one line a company. <b className="text-ink">Filters</b> keeps, for example, only those that raised margins. The arrows move to earlier quarters. The small Sales, Margin and Profit buttons sort by that column. The star adds a company to your shortlist. <b className="text-ink">Dashboard</b> counts who raised and who lowered; click a number to see them in the grid.</p>
          </Part>
          <Part title="5. Know its limits">
            <ul className="list-disc space-y-1 pl-4 text-muted">
              <li>Sales means growth in revenue unless a rupee amount is shown; for lenders it is growth of the loan book (AUM). Profit shows EBITDA growth when that is what they guide to. Growth in volume or prices is left out. Margin is EBITDA unless it says gross or PAT. "+75-100 bps" is a change in margin, not its level.</li>
              <li>Words are read the usual way: "mid-teens" as about 14-16%, "low double digits" as about 10-13%. They count as changed only when the spans no longer overlap.</li>
              <li>Growth and margin guidance is compared even when the year has moved on; the hover says so.</li>
              <li>A figure for one business, one plant or the industry is left out, and so is anything an analyst suggested. As a check, a figure far out of line with the company's own filed sales or margin is treated as one business's.</li>
              <li>The AI can miss a figure or misfile one, and some companies publish no transcript. Open the page before you rely on it. This is not investment advice.</li>
            </ul>
          </Part>
        </div>
      </DialogContent>
    </Dialog>
  );
}
