"use client";

import { FileText, Search } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Drawer } from "@/components/ui/overlay";
import { ActionResult, TextLink } from "@/features/website/ui";
import { formatCount, formatDateTime, formatNumber } from "@/lib/format";
import {
  exactFirst,
  METRIC_HELP,
  similarityWords,
  type ClusterDetail,
  type ClusterList,
  type ClusterRow,
  type ClusterRunSummary,
  type KeywordRow,
  type Page,
  type Run,
  type SearchSettings,
  type TopicTree,
} from "@/lib/search";
import { cn } from "@/lib/utils";
import { query } from "@/lib/website";
import { DataRows, OffsetPager, type DataColumn } from "./data-table";
import { SearchFrame } from "./frame";
import { GroupKeywords, GroupingState, useGroupingRuns } from "./grouping";
import { useAddress, useProject, useProjectPath, useProjectQuery, useSearchAction, useSearchQuery, useSteady } from "./hooks";
import {
  ActiveFilters,
  ChangeLog,
  Check,
  Choice,
  Coverage,
  DANGER,
  Details,
  FILTER,
  FILTER_ROW,
  FILTER_SEARCH,
  Fact,
  Facts,
  Field,
  IntentBadge,
  Notice,
  SearchBox,
  SearchView,
  TextInput,
  Welcome,
} from "./ui";

const PAGE = 25;
type Order = "size" | "name" | "unmapped";
const ORDERS: { value: Order; label: string }[] = [
  { value: "size", label: "Largest first" },
  { value: "unmapped", label: "Most without a page" },
  { value: "name", label: "A to Z" },
];

export function ClustersView() {
  const address = useAddress();
  const { project } = useProject();
  const runs = useGroupingRuns();
  const open = address.get("cluster");
  const show = (id: string | null) => address.set({ cluster: id });
  return (
    <SearchFrame title="Keyword groups" description="Similar keywords, put together. One good page can often be found for a whole group. SEO tools call these groups clusters.">
      <SearchView query={runs} label="your keyword groups">
        {(data) => {
          const latest = data.items.find((r) => r.status === "completed");
          if (latest) return <Groups key={project?.id} latest={latest} items={data.items} active={data.active} onOpen={show} />;
          return (
            <>
              <GroupingState {...data} />
              <NoGroups keywords={project?.keywordCount ?? 0} active={data.active} />
            </>
          );
        }}
      </SearchView>
      {open && <GroupDrawer id={open} onClose={() => show(null)} onOpen={show} />}
    </SearchFrame>
  );
}

function NoGroups({ keywords, active }: { keywords: number; active: Run | null }) {
  const enough = keywords >= 2;
  return (
    <Welcome
      title={enough ? "Put similar keywords together" : "Add keywords first"}
      text={
        enough
          ? `ZoiQuest compares the words of your ${formatNumber(keywords)} keywords and puts the ones that are alike in one group. You can change every group afterwards.`
          : "Groups are made from at least two keywords. Add the ones that matter to you, then come back."
      }
      actions={
        enough ? (
          <GroupKeywords active={active} />
        ) : (
          <Button asChild variant="primary">
            <Link href="/search/discover">
              <Search aria-hidden /> Find keywords
            </Link>
          </Button>
        )
      }
      parts={[
        { title: "Fewer, better pages", text: "One page for a whole group, instead of one for every keyword." },
        { title: "Gaps at a glance", text: "Which groups have no page of your website yet." },
        { title: "Topics", text: "Groups that belong together become a topic, so you see what you cover." },
        { title: "Your changes stay", text: "A group you change by hand is kept when you group again." },
      ]}
    />
  );
}

// The groups ---------------------------------------------------------------------------------------

