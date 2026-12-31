"use client";

import { ChevronRight, Search, Upload } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import type { ZqResult } from "@/features/website/hooks";
import { TextLink } from "@/features/website/ui";
import { formatCount, formatDateTime, formatNumber } from "@/lib/format";
import {
  ORIGIN_LABEL,
  activityText,
  anyClassified,
  many,
  movement,
  nextStepWords,
  opportunityLabel,
  opportunitySize,
  readableDates,
  summaryLine,
  trendText,
  type NextStep,
  type OpportunityList,
  type Overview,
  type PerformanceSummary,
  type SummaryRow,
} from "@/lib/search";
import { cn } from "@/lib/utils";
import { ConnectionHealth } from "./connection-health";
import { SearchFrame } from "./frame";
import { useProject, useProjectQuery } from "./hooks";
import { IntentBar } from "./segmented-bar";
import { SummaryKpi } from "./summary-kpi";
import { TrendCard } from "./trend-chart";
import { Kpi, KpiGrid, Move, Placeholder, SearchView, Welcome } from "./ui";

export type Measured = Extract<PerformanceSummary, { available: true }>;

/** How the website does in search, what changed, where the opportunities are and what to do next. */
export function OverviewView() {
  const { project } = useProject();
  const overview = useProjectQuery<Overview>("/overview");
  const performance = useProjectQuery<PerformanceSummary>("/overview/performance");
  return (
    <SearchFrame
      title="Overview"
      description="How your website does in search, and what to do next."
      figures
      // Without keywords the page itself starts with this button.
      actions={
        project && project.keywordCount > 0 ? (
          <Button asChild variant="primary">
            <Link href="/search/discover">
              <Search aria-hidden /> Find keywords
            </Link>
          </Button>
        ) : undefined
      }
    >
      <SearchView figures query={overview} label="the overview">
        {(data) => <Body data={data} performance={performance} />}
      </SearchView>
    </SearchFrame>
  );
}

function Body({ data, performance }: { data: Overview; performance: ZqResult<PerformanceSummary> }) {
  const measured = performance.data?.available ? performance.data : null;
  if (data.keywords.total === 0 && !measured) {
    if (performance.isPending && !performance.error) return <Placeholder figures label="Loading the overview" />;
    return <Start data={data} />;
  }
  const waiting = performance.isPending || performance.error !== null;
  const trend = measured !== null && measured.trend.length > 1;
  return (
    <>
      <section aria-label="Key figures" className="space-y-2">
        <Figures data={data} measured={measured} />
        {measured && <p className="text-xs text-ink-muted">{summaryLine(measured)}</p>}
      </section>
      {(waiting || measured) && (
        <div className="grid gap-5 xl:grid-cols-3">
          {waiting ? (
            <Card className="xl:col-span-2">
              <CardHeader title="Search performance" />
              <SearchView part query={performance} label="your search performance">{() => null}</SearchView>
            </Card>
          ) : trend ? (
            <TrendCard fill className="xl:col-span-2" source={measured!.source} trend={measured!.trend} description={trendText(measured!)} />
          ) : null}
          <NextSteps steps={data.nextSteps} className={waiting || trend ? undefined : "xl:col-span-3"} />
        </div>
      )}
      {measured && <Changes summary={measured} />}
      <div className="grid items-start gap-5 xl:grid-cols-3">
        <div className="space-y-5 xl:col-span-2">
          {!waiting && !measured && <NextSteps steps={data.nextSteps} />}
          <Opportunities />
          <RecentChanges data={data} />
        </div>
        <div className="space-y-5">
          <YourKeywords data={data} measured={measured !== null} />
          <Sources data={data} />
        </div>
      </div>
    </>
  );
}

