"use client";

import { FileText, Trash2, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ActionResult, EvidenceList, TextLink } from "@/features/website/ui";
import { countryName } from "@/lib/countries";
import { formatCount, formatDate, formatDateTime, formatNumber } from "@/lib/format";
import {
  INTENTS,
  INTENT_HELP,
  INTENT_LABEL,
  METRIC_HELP,
  METRIC_LABEL,
  ORIGIN_HINT,
  intentLabel,
  keywordTrend,
  metricSource,
  metricText,
  movement,
  periodFigure,
  periodText,
  revisableText,
  similarityWords,
  summarySource,
  type KeywordDetail,
  type MetricTerm,
  type PeriodMetric,
} from "@/lib/search";
import { cn } from "@/lib/utils";
import { SearchFrame } from "./frame";
import { useProjectPath, useProjectQuery, useSearchAction } from "./hooks";
import { ListChoice, useListChoice } from "./list-choice";
import { TrendCard } from "./trend-chart";
import {
  ChangeLog,
  Choice,
  DANGER,
  Details,
  Fact,
  Facts,
  Field,
  Figure,
  IntentBadge,
  Kpi,
  MetricName,
  Move,
  NotCheckedBadge,
  Notice,
  OriginBadge,
  SearchView,
  TABLE,
  TextInput,
  languageName,
} from "./ui";

/** Everything known about one keyword: its figures, what searchers want, how the website does for it and where it belongs. */
export function KeywordView({ id }: { id: string }) {
  const detail = useProjectQuery<KeywordDetail>(`/keywords/${id}`);
  const keyword = detail.data?.keyword;
  const mapped = detail.data?.mappings.some((m) => m.active);
  const measured = Boolean(detail.data?.performance.change?.current);
  return (
    <SearchFrame
      title={keyword?.text ?? "Keyword"}
      description={
        keyword &&
        `${languageName(keyword.language)}${keyword.country ? `, ${countryName(keyword.country)}` : ""}. Added ${formatDate(keyword.createdAt)}${detail.data?.createdBy ? ` by ${detail.data.createdBy}` : ""}.`
      }
      parent
      status={keyword && <OriginBadge origin={keyword.origin} />}
      actions={
        keyword && (
          <Button asChild variant={mapped ? "secondary" : "primary"}>
            <Link href={`/search/mapping?keyword=${id}`}>
              <FileText aria-hidden /> {mapped ? "Change its page" : "Choose a page for it"}
            </Link>
          </Button>
        )
      }
    >
      <SearchView query={detail} label="the keyword" missing={(e) => (e.status === 404 ? { title: "Keyword not found", reason: "It is not in the project shown, or it was deleted." } : null)}>
        {(data) => (
          <>
            <Known data={data} />
            <div className="grid items-start gap-5 xl:grid-cols-3">
              <div className="space-y-5 xl:col-span-2">
                <Performance data={data} />
                <Intent data={data} />
                {/* Without figures this side is short: the lists take turns so neither side ends far above the other. */}
                {!measured && <Similar data={data} />}
              </div>
              <div className="space-y-5">
                <Belongs data={data} />
                {measured && <Similar data={data} />}
              </div>
            </div>
            <More data={data} />
            <Delete data={data} />
          </>
        )}
      </SearchView>
    </SearchFrame>
  );
}

// The six things to know ---------------------------------------------------------------------------

const IMPORTED = ["search_volume", "keyword_difficulty", "cpc", "competition"] as const;