function Groups({ latest, items, active, onOpen }: { latest: Run; items: Run[]; active: Run | null; onOpen: (id: string) => void }) {
  const [again, setAgain] = useState(false);
  const summary = latest.summary as unknown as ClusterRunSummary;
  return (
    <>
      <GroupingState items={items} active={active} />
      <Card>
        <CardHeader
          title="Your groups"
          description={`${formatNumber(summary.clustered)} of ${formatCount(summary.keywords, "keywords")} were put in ${formatCount(summary.clusters, "groups")} on ${formatDateTime(latest.finishedAt ?? latest.createdAt)}. Open a group to see its keywords.`}
        >
          <Button size="sm" aria-expanded={again} onClick={() => setAgain(!again)}>Group again</Button>
        </CardHeader>
        {again && (
          <div className="space-y-3 border-t border-line bg-sunken/50 px-5 py-4 text-[0.8125rem]">
            <p className="max-w-[70ch] text-ink-soft">Do this after adding keywords. Groups you changed by hand stay as they are; the others are made anew.</p>
            <GroupKeywords active={active} label="Group again now" />
          </div>
        )}
        <GroupTable onOpen={onOpen} />
      </Card>
      <Ungrouped />
      <Technical latest={latest} summary={summary} />
    </>
  );
}

function GroupTable({ onOpen }: { onOpen: (id: string) => void }) {
  const address = useAddress();
  const [offset, setOffset] = useState(0);
  const q = address.get("q") ?? "";
  const sort = ORDERS.find((o) => o.value === address.get("sort"))?.value ?? "size";
  const without = address.get("mapped") === "no";
  const list = useSteady(useProjectQuery<ClusterList>(`/clusters${query({ q: q || undefined, sort, unmappedOnly: without || undefined, limit: PAGE, offset })}`));
  const change = (next: Record<string, string | null>) => {
    address.set(next);
    setOffset(0);
  };
  const columns: DataColumn<ClusterRow>[] = [
    {
      key: "name",
      label: "Group",
      value: (g) => g.name,
      render: (g) => {
        const others = g.sample.filter((m) => m.text !== g.name);
        return (
          <>
            <button type="button" onClick={() => onOpen(g.id)} className="min-h-6 text-start text-cobalt-deep underline decoration-cobalt-deep/40 underline-offset-4 wrap-anywhere hover:decoration-current">
              {g.name}
            </button>
            {others.length > 0 && (
              <span className="block max-w-xl text-xs font-normal text-ink-muted max-sm:line-clamp-2">
                {others.map((m) => m.text).join(", ")}
                {g.size > others.length + 1 && ` and ${formatNumber(g.size - others.length - 1)} more`}
              </span>
            )}
            {(g.locked || g.nameOrigin === "manual") && (
              <span className="mt-1 flex flex-wrap gap-1">
                {g.locked && <Badge tone="info">Kept as it is</Badge>}
                {g.nameOrigin === "manual" && <Badge>Named by you</Badge>}
              </span>
            )}
          </>
        );
      },
    },
    { key: "size", label: "Keywords", numeric: true, value: (g) => g.size },
    {
      key: "mapped",
      label: "With a page",
      help: "How many of its keywords have a page of your website chosen for them.",
      numeric: true,
      from: "sm",
      value: (g) => g.mappedKeywords,
      render: (g) => <Coverage part={g.mappedKeywords} whole={g.size} />,
    },
    {
      key: "topic",
      label: "Topic",
      from: "md",
      value: (g) => g.topic?.name ?? null,
      missing: "None",
      render: (g) => g.topic && <TextLink href={`/search/topics?topic=${g.topic.id}`}>{g.topic.name}</TextLink>,
    },
  ];
  return (
    <>
      <div className={cn(FILTER_ROW, "pt-0")}>
        <SearchBox label="Find a group" value={q} onSearch={(text) => change({ q: text || null })} className={cn(FILTER_SEARCH, "sm:max-w-72")} />
        <Check label="Without a page only" checked={without} onChange={(on) => change({ mapped: on ? "no" : null })} />
        <Choice aria-label="Sort by" value={sort} onChange={(value) => change({ sort: value === "size" ? null : value })} options={ORDERS} className={cn(FILTER, "sm:ms-auto")} />
      </div>
      <ActiveFilters
        filters={[
          ...(q ? [{ key: "q", text: `Contains “${q}”`, onRemove: () => change({ q: null }) }] : []),
          ...(without ? [{ key: "mapped", text: "None of its keywords has a page", onRemove: () => change({ mapped: null }) }] : []),
        ]}
        onClear={() => change({ q: null, mapped: null })}
      />
      <SearchView part query={list} label="your groups">
        {(data) => (
          <div aria-busy={list.stale} className={cn("transition-opacity", list.stale && "opacity-60")}>
            <DataRows title="Keyword groups" columns={columns} rows={data.items} rowKey={(g) => g.id}>
              {data.items.length === 0 && (
                <>
                  <p className="font-medium text-ink">{q || without ? "No group matches" : "There are no groups"}</p>
                  <p className="mt-1">{q || without ? "Remove a filter to see more of them." : "None of your keywords are alike enough. Group again with a lower setting under Options, or make a group yourself below."}</p>
                </>
              )}
            </DataRows>
            <OffsetPager label="Groups" offset={offset} total={data.total} shown={data.items.length} size={PAGE} onChange={setOffset} />
          </div>
        )}
      </SearchView>
    </>
  );
}

