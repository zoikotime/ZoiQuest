"use client";

import { Plus } from "lucide-react";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ActionResult, TextLink } from "@/features/website/ui";
import { formatCount, formatNumber } from "@/lib/format";
import { METRIC_HELP, PERIOD_METRIC, SEGMENT_KIND, explainedNotes, periodFigure, periodText, type Figures, type PeriodMetric, type Segment, type SegmentList, type SegmentPerformance } from "@/lib/search";
import { cn } from "@/lib/utils";
import { query } from "@/lib/website";
import { splitTerms } from "./frame";
import { useProjectPath, useProjectQuery, useSearchAction } from "./hooks";
import { Choice, DANGER, Details, Explain, Field, Notice, SearchView, TABLE, TextArea, TextInput } from "./ui";

const METRICS: PeriodMetric[] = ["clicks", "impressions", "ctr", "position"];
const FROM: Record<PeriodMetric, string> = { clicks: "", impressions: "", ctr: "hidden md:table-cell", position: "hidden sm:table-cell" };

/** The project's segments: brand and non-brand from its brand names, and the person's own. */
export function useSegments() {
  return useProjectQuery<SegmentList>("/segments");
}

/** A choice of one segment, or every search. `inline` puts it in a row of filters, named for screen readers only. */
export function SegmentSelect({ value, onChange, inline }: { value: string; onChange: (value: string) => void; inline?: boolean }) {
  const { data } = useSegments();
  const options = (data?.segments ?? []).map((segment) => ({ value: segment.id, label: segment.name }));
  // One that was deleted since is still in the address: it stays chosen, so it is never mistaken for every search.
  const all = value && data && !options.some((option) => option.value === value) ? [...options, { value, label: "A deleted segment" }] : options;
  if (inline) return <Choice aria-label="Segment" value={value} onChange={onChange} options={all} empty="Any segment" className="h-8 w-auto max-w-48 text-[0.8125rem]" />;
  return (
    <Field label="Segment" hint={data && !data.brandTermsSet ? "Add your brand names in Settings to choose brand or non-brand." : undefined}>
      <Choice value={value} onChange={onChange} options={all} empty="Any segment" />
    </Field>
  );
}

/** The words of a segment: "acme, acme co, but not acme jobs". */
export function segmentTerms({ kind, terms, exclude }: Pick<Segment, "kind" | "terms" | "exclude">) {
  if (kind === "non_brand") return "Contains none of your brand names";
  return `Contains ${terms.join(", ")}${exclude.length ? `, but not ${exclude.join(", ")}` : ""}`;
}

// Settings -----------------------------------------------------------------------------------------

/** Brand and non-brand, and the person's own segments to add, change or delete. */
export function SegmentsPanel() {
  const segments = useSegments();
  return (
    <SearchView query={segments} label="the segments">
      {(data) => <SegmentsBody data={data} />}
    </SearchView>
  );
}

function SegmentsBody({ data }: { data: SegmentList }) {
  const [adding, setAdding] = useState(false);
  /** What was last saved or deleted, in words. */
  const [done, setDone] = useState<string | null>(null);
  const own = data.segments.filter((s) => s.kind === "custom");
  const full = own.length >= data.limits.segments;
  return (
    <Card>
      <CardHeader
        title="Segments"
        description="A segment is a group of searches that contain certain words, such as your brand's name or a product line. Use segments to look at one part of your searches by itself."
      >
        {!full && !adding && (
          <Button size="sm" onClick={() => setAdding(true)}>
            <Plus aria-hidden /> Add a segment
          </Button>
        )}
      </CardHeader>
      {(adding || done) && (
        <div className="space-y-3 border-t border-line px-5 py-4">
          {adding ? (
            <SegmentForm
              limits={data.limits}
              onDone={(name) => {
                setAdding(false);
                setDone(name ? `“${name}” is saved. You can now choose it on Performance and My keywords.` : null);
              }}
            />
          ) : (
            <ActionResult error={null} success={done} />
          )}
        </div>
      )}
      {full && <Notice className="mx-5 mb-4">This project has {formatNumber(data.limits.segments)} segments of your own, the most it can have. Delete one to add another.</Notice>}
      {!data.brandTermsSet && (
        <Notice className="mx-5 mb-4">
          Add your brand names under <TextLink href="/search/settings" inline>Project</TextLink> to see searches for your brand apart from all others.
        </Notice>
      )}
      <ul className="divide-y divide-line border-t border-line text-[0.8125rem]">
        {data.segments.map((segment) => (
          <SegmentItem key={segment.id} segment={segment} limits={data.limits} onDone={setDone} />
        ))}
        {data.segments.length === 0 && <li className="px-5 py-8 text-center text-ink-soft">No segments yet.</li>}
      </ul>
      <div className="border-t border-line px-5 py-4">
        <Details summary="How a search is matched to a segment">
          <div className="max-w-[80ch] space-y-2 text-ink-soft">
            <p>{data.rules}</p>
            <p>{data.today}</p>
            <p className="text-ink-muted">Rules version: {data.matching}</p>
          </div>
        </Details>
      </div>
    </Card>
  );
}