function Known({ data }: { data: KeywordDetail }) {
  const trend = keywordTrend(data.performance.change);
  const tile = (term: MetricTerm, props: { value: ReactNode; missing?: string; sub?: ReactNode }) => (
    <Kpi key={term} small label={METRIC_HELP[term].label} help={METRIC_HELP[term].text} {...props} />
  );
  // The latest file's value first, as the API orders them.
  const imported = (metric: (typeof IMPORTED)[number]) => {
    const values = data.metrics.filter((m) => m.metric === metric);
    const more = values.length > 1 ? `. ${formatCount(values.length - 1, "more values")} below` : "";
    return tile(metric, { value: metricText(values[0]), missing: "No file you imported states it", sub: values[0] && `From ${metricSource(values[0])}${more}` });
  };
  const lacking = IMPORTED.some((metric) => !data.metrics.some((m) => m.metric === metric));
  const intent = data.keyword.intent;
  return (
    <section aria-label="What is known about it" className="space-y-2">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {imported("search_volume")}
        {imported("keyword_difficulty")}
        {imported("cpc")}
        {tile("intent", { value: intent ? intentLabel(intent) : null, missing: "Not classified yet", sub: intent && INTENT_HELP[intent]?.text })}
        {imported("competition")}
        {tile("trend", {
          value: trend.value && trend.trend ? <Move value={{ text: trend.value, trend: trend.trend }} className="[&_svg]:size-5" /> : trend.value,
          missing: trend.text,
          sub: trend.value && trend.text.charAt(0).toUpperCase() + trend.text.slice(1),
        })}
      </div>
      <p className="text-xs text-ink-muted">
        Search volume, difficulty, CPC and competition are as your files state them. ZoiQuest has not checked them and never estimates them.{" "}
        {lacking && <TextLink href="/search/import" inline>Import a file that has them</TextLink>}
      </p>
    </section>
  );
}

// Performance --------------------------------------------------------------------------------------

const PERFORMANCE: PeriodMetric[] = ["clicks", "impressions", "ctr", "position"];