/** Keywords no group took, from which a person can make a group. */
function Ungrouped() {
  const path = useProjectPath();
  const page = useProjectQuery<Page<KeywordRow>>("/keywords?clustered=false&limit=100");
  const create = useSearchAction<{ id: string }>();
  const [open, setOpen] = useState(false);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [name, setName] = useState("");
  const total = page.data?.total ?? page.data?.items.length ?? 0;
  if (page.data && total === 0 && !create.data) return null;
  return (
    <Card>
      <CardHeader
        title={page.data ? `Keywords in no group (${formatNumber(total)})` : "Keywords in no group"}
        description="Nothing else is alike enough, or they were added after the last grouping. You can put some together yourself."
      >
        <Button size="sm" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Hide them" : "Show them"}</Button>
      </CardHeader>
      {open && (
        <SearchView part query={page} label="keywords in no group">
          {(data) => (
            <form
              className="space-y-4 border-t border-line px-5 py-4 text-[0.8125rem]"
              aria-label="Make a group"
              onSubmit={(event) => {
                event.preventDefault();
                create.mutate(
                  { path: path("/clusters"), body: { name: name.trim(), keywordIds: [...chosen] } },
                  {
                    onSuccess: () => {
                      setChosen(new Set());
                      setName("");
                    },
                  },
                );
              }}
            >
              <ul className="grid max-h-72 gap-x-5 gap-y-1 overflow-y-auto sm:grid-cols-2 xl:grid-cols-3">
                {data.items.map((k) => (
                  <li key={k.id}>
                    <Check
                      label={<span className="wrap-anywhere">{k.text}</span>}
                      checked={chosen.has(k.id)}
                      onChange={(on) =>
                        setChosen((current) => {
                          const next = new Set(current);
                          if (on) next.add(k.id);
                          else next.delete(k.id);
                          return next;
                        })
                      }
                    />
                  </li>
                ))}
              </ul>
              {data.total !== null && data.total > data.items.length && (
                <p className="text-ink-muted">
                  These are the first {formatNumber(data.items.length)} of {formatNumber(data.total)}. <TextLink href="/search/keywords?clustered=no" inline>See all of them</TextLink>
                </p>
              )}
              <div className="flex flex-wrap items-end gap-3">
                <Field label="Name of the new group" className="w-64">
                  <TextInput value={name} onChange={setName} maxLength={300} />
                </Field>
                <Button type="submit" variant="primary" disabled={chosen.size === 0 || !name.trim() || create.isPending}>
                  {chosen.size === 0 ? "Make a group" : `Make a group of ${formatNumber(chosen.size)}`}
                </Button>
                {chosen.size === 0 && !create.data && <p className="self-center text-ink-muted">Tick the keywords that belong together, then name the group.</p>}
              </div>
              <ActionResult error={create.error} success={create.data ? "The group is made. It stays as it is when you group again." : null} />
            </form>
          )}
        </SearchView>
      )}
    </Card>
  );
}