/** Before the first keyword: what this is for and the three ways to begin. */
function Start({ data }: { data: Overview }) {
  const others = data.nextSteps.filter((step) => step.code !== "add_keywords");
  return (
    <>
      {others.length > 0 && <NextSteps steps={others} />}
      <Welcome
        title="Start by adding keywords"
        text="Keywords are the words people type into a search engine. Add the ones that matter to you, and this page shows how you do for them, what changes and what to do next."
        actions={
          <>
            <Button asChild variant="primary">
              <Link href="/search/discover">
                <Search aria-hidden /> Find keywords
              </Link>
            </Button>
            <Button asChild>
              <Link href="/search/import">
                <Upload aria-hidden /> Import a file
              </Link>
            </Button>
            <Button asChild variant="ghost">
              <Link href="/search/settings?tab=search-console">Connect Search Console</Link>
            </Button>
          </>
        }
        parts={[
          { title: "Clicks and rankings", text: "How often you are shown and clicked, from Google Search Console or a file you import." },
          { title: "Better and worse", text: "The searches that gained or lost clicks since the period before." },
          { title: "Opportunities", text: "Where a change may bring more visitors, each with its evidence." },
          { title: "What to do next", text: "One clear step at a time, from your own data." },
        ]}
      />
    </>
  );
}

/** The project's headline figures. `brief`: for the console's Overview, which leads to the pages behind them with one link. */
export function Figures({ data, measured, brief }: { data: Overview; measured: Measured | null; brief?: boolean }) {
  const { keywords, mapping, clusters, opportunities } = data;
  // A figure no row states has nothing behind it, so it has no card.
  const shown = measured ? (["clicks", "impressions", "position"] as const).filter((metric) => measured.totals.stated[metric] > 0) : [];
  const withPage = `${formatNumber(mapping.mappedKeywords)} of them ${mapping.mappedKeywords === 1 ? "has" : "have"} a page chosen`;
  return (
    <KpiGrid narrow={brief}>
      {shown.map((metric) => (
        <SummaryKpi
          key={metric}
          summary={measured!}
          metric={metric}
          href={brief ? undefined : `/search/performance?sort=${metric}`}
          linkLabel={metric === "position" ? "See the best positions" : `See searches by ${metric}`}
        />
      ))}
      <Kpi label="Keywords tracked" help="The keywords saved in this project." value={formatNumber(keywords.total)} sub={measured ? withPage : undefined} href={brief ? undefined : "/search/keywords"} linkLabel="See your keywords" />
      {/* Until there are performance figures, how far the research has come takes their place. */}
      {!measured && (
        <Kpi
          label="Keywords with a page"
          help="Keywords for which you chose the page of your website that should be found."
          value={formatNumber(mapping.mappedKeywords)}
          sub={`of ${formatNumber(keywords.total)}`}
          href={brief ? undefined : "/search/mapping"}
          linkLabel={mapping.mappedKeywords > 0 ? "See the pages" : "Choose a page"}
        />
      )}
      {!measured && clusters && (
        <Kpi
          label="Keyword groups"
          help="Keywords with similar words, which one page can often cover together."
          value={formatNumber(clusters.clusters)}
          sub={clusters.unclustered > 0 ? `${formatCount(clusters.unclustered, "keywords")} in no group` : "Every keyword is in a group"}
          href={brief ? undefined : "/search/clusters"}
          linkLabel="See the groups"
        />
      )}
      {!measured && opportunities.open > 0 && (
        <Kpi label="Opportunities to review" help="Places where a change may bring more visitors, each with its evidence." value={formatNumber(opportunities.open)} href={brief ? undefined : "/search/opportunities"} linkLabel="Review them" />
      )}
    </KpiGrid>
  );
}

/** The steps that help the project most, the first one ready to click. */
export function NextSteps({ steps, className }: { steps: NextStep[]; className?: string }) {
  const shown = steps.flatMap((step) => {
    const words = nextStepWords(step);
    return words ? [{ code: step.code, ...words }] : [];
  });
  return (
    <Card className={className}>
      <CardHeader title="What to do next" description={shown.length > 1 ? "The most useful step first." : undefined} />
      {shown.length === 0 ? (
        <p className="border-t border-line px-5 py-6 text-[0.8125rem] text-ink-soft">Nothing is waiting for you. New data brings new steps.</p>
      ) : (
        <ol className="divide-y divide-line border-t border-line">
          {shown.slice(0, 3).map((step, i) => (
            <li key={step.code} className="flex items-start gap-3 px-5 py-3.5">
              <span
                aria-hidden
                className={cn("flex size-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold", i === 0 ? "bg-cobalt text-white" : "bg-sunken text-ink-soft")}
              >
                {i + 1}
              </span>
              <div className="min-w-0 flex-1">
                <p className="font-medium text-ink">{step.title}</p>
                <p className="mt-0.5 text-[0.8125rem] text-ink-soft">{step.text}</p>
                <div className="mt-2 text-[0.8125rem]">
                  {i === 0 ? (
                    <Button asChild size="sm" variant="primary">
                      <Link href={step.href}>{step.action}</Link>
                    </Button>
                  ) : (
                    <TextLink href={step.href}>{step.action}</TextLink>
                  )}
                </div>
              </div>
            </li>
          ))}
        </ol>
      )}
    </Card>
  );
}