function SegmentItem({ segment, limits, onDone }: { segment: Segment; limits: SegmentList["limits"]; onDone: (words: string) => void }) {
  const path = useProjectPath();
  const remove = useSearchAction();
  const [mode, setMode] = useState<"shown" | "editing" | "deleting">("shown");
  const own = segment.kind === "custom";
  return (
    <li className="space-y-3 px-5 py-3.5">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2">
        <div className="min-w-0 flex-1 basis-64">
          <p className="flex flex-wrap items-center gap-2 font-medium text-ink">
            {segment.name}
            {!own && <Badge>{SEGMENT_KIND[segment.kind]}</Badge>}
          </p>
          <p className="wrap-anywhere text-ink-soft">{segmentTerms(segment)}</p>
          {segment.keywords !== undefined && <p className="text-xs text-ink-muted">{formatCount(segment.keywords, "keywords")} of yours</p>}
        </div>
        {own && mode === "shown" && (
          <div className="flex gap-2">
            <Button size="sm" aria-label={`Change ${segment.name}`} onClick={() => setMode("editing")}>Change</Button>
            <Button size="sm" variant="ghost" aria-label={`Delete ${segment.name}`} onClick={() => setMode("deleting")}>Delete</Button>
          </div>
        )}
      </div>
      {mode === "deleting" && (
        <div className="flex flex-wrap items-center gap-2 rounded-md bg-sunken px-3 py-2.5">
          <span className="me-2 text-ink">Delete “{segment.name}”? No keyword or figure is deleted.</span>
          <Button
            size="sm"
            className={DANGER}
            disabled={remove.isPending}
            onClick={() => remove.mutate({ path: path(`/segments/${segment.id}`), method: "DELETE" }, { onSuccess: () => onDone(`“${segment.name}” is deleted.`) })}
          >
            {remove.isPending ? "Deleting…" : "Delete the segment"}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setMode("shown")}>Keep it</Button>
        </div>
      )}
      <ActionResult error={remove.error} />
      {mode === "editing" && (
        <SegmentForm
          limits={limits}
          segment={segment}
          onDone={(name) => {
            setMode("shown");
            if (name) onDone(`“${name}” is saved.`);
          }}
        />
      )}
    </li>
  );
}

/** onDone gets the name once it is saved, and nothing when it is cancelled. */
function SegmentForm({ limits, segment, onDone }: { limits: SegmentList["limits"]; segment?: Segment; onDone: (name?: string) => void }) {
  const path = useProjectPath();
  const save = useSearchAction<Segment>();
  const [name, setName] = useState(segment?.name ?? "");
  const [terms, setTerms] = useState(segment?.terms.join("\n") ?? "");
  const [exclude, setExclude] = useState(segment?.exclude.join("\n") ?? "");
  return (
    <form
      className="space-y-3 text-[0.8125rem]"
      aria-label={segment ? `Change ${segment.name}` : "New segment"}
      onSubmit={(event) => {
        event.preventDefault();
        const body = { name: name.trim(), terms: splitTerms(terms), exclude: splitTerms(exclude) };
        save.mutate({ path: path(segment ? `/segments/${segment.id}` : "/segments"), body }, { onSuccess: () => onDone(body.name) });
      }}
    >
      <div className="grid gap-3 lg:grid-cols-3">
        <Field label="Name" hint="For example the product line.">
          <TextInput required maxLength={limits.nameCharacters} value={name} onChange={setName} />
        </Field>
        <Field label="Contains one of these words" hint={`One per line, or separated by commas. Up to ${formatNumber(limits.terms)}.`}>
          <TextArea required rows={3} value={terms} onChange={setTerms} />
        </Field>
        <Field label="But none of these (optional)" hint={`Searches with one of them are left out. Up to ${formatNumber(limits.exclude)}.`}>
          <TextArea rows={3} value={exclude} onChange={setExclude} />
        </Field>
      </div>
      <ActionResult error={save.error} />
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={!name.trim() || !terms.trim() || save.isPending}>
          {save.isPending ? "Saving…" : segment ? "Save the changes" : "Add the segment"}
        </Button>
        <Button variant="ghost" onClick={() => onDone()}>Cancel</Button>
      </div>
    </form>
  );
}