function Technical({ latest, summary }: { latest: Run; summary: ClusterRunSummary }) {
  const config = useSearchQuery<SearchSettings>("/settings").data?.clustering;
  return (
    <Details summary="How the groups are made">
      <div className="space-y-3">
        <p className="max-w-[75ch] text-ink-soft">
          ZoiQuest compares the words and parts of words keywords share, and puts those that are alike enough around one main keyword. It looks at spelling and wording only: it does not know what people mean,
          and a group says nothing about how many people search. The same keywords always give the same groups.
        </p>
        <Facts className="max-w-3xl">
          <Fact label="Keywords compared">{formatNumber(summary.keywords)}</Fact>
          <Fact label="Left in no group">{formatNumber(summary.unclustered)}</Fact>
          <Fact label="Largest and middle size">
            {formatNumber(summary.largest)} and {formatNumber(summary.median)} keywords
          </Fact>
          {summary.carriedLocked > 0 && <Fact label="Kept as you changed them">{formatCount(summary.carriedLocked, "groups")}</Fact>}
          {summary.stability && (
            <Fact label="Since the time before">
              {formatNumber(summary.stability.clustersLargelyUnchanged)} of {formatNumber(summary.stability.clusters)} groups kept at least 80% of their keywords
            </Fact>
          )}
          <Fact label="How alike they must be">{String(latest.params.threshold)}, from 0 (not at all) to 1 (the same words)</Fact>
          {config && (
            <Fact label="Method">
              {config.algorithm}: TF-IDF weights and cosine similarity. Up to {formatNumber(config.maxKeywords)} keywords, in the background above {formatNumber(config.inlineMax)}. The last {config.runsKept} groupings
              are kept.
            </Fact>
          )}
          <Fact label="Took">{summary.seconds} seconds</Fact>
        </Facts>
      </div>
    </Details>
  );
}

// One group ----------------------------------------------------------------------------------------

function GroupDrawer({ id, onClose, onOpen }: { id: string; onClose: () => void; onOpen: (id: string) => void }) {
  const detail = useProjectQuery<ClusterDetail>(`/clusters/${id}`);
  return (
    <Drawer
      open
      onOpenChange={(open) => !open && onClose()}
      title={detail.data?.name ?? "Keyword group"}
      description={detail.data && `${formatCount(detail.data.size, "keywords")}${detail.data.topic ? `, in the topic “${detail.data.topic.name}”` : ""}`}
      className="max-w-2xl"
    >
      <SearchView query={detail} label="the group" missing={(e) => (e.status === 404 ? { title: "Group not found", reason: "It was dissolved or merged, or your keywords were grouped again since." } : null)}>
        {(data) => <Group key={data.id} data={data} onClose={onClose} onOpen={onOpen} />}
      </SearchView>
    </Drawer>
  );
}