function Performance({ data }: { data: KeywordDetail }) {
  const { change, searchConsole: measured, imported } = data.performance;
  const current = change?.current;
  return (
    <>
      <Card>
        <CardHeader
          title="How your website does for it"
          description={
            change &&
            `${periodText(change.period.start, change.period.end)}${change.previousPeriod ? `, against ${periodText(change.previousPeriod.start, change.previousPeriod.end)}` : ""}. Source: ${summarySource(change)}. ${revisableText(change.recentDays) ?? ""}`
          }
        />
        {current ? (
          <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-b-card border-t border-line bg-line sm:grid-cols-4">
            {PERFORMANCE.map((metric) => (
              <div key={metric} className="bg-surface px-5 py-3.5">
                <dt className="text-[0.8125rem] text-ink-soft"><MetricName term={metric} /></dt>
                <dd className="mt-0.5">
                  <span className="block text-xl font-semibold text-ink">{periodFigure(metric, current[metric]) ?? <Figure value={null} missing="Not stated" />}</span>
                  <Move value={movement(metric, change.difference?.[metric])} className="text-xs" />
                </dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="border-t border-line px-5 py-5 text-[0.8125rem] text-ink-soft">
            {!change ? (
              <>
                No clicks or impressions are known yet. <TextLink href="/search/import?kind=performance" inline>Import a performance file</TextLink> or{" "}
                <TextLink href="/search/settings?tab=search-console" inline>connect Search Console</TextLink> to see them.
              </>
            ) : change.source === "gsc" ? (
              "Search Console lists no impressions for this exact search in this period. That is not proof that nobody searched for it: it leaves out rare searches."
            ) : (
              "Your latest performance file does not list this keyword."
            )}
          </p>
        )}
      </Card>
      {measured && (
        <TrendCard
          source="gsc"
          trend={measured.daily}
          height={200}
          description={`Measured by Search Console for ${measured.siteUrl}, day by day.`}
          footer="A gap is a day without figures: Search Console leaves out rare searches."
        />
      )}
      {measured && measured.pages.length > 0 && (
        <Card>
          <CardHeader
            title="Your pages Google showed for it"
            description={`${periodText(measured.periodStart, measured.periodEnd)}. ${measured.pages.length > 1 ? "Several pages for one search can compete with each other." : ""}`}
          />
          <div className={TABLE.region} role="region" aria-label="Your pages Google showed for it" tabIndex={0}>
            <table className={TABLE.table}>
              <thead className={TABLE.head}>
                <tr>
                  <th scope="col" className={TABLE.th}>Page</th>
                  <th scope="col" className={cn(TABLE.th, "text-end")}>Clicks</th>
                  <th scope="col" className={cn(TABLE.th, "text-end")}>Impressions</th>
                  <th scope="col" className={cn(TABLE.th, "text-end max-sm:hidden")}>Position</th>
                </tr>
              </thead>
              <tbody>
                {measured.pages.map((p) => (
                  <tr key={p.page} className={TABLE.row}>
                    <th scope="row" className={cn(TABLE.td, TABLE.name, "font-normal break-all")}>{p.page}</th>
                    <td className={cn(TABLE.td, TABLE.number)}><Figure value={p.clicks} /></td>
                    <td className={cn(TABLE.td, TABLE.number)}><Figure value={p.impressions} /></td>
                    <td className={cn(TABLE.td, TABLE.number, "max-sm:hidden")}><Figure value={p.position} format={(n) => n.toFixed(1)} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
      {imported.length > 1 && (
        <Card>
          <CardHeader title="Period by period" description="What each of your performance files states for it, the latest first. Figures of different tools are not comparable." />
          <div className={TABLE.region} role="region" aria-label="Period by period" tabIndex={0}>
            <table className={TABLE.table}>
              <thead className={TABLE.head}>
                <tr>
                  <th scope="col" className={TABLE.th}>Period</th>
                  <th scope="col" className={cn(TABLE.th, "text-end")}>Clicks</th>
                  <th scope="col" className={cn(TABLE.th, "text-end")}>Impressions</th>
                  <th scope="col" className={cn(TABLE.th, "text-end max-sm:hidden")}>Position</th>
                  <th scope="col" className={cn(TABLE.th, "max-md:hidden")}>File</th>
                </tr>
              </thead>
              <tbody>
                {imported.map((file) => (
                  <tr key={file.importId} className={TABLE.row}>
                    <th scope="row" className={cn(TABLE.td, "font-medium")}>{file.periodStart && file.periodEnd ? periodText(file.periodStart, file.periodEnd) : "Not stated"}</th>
                    <td className={cn(TABLE.td, TABLE.number)}><Figure value={file.clicks} missing="Not stated" /></td>
                    <td className={cn(TABLE.td, TABLE.number)}><Figure value={file.impressions} missing="Not stated" /></td>
                    <td className={cn(TABLE.td, TABLE.number, "max-sm:hidden")}><Figure value={file.position} missing="Not stated" format={(n) => n.toFixed(1)} /></td>
                    <td className={cn(TABLE.td, "min-w-40 wrap-anywhere max-md:hidden")}>{[file.declaredSource, file.fileName].filter(Boolean).join(", ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </>
  );
}

// Intent -------------------------------------------------------------------------------------------

function Intent({ data }: { data: KeywordDetail }) {
  const path = useProjectPath();
  const correct = useSearchAction();
  const reset = useSearchAction();
  const info = data.intent;
  const [editing, setEditing] = useState(false);
  const [intent, setIntent] = useState<string>(info.intent ?? "informational");
  const [note, setNote] = useState("");
  const [done, setDone] = useState<string | null>(null);
  const help = INTENT_HELP[info.intent ?? "unclassified"];
  const own = path(`/keywords/${data.keyword.id}/intent`);
  return (
    <Card>
      <CardHeader title="What the searcher wants">
        <Button size="sm" aria-expanded={editing} onClick={() => setEditing(!editing)}>{editing ? "Cancel" : "Change it"}</Button>
      </CardHeader>
      <div className="space-y-4 border-t border-line px-5 py-4 text-[0.8125rem]">
        <div className="space-y-1">
          <p><IntentBadge intent={info.intent} /></p>
          <p className="text-ink">
            {help?.text}
            {help?.page && <span className="text-ink-soft"> A good page for it: {help.page.charAt(0).toLowerCase() + help.page.slice(1)}.</span>}
          </p>
          <p className="text-xs text-ink-muted">
            {info.method === "manual"
              ? `Set by hand${info.setBy ? ` by ${info.setBy}` : ""}${info.setAt ? ` on ${formatDateTime(info.setAt)}` : ""}. ZoiQuest never overwrites it.${info.note ? ` Note: ${info.note}` : ""}`
              : info.method === "rules"
                ? "Worked out from its words by ZoiQuest's rules. They can be wrong: change it if you know better."
                : "Not worked out yet. Set it here, or let ZoiQuest classify every keyword at once under Search intent."}
          </p>
        </div>
        {!info.supported && <Notice>The rules know English words only, so in {languageName(data.keyword.language)} the intent is left open instead of guessed.</Notice>}
        {editing && (
          <form
            className="flex flex-wrap items-end gap-3 rounded-md bg-sunken p-4"
            aria-label="Change the intent"
            onSubmit={(event) => {
              event.preventDefault();
              setDone(null);
              correct.mutate(
                { path: own, body: { intent, note: note.trim() || null } },
                {
                  onSuccess: () => {
                    setNote("");
                    setEditing(false);
                    setDone("Saved. ZoiQuest will not overwrite it.");
                  },
                },
              );
            }}
          >
            <Field label="Intent" className="w-56">
              <Choice value={intent} onChange={setIntent} options={INTENTS.map((value) => ({ value, label: INTENT_LABEL[value] }))} />
            </Field>
            <Field label="Why (optional)" className="min-w-48 flex-1">
              <TextInput value={note} onChange={setNote} maxLength={300} />
            </Field>
            <Button type="submit" variant="primary" disabled={correct.isPending}>{correct.isPending ? "Saving…" : "Save"}</Button>
            {info.method === "manual" && (
              <Button
                disabled={reset.isPending}
                onClick={() => {
                  setDone(null);
                  reset.mutate(
                    { path: own, method: "DELETE" },
                    {
                      onSuccess: () => {
                        setEditing(false);
                        setDone("Back to what the rules say.");
                      },
                    },
                  );
                }}
              >
                Use the rules again
              </Button>
            )}
          </form>
        )}
        <ActionResult error={correct.error ?? reset.error} success={done} />
        {(info.matched.length > 0 || info.reason) && (
          <Details summary="Why ZoiQuest says so">
            <div className="space-y-2 text-ink-soft">
              {info.reason && <p>{info.reason}</p>}
              {info.method === "manual" && info.rulesIntent !== null && <p>The rules would say: {intentLabel(info.rulesIntent)}.</p>}
              {info.candidates && info.candidates.length > 0 && <p>These fit about equally well: {info.candidates.map(intentLabel).join(", ")}.</p>}
              {info.matched.length > 0 && (
                <table className="w-full max-w-xl">
                  <caption className="sr-only">Rules that matched</caption>
                  <thead>
                    <tr>
                      <th scope="col" className="py-1 text-start font-medium">Words found</th>
                      <th scope="col" className="py-1 text-start font-medium">They point to</th>
                      <th scope="col" className="py-1 text-end font-medium">Weight</th>
                    </tr>
                  </thead>
                  <tbody>
                    {info.matched.map((m) => (
                      <tr key={m.rule} className="border-t border-line">
                        <th scope="row" className="py-1 text-start font-normal text-ink" title={`Rule ${m.rule}`}>“{m.words}”</th>
                        <td className="py-1">{intentLabel(m.intent)}</td>
                        <td className="py-1 text-end tabular-nums">{m.weight}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {info.margin !== null && (
                <p className="text-xs text-ink-muted">
                  Lead over the next intent: {info.margin.toFixed(2)}, from 0 (a tie) to 1 (no doubt between them).{info.ruleset !== null && ` Rules version ${info.ruleset}.`}
                </p>
              )}
            </div>
          </Details>
        )}
      </div>
    </Card>
  );
}

// Where it belongs ---------------------------------------------------------------------------------

function Belongs({ data }: { data: KeywordDetail }) {
  const { cluster, segments } = data;
  const pages = data.mappings.filter((m) => m.active);
  return (
    <Card>
      <CardHeader title="Where it belongs" />
      <Facts className="border-t border-line px-5 py-4 sm:grid-cols-[minmax(4.5rem,max-content)_1fr]">
        <Fact label="Page">
          {pages.length === 0 ? (
            <span className="text-ink-muted">None chosen yet</span>
          ) : (
            <ul className="space-y-2">
              {pages.map((m) => (
                <li key={m.id}>
                  <span className="block break-all">{m.url}</span>
                  <span className="mt-0.5 flex flex-wrap gap-1.5">
                    <Badge tone={m.role === "primary" ? "info" : "neutral"}>{m.role === "primary" ? "Main keyword of the page" : "Supporting keyword"}</Badge>
                    <NotCheckedBadge />
                  </span>
                </li>
              ))}
            </ul>
          )}
          {pages.length > 1 && <span className="mt-1.5 block text-xs text-ink-muted">Several pages for one keyword can compete with each other.</span>}
        </Fact>
        <Fact label="Group">
          {cluster ? (
            <>
              <TextLink href={`/search/clusters?cluster=${cluster.id}`} inline>{cluster.name}</TextLink>{" "}
              <span className="text-ink-muted">
                ({formatCount(cluster.size, "keywords")}
                {cluster.lead && cluster.lead.id !== data.keyword.id ? `, ${similarityWords(cluster.similarityToLead).toLowerCase()} to “${cluster.lead.text}”` : cluster.lead ? ", this is its main keyword" : ""}
                {cluster.assigned === "manual" ? ", placed by hand" : ""})
              </span>
            </>
          ) : (
            <span className="text-ink-muted">In no group</span>
          )}
        </Fact>
        <Fact label="Topic">{cluster?.topic ? <TextLink href={`/search/topics?topic=${cluster.topic.id}`} inline>{cluster.topic.name}</TextLink> : <span className="text-ink-muted">None</span>}</Fact>
        <Fact label="Lists"><Lists data={data} /></Fact>
        {segments.length > 0 && (
          <Fact label="Segments">
            <ul className="space-y-1">
              {segments.map((s) => (
                <li key={s.id}>
                  <span className={s.inside ? "text-ink" : "text-ink-muted"}>
                    {s.inside ? "In" : "Not in"} {s.name}
                  </span>
                  {(s.term || s.excludedBy) && (
                    <span className="block text-xs text-ink-muted">{s.excludedBy ? `“${s.term}” matches, but “${s.excludedBy}” takes it out` : `because of “${s.term}”`}</span>
                  )}
                </li>
              ))}
            </ul>
          </Fact>
        )}
      </Facts>
    </Card>
  );
}

function Lists({ data }: { data: KeywordDetail }) {
  const path = useProjectPath();
  const change = useSearchAction();
  const list = useListChoice();
  const [adding, setAdding] = useState(false);
  const bulk = (action: string, listId: string, onSuccess?: () => void) =>
    change.mutate({ path: path("/keywords/bulk"), body: { action, keywordIds: [data.keyword.id], listId } }, { onSuccess });
  const add = async () => {
    try {
      const listId = await list.resolve();
      if (listId) bulk("add_to_list", listId, () => setAdding(false));
    } catch {
      // The form shows why.
    }
  };
  return (
    <div className="space-y-2">
      {data.lists.length === 0 ? (
        <span className="text-ink-muted">In no list</span>
      ) : (
        <ul className="flex flex-wrap gap-1.5">
          {data.lists.map((l) => (
            <li key={l.id} className="inline-flex items-center gap-1 rounded-md border border-line-strong ps-2">
              <TextLink href={`/search/lists?list=${l.id}`}>{l.name}</TextLink>
              <button
                type="button"
                aria-label={`Take it off the list ${l.name}`}
                disabled={change.isPending}
                onClick={() => bulk("remove_from_list", l.id)}
                className="inline-flex size-7 items-center justify-center text-ink-muted hover:text-ink"
              >
                <X className="size-3.5" aria-hidden />
              </button>
            </li>
          ))}
        </ul>
      )}
      {adding ? (
        <form
          className="space-y-2"
          aria-label="Add it to a list"
          onSubmit={(event) => {
            event.preventDefault();
            void add();
          }}
        >
          <ListChoice choice={list} label="List" empty="Choose a list" />
          <div className="flex gap-2">
            <Button size="sm" variant="primary" type="submit" disabled={!list.id || !list.ready || list.pending || change.isPending}>Add</Button>
            <Button size="sm" variant="ghost" onClick={() => setAdding(false)}>Cancel</Button>
          </div>
        </form>
      ) : (
        <Button size="sm" onClick={() => setAdding(true)} className="flex">Add to a list</Button>
      )}
      <ActionResult error={list.error ?? change.error} />
    </div>
  );
}

/** Keywords one page could serve together with this one. */
function Similar({ data }: { data: KeywordDetail }) {
  const same = new Set(data.variants.map((v) => v.id));
  const rows = [...data.variants.map((v) => ({ ...v, words: "Same words" })), ...data.similar.filter((s) => !same.has(s.id)).map((s) => ({ ...s, words: similarityWords(s.similarity) }))];
  return (
    <Card>
      <CardHeader title="Similar keywords" description="In this project, by their words. One page can often rank for several of them." />
      {rows.length === 0 ? (
        <p className="border-t border-line px-5 py-5 text-[0.8125rem] text-ink-soft">None of your keywords is similar to this one.</p>
      ) : (
        <ul className="divide-y divide-line border-t border-line text-[0.8125rem]">
          {rows.map((k) => (
            <li key={k.id} className="flex items-center justify-between gap-3 px-5 py-1.5">
              <TextLink href={`/search/keywords/${k.id}`}>{k.text}</TextLink>
              <span className="shrink-0 text-xs text-ink-muted">{k.words}</span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

// Details ------------------------------------------------------------------------------------------

function More({ data }: { data: KeywordDetail }) {
  const { keyword, metrics, history } = data;
  const before = data.mappings.filter((m) => !m.active);
  return (
    <Card>
      <CardHeader title="More about this keyword" />
      <div className="space-y-3 border-t border-line px-5 py-4 text-[0.8125rem]">
        {metrics.length > 0 && (
          <Details summary={`Every figure your files state (${formatNumber(metrics.length)})`}>
            <p className="mb-2 text-ink-soft">Values of different files stay apart: ZoiQuest never adds them up or averages them.</p>
            <div className="relative overflow-x-auto rounded-md border border-line" role="region" aria-label="Every figure your files state" tabIndex={0}>
              <table className={TABLE.table}>
                <thead className={TABLE.head}>
                  <tr>
                    <th scope="col" className={TABLE.th}>Figure</th>
                    <th scope="col" className={cn(TABLE.th, "text-end")}>Value as stated</th>
                    <th scope="col" className={cn(TABLE.th, "max-md:hidden")}>Stated by</th>
                    <th scope="col" className={cn(TABLE.th, "max-md:hidden")}>File and row</th>
                    <th scope="col" className={cn(TABLE.th, "max-md:hidden")}>For the date</th>
                    <th scope="col" className={cn(TABLE.th, "max-md:hidden")}>Imported</th>
                  </tr>
                </thead>
                <tbody>
                  {metrics.map((m, index) => {
                    const place = `${m.fileName ?? "File"}${m.sourceRow ? `, row ${m.sourceRow}` : ""}`;
                    const day = m.observedOn && periodText(m.observedOn, m.observedOn);
                    return (
                      <tr key={`${m.importId}-${m.metric}-${index}`} className={TABLE.row}>
                        <th scope="row" className={cn(TABLE.td, TABLE.name, "font-medium")}>
                          {METRIC_LABEL[m.metric] ?? m.metric}
                          {/* On a small screen, what the other columns say. */}
                          <span className="mt-0.5 block text-xs font-normal wrap-anywhere text-ink-muted md:hidden">
                            {[m.sourceLabel, place, day && `for ${day}`, `imported ${formatDate(m.collectedAt)}`].filter(Boolean).join(", ")}
                          </span>
                        </th>
                        <td className={cn(TABLE.td, TABLE.number)}>{metricText(m) ?? <span className="text-ink-muted">Not available</span>}</td>
                        <td className={cn(TABLE.td, "max-md:hidden")}>{m.sourceLabel ?? <span className="text-ink-muted">Not stated</span>}</td>
                        <td className={cn(TABLE.td, "min-w-40 wrap-anywhere max-md:hidden")}>{place}</td>
                        <td className={cn(TABLE.td, "whitespace-nowrap max-md:hidden")}>{day ?? <span className="text-ink-muted">Not stated</span>}</td>
                        <td className={cn(TABLE.td, "whitespace-nowrap max-md:hidden")}>{formatDate(m.collectedAt)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </Details>
        )}
        <Details summary="How it came into the project">
          <div className="space-y-2">
            <p className="text-ink-soft">{ORIGIN_HINT[keyword.origin]}</p>
            <Facts>
              <Fact label="Length">
                {formatCount(keyword.wordCount, "words")}, {formatCount(keyword.charCount, "characters")}
              </Fact>
              <Fact label="Compared as">{keyword.normalized}</Fact>
            </Facts>
            {keyword.originDetail && <EvidenceList evidence={keyword.originDetail} />}
          </div>
        </Details>
        {before.length > 0 && (
          <Details summary={`Pages it had before (${formatNumber(before.length)})`}>
            <ul className="space-y-1.5">
              {before.map((m) => (
                <li key={m.id}>
                  <span className="break-all">{m.url}</span>{" "}
                  <span className="text-ink-muted">
                    until {m.removedAt ? formatDateTime(m.removedAt) : "not recorded"}
                    {m.removalReason && `: ${m.removalReason}`}
                  </span>
                </li>
              ))}
            </ul>
          </Details>
        )}
        <Details summary={`History (${formatNumber(history.length)})`}>
          <ChangeLog items={history} />
        </Details>
      </div>
    </Card>
  );
}

function Delete({ data }: { data: KeywordDetail }) {
  const path = useProjectPath();
  const router = useRouter();
  const remove = useSearchAction();
  const [confirming, setConfirming] = useState(false);
  const own = path(`/keywords/${data.keyword.id}`);
  if (!confirming)
    return (
      <div>
        <Button size="sm" variant="ghost" onClick={() => setConfirming(true)}>
          <Trash2 aria-hidden /> Delete this keyword
        </Button>
      </div>
    );
  return (
    <Card className="space-y-3 px-5 py-4">
      <Notice tone="caution">The keyword is deleted with its imported figures and its places in lists, groups and page mappings. It cannot be undone.</Notice>
      <div className="flex flex-wrap gap-2">
        <Button className={DANGER} disabled={remove.isPending} onClick={() => remove.mutate({ path: own, method: "DELETE", deletes: own }, { onSuccess: () => router.push("/search/keywords") })}>
          Delete the keyword
        </Button>
        <Button variant="ghost" onClick={() => setConfirming(false)}>Keep it</Button>
      </div>
      <ActionResult error={remove.error} />
    </Card>
  );
}