// Performance --------------------------------------------------------------------------------------

/** One period's figures by segment, with every listed search and, for Search Console, those it does not list. */
export function SegmentFigures({ params }: { params: { source: string; importId?: string; start: string; end: string } }) {
  const result = useProjectQuery<SegmentPerformance>(`/performance/segments${query(params)}`);
  return (
    <SearchView query={result} part label="the segments">
      {(data) =>
        data.available && data.segments.length > 0 ? (
          <SegmentTable data={data} />
        ) : (
          <p className="border-t border-line px-5 py-6 text-[0.8125rem] text-ink-soft">
            There are no segments to split by yet. Add your brand names, or a segment of your own, in{" "}
            <TextLink href="/search/settings?tab=segments" inline>Settings</TextLink>.
          </p>
        )
      }
    </SearchView>
  );
}

function SegmentTable({ data }: { data: SegmentPerformance }) {
  const gsc = data.source === "gsc";
  return (
    <>
      <div className={TABLE.region} role="region" aria-label="Performance by segment" tabIndex={0}>
        <table className={TABLE.table}>
          <caption className="sr-only">Clicks, impressions, CTR and average position of each segment</caption>
          <thead className={TABLE.head}>
            <tr>
              <th scope="col" className={TABLE.th}>Segment</th>
              <th scope="col" className={cn(TABLE.th, "hidden text-end sm:table-cell")}>Searches</th>
              {METRICS.map((metric) => (
                <th key={metric} scope="col" className={cn(TABLE.th, "text-end", FROM[metric])}>
                  <span className="inline-flex items-center gap-0.5">
                    {metric === "position" ? "Position" : PERIOD_METRIC[metric]}
                    <Explain label={PERIOD_METRIC[metric]}>{METRIC_HELP[metric].text}</Explain>
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.segments.map((segment) => (
              <Line key={segment.id} name={segment.name} about={segmentTerms(segment)} searches={segment.queries} figures={segment.figures} />
            ))}
            {data.listed && <Line name="Every listed search" about={gsc ? "The searches Google lists one by one" : "Every search in the file"} searches={data.listed.queries} figures={data.listed.figures} />}
            {data.unlisted && <Line name="Searches not listed" about="Rare ones Google counts but does not name: in no segment" searches={null} figures={data.unlisted.figures} />}
            {data.totals && <Line name="All together" about="The totals of your Search Console property" searches={null} figures={data.totals} />}
          </tbody>
        </table>
      </div>
      <div className="border-t border-line px-5 py-3">
        <Details summary="About these figures">
          <ul className="list-disc space-y-1 ps-5 text-ink-soft">
            {data.period && <li>For {periodText(data.period.start, data.period.end)}. Clicks and impressions are {gsc ? "measured by Google" : "as the file states them"}; CTR and position are calculated from them.</li>}
            {explainedNotes(data.notes).map((note) => (
              <li key={note}>{note}</li>
            ))}
            <li>Rules version: {data.matching}</li>
          </ul>
        </Details>
      </div>
    </>
  );
}

function Line({ name, about, searches, figures }: { name: string; about: string; searches: number | null; figures: Figures | null }) {
  const muted = (text: string) => <span className="text-ink-muted">{text}</span>;
  return (
    <tr className={TABLE.row}>
      <th scope="row" className={cn(TABLE.td, TABLE.name, "font-medium text-ink")}>
        {name}
        <span className="block max-w-md text-xs font-normal wrap-anywhere text-ink-muted">{about}</span>
      </th>
      <td className={cn(TABLE.td, TABLE.number, "hidden sm:table-cell")}>{searches === null ? muted("Not known") : formatNumber(searches)}</td>
      {METRICS.map((metric) => (
        <td key={metric} className={cn(TABLE.td, TABLE.number, FROM[metric])}>
          {figures === null ? muted("None") : (periodFigure(metric, figures[metric]) ?? muted("Not known"))}
        </td>
      ))}
    </tr>
  );
}