/** What the figures of one search were, in a line. */
const about = (figures: SummaryRow["current"], metric: "clicks" | "impressions") =>
  [
    metric === "clicks" && figures.impressions !== null ? formatCount(figures.impressions, "impressions") : null,
    figures.position !== null ? `position ${figures.position.toFixed(1)}` : null,
  ]
    .filter(Boolean)
    .join(" · ");

/** The searches doing best, getting better and getting worse. */
function Changes({ summary }: { summary: Measured }) {
  const { metric, counts, comparison } = summary;
  if (!metric) {
    return (
      <Card>
        <CardHeader title="Your searches" />
        <p className="border-t border-line px-5 py-6 text-[0.8125rem] text-ink-soft">
          {comparison.available ? "The file states neither clicks nor impressions, so its searches cannot be ranked." : readableDates(comparison.message)}{" "}
          <TextLink href="/search/performance?sort=position" inline>See their positions</TextLink>
        </p>
      </Card>
    );
  }
  const all = (view: string, label: string, count: number | undefined) =>
    count ? <TextLink href={`/search/performance?view=${view}`}>{count === 1 ? "See how it changed" : `See all ${formatNumber(count)} ${label}`}</TextLink> : null;
  return (
    <section aria-labelledby="searches-heading" className="space-y-3">
      <div>
        <h2 id="searches-heading" className="text-[0.9375rem] font-semibold text-ink">Your searches</h2>
        <p className="text-[0.8125rem] text-ink-muted">
          {comparison.available
            ? `What people searched for, by ${metric}. Better and worse are against the period before.`
            : `What people searched for, by ${metric}. ${readableDates(comparison.message)}`}
        </p>
      </div>
      <div className={cn("grid gap-5", comparison.available && "md:grid-cols-2 xl:grid-cols-3")}>
        <Searches
          title="Doing best"
          className={comparison.available ? "md:max-xl:col-span-2" : undefined}
          rows={summary.top}
          empty={`No search has ${metric} in this period.`}
          footer={<TextLink href={`/search/performance?sort=${metric}`}>See every search</TextLink>}
          figure={(row) => (
            <>
              <span className="block font-medium text-ink tabular-nums">{formatCount(row.current[metric] ?? 0, metric)}</span>
              <Move value={movement(metric, row.difference?.[metric])} className="text-xs" />
            </>
          )}
          detail={(row) => about(row.current, metric)}
        />
        {comparison.available && (
          <>
            <Searches
              title="Getting better"
              rows={summary.improving}
              empty={`No search gained ${metric}.`}
              footer={all("improving", "that gained", counts?.improving)}
              figure={(row) => <Move value={movement(metric, row.difference?.[metric])} />}
              detail={(row) => `${formatNumber(row.current[metric] ?? 0)} ${metric}, ${formatNumber(row.previous?.[metric] ?? 0)} before`}
            />
            <Searches
              title="Getting worse"
              rows={summary.declining}
              empty={`No search lost ${metric}.`}
              footer={all("declining", "that lost", counts?.declining)}
              figure={(row) => <Move value={movement(metric, row.difference?.[metric])} />}
              detail={(row) => `${formatNumber(row.current[metric] ?? 0)} ${metric}, ${formatNumber(row.previous?.[metric] ?? 0)} before`}
            />
          </>
        )}
      </div>
      {comparison.available && counts && (
        <p className="text-xs text-ink-muted">
          {[
            counts.appeared ? `${many(counts.appeared, "search", "searches")} appeared that you were not shown for before` : null,
            counts.disappeared ? `${many(counts.disappeared, "search", "searches")} no longer ${counts.disappeared === 1 ? "appears" : "appear"}` : null,
          ]
            .filter(Boolean)
            .map((part) => `${part}. `)}
          Searches shown fewer than {summary.minImpressions} times in both periods are not judged, as small numbers jump around. A change is not proof of a trend.
        </p>
      )}
    </section>
  );
}