function Group({ data, onClose, onOpen }: { data: ClusterDetail; onClose: () => void; onOpen: (id: string) => void }) {
  const path = useProjectPath();
  const members = useSearchAction();
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [done, setDone] = useState<string | null>(null);
  const locked = !data.editable;
  const mapped = data.members.filter((m) => m.mapped).length;
  const lead = data.members.find((m) => m.isLead);
  const own = path(`/clusters/${data.id}`);
  return (
    <div className="space-y-5 text-[0.8125rem]">
      {locked && <Notice>Your keywords were grouped again since. Only the latest groups can be changed.</Notice>}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-ink-soft">
          {mapped === 0 ? "None of its keywords has a page yet." : mapped === data.size ? "All of its keywords have a page." : `${formatNumber(mapped)} of its ${formatCount(data.size, "keywords")} have a page.`}
        </p>
        <Button asChild variant={mapped === data.size ? "secondary" : "primary"} size="sm">
          <Link href={`/search/mapping?cluster=${data.id}`}>
            <FileText aria-hidden /> Choose a page for the group
          </Link>
        </Button>
      </div>
      <section className="space-y-2">
        <h3 className="font-medium text-ink">Its keywords</h3>
        <DataRows
          title="Keywords of the group"
          className="rounded-md border"
          rows={data.members}
          rowKey={(m) => m.keywordId}
          select={
            locked
              ? undefined
              : {
                  allLabel: "Choose every keyword of the group",
                  label: (m) => `Choose ${m.text}`,
                  chosen: (m) => chosen.has(m.keywordId),
                  onChange: (rows, on) => {
                    setDone(null);
                    setChosen((current) => {
                      const next = new Set(current);
                      for (const m of rows) {
                        if (on) next.add(m.keywordId);
                        else next.delete(m.keywordId);
                      }
                      return next;
                    });
                  },
                }
          }
          columns={[
            {
              key: "text",
              label: "Keyword",
              value: (m) => m.text,
              render: (m) => (
                <>
                  <TextLink href={`/search/keywords/${m.keywordId}`}>{m.text}</TextLink>
                  {(m.isLead || m.mapped) && (
                    <span className="flex flex-wrap gap-1">
                      {m.isLead && <Badge tone="info">Main keyword</Badge>}
                      {m.mapped && <Badge>Has a page</Badge>}
                    </span>
                  )}
                </>
              ),
            },
            {
              key: "alike",
              label: "How alike",
              help: lead ? `Compared with “${lead.text}”, the group's main keyword, by their words.` : undefined,
              value: (m) => (m.isLead ? null : (m.similarity ?? null)),
              missing: "Not compared",
              render: (m) => (
                <span title={`Similarity ${m.similarity?.toFixed(2)} of 1`}>
                  {similarityWords(m.similarity)}
                  {m.assigned === "manual" && <span className="block text-xs text-ink-muted">Placed by hand</span>}
                </span>
              ),
            },
            { key: "intent", label: "Intent", help: METRIC_HELP.intent.text, from: "sm", value: (m) => m.intent ?? "", render: (m) => <IntentBadge intent={m.intent} /> },
          ]}
        />
        {!locked && (
          <div className="flex flex-wrap items-center gap-3">
            <Button
              size="sm"
              disabled={chosen.size === 0 || members.isPending}
              onClick={() => {
                const count = chosen.size;
                members.mutate(
                  { path: `${own}/members`, body: { remove: [...chosen] } },
                  {
                    onSuccess: () => {
                      setChosen(new Set());
                      setDone(`${formatCount(count, "keywords")} taken out of the group.`);
                    },
                  },
                );
              }}
            >
              {chosen.size === 0 ? "Take keywords out" : `Take ${formatNumber(chosen.size)} out of the group`}
            </Button>
            {chosen.size === 0 && !done && <span className="text-ink-muted">Tick the ones that do not belong here.</span>}
          </div>
        )}
        <ActionResult error={members.error} success={done} />
      </section>
      {!locked && <ChangeGroup data={data} onClose={onClose} onOpen={onOpen} />}
      <Details summary="History and method">
        <div className="space-y-3">
          <ChangeLog items={data.history} />
          <p className="text-xs text-ink-muted">
            Keywords had to be at least {data.threshold} alike to be put together, on a scale from 0 to 1. Method {data.algorithm}.
          </p>
        </div>
      </Details>
    </div>
  );
}

/** Everything a person can change about a group. */
function ChangeGroup({ data, onClose, onOpen }: { data: ClusterDetail; onClose: () => void; onOpen: (id: string) => void }) {
  const path = useProjectPath();
  const update = useSearchAction();
  const add = useSearchAction();
  const merge = useSearchAction();
  const remove = useSearchAction();
  const topics = useProjectQuery<TopicTree>("/topics");
  const others = useProjectQuery<ClusterList>("/clusters?sort=name&limit=200");
  const [name, setName] = useState(data.name);
  const [into, setInto] = useState("");
  const [find, setFind] = useState("");
  const [done, setDone] = useState<string | null>(null);
  const found = useProjectQuery<Page<KeywordRow>>(find ? `/keywords${query({ q: find, limit: 20 })}` : null);
  const own = path(`/clusters/${data.id}`);
  const change = (body: Record<string, unknown>, words: string) => {
    setDone(null);
    update.mutate({ path: own, body }, { onSuccess: () => setDone(words) });
  };
  const topicChoices = (topics.data?.items ?? []).flatMap((t) => [{ value: t.id, label: t.name }, ...t.subtopics.map((s) => ({ value: s.id, label: `${t.name} › ${s.name}` }))]);
  const otherGroups = (others.data?.items ?? []).filter((g) => g.id !== data.id);
  const candidates = exactFirst(found.data?.items ?? [], find).filter((k) => !data.members.some((m) => m.keywordId === k.id));
  return (
    <section className="space-y-4 rounded-md border border-line p-4">
      <h3 className="font-medium text-ink">Change this group</h3>
      <form
        className="flex flex-wrap items-end gap-2"
        aria-label="Change its name"
        onSubmit={(event) => {
          event.preventDefault();
          change({ name: name.trim() }, "The group has its new name.");
        }}
      >
        <Field label="Name" className="min-w-48 flex-1">
          <TextInput value={name} onChange={setName} maxLength={300} />
        </Field>
        <Button type="submit" disabled={!name.trim() || name.trim() === data.name || update.isPending}>Rename</Button>
      </form>
      <Field label="Topic">
        <Choice
          value={data.topic?.id ?? ""}
          empty="No topic"
          options={topicChoices}
          disabled={update.isPending}
          onChange={(topicId) => change(topicId ? { topicId } : { clearTopic: true }, topicId ? "The group is in its new topic." : "The group is in no topic now.")}
        />
      </Field>
      <Check label="Keep this group as it is when I group again" checked={data.locked} disabled={update.isPending} onChange={(on) => change({ locked: on }, on ? "The group will be kept as it is." : "The group is made anew the next time you group.")} />
      <ActionResult error={update.error} success={done} />
      <Details summary="Add keywords to it">
        <div className="space-y-2">
          <SearchBox label="Find keywords in your project" value={find} onSearch={setFind} />
          {find && (
            <SearchView part query={found} label="your keywords">
              {({ items, total }) =>
                candidates.length === 0 ? (
                  <p className="text-ink-soft">No other keyword contains “{find}”.</p>
                ) : (
                  <>
                    {(total ?? 0) > items.length && (
                      <p className="mb-1.5 text-xs text-ink-muted">
                        The first {formatNumber(items.length)} of {formatNumber(total ?? 0)} matching keywords. Type more to narrow them down.
                      </p>
                    )}
                    <ul className="max-h-60 divide-y divide-line overflow-y-auto rounded-md border border-line">
                      {candidates.map((k) => (
                        <li key={k.id} className="flex items-center justify-between gap-2 px-3 py-1.5">
                          <span className="min-w-0 wrap-anywhere">
                            {k.text}
                            <span className="block text-xs text-ink-muted">{k.cluster ? `Now in “${k.cluster.name}”` : "In no group"}</span>
                          </span>
                          <Button size="sm" aria-label={`Add ${k.text}`} disabled={add.isPending} onClick={() => add.mutate({ path: `${own}/members`, body: { add: [k.id] } })}>
                            Add
                          </Button>
                        </li>
                      ))}
                    </ul>
                  </>
                )
              }
            </SearchView>
          )}
          <ActionResult error={add.error} />
        </div>
      </Details>
      {otherGroups.length > 0 && (
        <Details summary="Merge it into another group">
          <form
            className="space-y-2"
            aria-label="Merge it into another group"
            onSubmit={(event) => {
              event.preventDefault();
              merge.mutate({ path: `${own}/merge`, body: { intoClusterId: into }, deletes: own }, { onSuccess: () => onOpen(into) });
            }}
          >
            <Field label="The group that takes its keywords">
              <Choice value={into} onChange={setInto} empty="Choose a group" options={otherGroups.map((g) => ({ value: g.id, label: `${g.name} (${g.size})` }))} />
            </Field>
            <Button type="submit" size="sm" disabled={!into || merge.isPending}>Merge them</Button>
            <ActionResult error={merge.error} />
          </form>
        </Details>
      )}
      <Details summary="Dissolve it">
        <div className="space-y-2">
          <p className="text-ink-soft">The group goes. Its keywords stay in your project, in no group.</p>
          <Button size="sm" className={DANGER} disabled={remove.isPending} onClick={() => remove.mutate({ path: own, method: "DELETE", deletes: own }, { onSuccess: onClose })}>
            Dissolve the group
          </Button>
          <ActionResult error={remove.error} />
        </div>
      </Details>
    </section>
  );
}