function Searches({
  title,
  rows,
  empty,
  footer,
  figure,
  detail,
  className,
}: {
  title: string;
  rows: SummaryRow[];
  empty: string;
  footer: ReactNode;
  figure: (row: SummaryRow) => ReactNode;
  detail: (row: SummaryRow) => string;
  className?: string;
}) {
  return (
    <Card className={cn("flex flex-col", className)}>
      <CardHeader title={title} />
      {rows.length === 0 ? (
        <p className="border-t border-line px-5 py-6 text-[0.8125rem] text-ink-soft">{empty}</p>
      ) : (
        <ul className="divide-y divide-line border-t border-line">
          {rows.map((row) => (
            <li key={row.label} className="flex items-start justify-between gap-3 px-5 py-2.5 text-[0.8125rem]">
              <span className="min-w-0">
                {row.keywordId ? (
                  <TextLink href={`/search/keywords/${row.keywordId}`}>{row.label}</TextLink>
                ) : (
                  <span className="font-medium wrap-anywhere text-ink">{row.label}</span>
                )}
                <span className="block text-xs text-ink-muted tabular-nums">{detail(row)}</span>
              </span>
              <span className="shrink-0 text-end">{figure(row)}</span>
            </li>
          ))}
        </ul>
      )}
      {footer && <div className="mt-auto border-t border-line px-5 py-2.5 text-[0.8125rem]">{footer}</div>}
    </Card>
  );
}

/** The open opportunities with the strongest evidence, the largest first, as the API orders them. */
function Opportunities() {
  const list = useProjectQuery<OpportunityList>("/opportunities?status=open&limit=5");
  return (
    <Card>
      <CardHeader title="Biggest opportunities" description="Where a change may bring more visitors. The strongest evidence comes first." />
      <SearchView part query={list} label="your opportunities">
        {(data) =>
          data.items.length === 0 ? (
            <p className="border-t border-line px-5 py-6 text-[0.8125rem] text-ink-soft">
              {data.lastRun
                ? `None are open. ZoiQuest last looked on ${formatDateTime(data.lastRun.at)}.`
                : "ZoiQuest has not looked for any yet. It looks when you ask it to."}{" "}
              <TextLink href="/search/opportunities" inline>{data.lastRun ? "Look again" : "Find opportunities"}</TextLink>
            </p>
          ) : (
            <>
              <ul className="divide-y divide-line border-t border-line">
                {data.items.map((o) => (
                  <li key={o.id}>
                    <Link href={`/search/opportunities?opportunity=${o.id}`} className="group flex items-start gap-3 px-5 py-3 hover:bg-sunken focus-visible:bg-sunken">
                      <span className="min-w-0 flex-1">
                        <span className="block text-xs text-ink-muted">{opportunityLabel(o.kind)}</span>
                        <span className="block font-medium wrap-anywhere text-ink">{o.title}</span>
                        <span className="mt-0.5 block text-[0.8125rem] text-ink-soft">{o.suggestedAction}</span>
                      </span>
                      <span className="mt-4 shrink-0 text-[0.8125rem] text-ink-soft tabular-nums max-sm:hidden">{opportunitySize(o)}</span>
                      <ChevronRight className="mt-4 size-4 shrink-0 text-ink-muted group-hover:text-ink rtl:rotate-180" aria-hidden />
                    </Link>
                  </li>
                ))}
              </ul>
              <div className="border-t border-line px-5 py-2.5 text-[0.8125rem]">
                <TextLink href="/search/opportunities">{data.total > data.items.length ? `See all ${formatNumber(data.total)} opportunities` : "Open opportunities"}</TextLink>
              </div>
            </>
          )
        }
      </SearchView>
    </Card>
  );
}

/** What the keywords are about and how they are sorted, as far as that is known. */
function YourKeywords({ data, measured }: { data: Overview; measured: boolean }) {
  const { intent, clusters, topics } = data;
  const classified = anyClassified(intent.byIntent);
  const facts = [
    // Without performance figures the groups have a card at the top of the page.
    { label: "Keyword groups", href: "/search/clusters", count: (measured && clusters?.clusters) || 0 },
    { label: "Topics", href: "/search/topics", count: topics.generated + topics.manual },
    { label: "Lists", href: "/search/lists", count: data.lists },
  ].filter((fact) => fact.count > 0);
  if (!classified && facts.length === 0) return null;
  return (
    <Card>
      <CardHeader title={classified ? "What your keywords are about" : "How your keywords are sorted"} description={classified ? "By what the searcher wants." : undefined} />
      <div className="space-y-4 px-5 pb-5 text-[0.8125rem]">
        {classified && <IntentBar counts={intent.byIntent} />}
        {facts.length > 0 && (
          <dl className="divide-y divide-line border-t border-line">
            {facts.map((fact) => (
              <div key={fact.label} className="flex items-center justify-between gap-3 py-1.5">
                <dt><TextLink href={fact.href}>{fact.label}</TextLink></dt>
                <dd className="font-medium text-ink tabular-nums">{formatNumber(fact.count)}</dd>
              </div>
            ))}
          </dl>
        )}
      </div>
    </Card>
  );
}

function RecentChanges({ data }: { data: Overview }) {
  return (
    <Card>
      <CardHeader title="Recent changes" />
      {data.recentChanges.length === 0 ? (
        <p className="border-t border-line px-5 py-6 text-[0.8125rem] text-ink-soft">Nothing has changed yet.</p>
      ) : (
        <ul className="divide-y divide-line border-t border-line">
          {data.recentChanges.map((event, index) => (
            <li key={`${event.at}-${index}`} className="flex flex-wrap justify-between gap-x-4 gap-y-0.5 px-5 py-2.5 text-[0.8125rem]">
              <span className="min-w-0 wrap-anywhere text-ink">{activityText(event)}</span>
              <span className="text-ink-muted">
                {event.by ?? "ZoiQuest"}, {formatDateTime(event.at)}
              </span>
            </li>
          ))}
        </ul>
      )}
      <div className="border-t border-line px-5 py-2.5 text-[0.8125rem]">
        <TextLink href="/search/history">See the full history</TextLink>
      </div>
    </Card>
  );
}

/** Where the project's data comes from, with the state of the Search Console connection. */
function Sources({ data }: { data: Overview }) {
  const { keywords, imports, searchConsole } = data;
  return (
    <Card>
      <CardHeader title="Where your data comes from" />
      <div className="space-y-4 px-5 pb-5 text-[0.8125rem]">
        <div>
          <p className="mb-1 font-medium text-ink">Google Search Console</p>
          <ConnectionHealth health={searchConsole.health} brief />
        </div>
        <div>
          <p className="font-medium text-ink">Imported files</p>
          <p className="text-ink-soft">
            {imports.committed === 0
              ? "None yet."
              : `${formatCount(imports.committed, "files")}${imports.lastAt ? `, the latest on ${formatDateTime(imports.lastAt)}` : ""}. Their figures are as the files state them; ZoiQuest has not checked them.`}
          </p>
        </div>
        <div>
          <p className="font-medium text-ink">Your keywords</p>
          <ul className="text-ink-soft">
            {Object.entries(keywords.byOrigin)
              .sort((a, b) => b[1] - a[1])
              .map(([origin, count]) => (
                <li key={origin} className="flex justify-between gap-3">
                  <span>{ORIGIN_LABEL[origin] ?? origin}</span>
                  <span className="tabular-nums">{formatNumber(count)}</span>
                </li>
              ))}
          </ul>
        </div>
      </div>
    </Card>
  );
}
