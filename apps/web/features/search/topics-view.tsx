"use client";

import { Plus, Search } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Drawer } from "@/components/ui/overlay";
import { ActionResult, TextLink } from "@/features/website/ui";
import { formatCount, formatDate, formatNumber } from "@/lib/format";
import { measuredKeywordsText, noTopicsText, type ClusterList, type Topic, type TopicDetail, type TopicTree } from "@/lib/search";
import { cn } from "@/lib/utils";
import { DataRows, type DataColumn } from "./data-table";
import { SearchFrame } from "./frame";
import { GroupKeywords, GroupingState, useGroupingRuns } from "./grouping";
import { useAddress, useProject, useProjectPath, useProjectQuery, useSearchAction, useSteady } from "./hooks";
import { ChangeLog, Check, Choice, Coverage, Details, EmptyNote, Fact, Facts, Field, Figure, SearchView, TextInput, Welcome } from "./ui";

export function TopicsView() {
  const address = useAddress();
  const [adding, setAdding] = useState(false);
  const [archived, setArchived] = useState(false);
  const tree = useSteady(useProjectQuery<TopicTree>(archived ? "/topics?includeArchived=true" : "/topics"));
  const open = address.get("topic");
  const show = (id: string | null) => address.set({ topic: id });
  // Grouped, yet without a topic: the page itself then offers this button.
  const addable = tree.data !== undefined && (tree.data.runId === null || tree.data.items.length > 0);
  return (
    <SearchFrame
      title="Topics"
      description="Your keyword groups, sorted by subject. See what your keywords cover, and where a page is still missing."
      actions={
        addable ? (
          <Button onClick={() => setAdding(true)}>
            <Plus aria-hidden /> Add a topic
          </Button>
        ) : undefined
      }
    >
      <SearchView query={tree} label="your topics">
        {(data) => (
          <>
            {data.items.length === 0 ? <NoTopics data={data} onAdd={() => setAdding(true)} /> : <TopicTable data={data} onOpen={show} />}
            {data.runId !== null && <Archived topics={data.archived} loading={tree.stale} showing={archived} onShow={setArchived} />}
          </>
        )}
      </SearchView>
      <Drawer open={adding} onOpenChange={setAdding} title="Add a topic" description="A subject of your own. ZoiQuest keeps it when you group your keywords again.">
        <NewTopic
          mains={tree.data?.items ?? []}
          onDone={(topic) => {
            setAdding(false);
            show(topic.id);
          }}
        />
      </Drawer>
      {open && <TopicDrawer id={open} onClose={() => show(null)} onOpen={show} />}
    </SearchFrame>
  );
}

/** Topics come from the keyword groups, so grouping can start right here. */
function NoTopics({ data, onAdd }: { data: TopicTree; onAdd: () => void }) {
  const { project } = useProject();
  const runs = useGroupingRuns();
  if (data.runId !== null) {
    return (
      <Card>
        <EmptyNote line={false} title="There are no topics" actions={<Button variant="primary" onClick={onAdd}>Add a topic</Button>}>
          {noTopicsText(data.clustersWithoutTopic ?? 0)}
        </EmptyNote>
      </Card>
    );
  }
  const enough = (project?.keywordCount ?? 0) >= 2;
  return (
    <>
      {runs.data && <GroupingState {...runs.data} />}
      <Welcome
        title={enough ? "See which subjects you cover" : "Add keywords first"}
        text={enough ? "ZoiQuest puts similar keywords in groups, and groups about the same subject in a topic. Both are made in one go." : "Topics are made from your keywords. Add the ones that matter to you, then come back."}
        actions={
          enough ? (
            <GroupKeywords active={runs.data?.active ?? null} />
          ) : (
            <Button asChild variant="primary">
              <Link href="/search/discover">
                <Search aria-hidden /> Find keywords
              </Link>
            </Button>
          )
        }
        parts={[
          { title: "Main topics", text: "The large subjects your keywords are about." },
          { title: "Subtopics", text: "Narrower subjects within a main topic." },
          { title: "Coverage", text: "How many of a topic's keywords have a page of your website." },
          { title: "Your own", text: "Rename topics, move groups between them or add your own." },
        ]}
      />
    </>
  );
}

// The topics ---------------------------------------------------------------------------------------

interface Row {
  topic: Topic;
  sub: boolean;
}

function TopicTable({ data, onOpen }: { data: TopicTree; onOpen: (id: string) => void }) {
  const rows: Row[] = data.items.flatMap((main) => [{ topic: main, sub: false }, ...main.subtopics.map((topic) => ({ topic, sub: true }))]);
  const measured = data.measuredPeriod !== null;
  const columns: DataColumn<Row>[] = [
    {
      key: "name",
      label: "Topic",
      value: ({ topic }) => topic.name,
      render: ({ topic, sub }) => (
        <span className={cn("block", sub && "ms-5 font-normal")}>
          <button type="button" onClick={() => onOpen(topic.id)} className="min-h-6 text-start text-cobalt-deep underline decoration-cobalt-deep/40 underline-offset-4 wrap-anywhere hover:decoration-current">
            {topic.name}
          </button>
          {sub && <span className="sr-only"> (subtopic)</span>}
          <Marks topic={topic} className="ms-2" />
        </span>
      ),
    },
    { key: "keywords", label: "Keywords", numeric: true, value: ({ topic }) => topic.keywords },
    {
      key: "mapped",
      label: "With a page",
      help: "How many of its keywords have a page of your website chosen for them.",
      numeric: true,
      value: ({ topic }) => topic.mappedKeywords,
      render: ({ topic }) => (topic.keywords === 0 ? <span className="text-ink-muted">No keywords</span> : <Coverage part={topic.mappedKeywords} whole={topic.keywords} />),
    },
    { key: "clusters", label: "Groups", help: "The keyword groups in it.", numeric: true, from: "sm", value: ({ topic }) => topic.clusters },
    ...(measured
      ? [
          {
            key: "measured",
            label: "Seen in search",
            help: "How many of its keywords your website was shown for in Google, as Search Console measured it.",
            numeric: true,
            from: "md" as const,
            missing: "Not measured",
            value: ({ topic }: Row) => topic.measuredKeywords,
          },
        ]
      : []),
  ];
  const loose = data.clustersWithoutTopic ?? 0;
  return (
    <Card>
      <CardHeader title="Your topics" description={`${formatCount(data.items.length, "main topics")}. The figures of a main topic include its subtopics.`} />
      <DataRows title="Topics" columns={columns} rows={rows} rowKey={({ topic }) => topic.id} />
      <div className="space-y-1 border-t border-line px-5 py-3 text-xs text-ink-muted">
        {loose > 0 && (
          <p>
            {formatCount(loose, "groups")} {loose === 1 ? "is" : "are"} in no topic. Open a topic to add {loose === 1 ? "it" : "them"}.
          </p>
        )}
        <p>Topics show how your keywords belong together, by their words. They do not say how many people search, or what your website covers.</p>
        <p>
          {measuredKeywordsText(data)}{" "}
          {!data.measuredAvailable && <TextLink href="/search/settings?tab=search-console" inline>Connect Search Console</TextLink>}
        </p>
      </div>
    </Card>
  );
}

/** What sets a topic apart from one ZoiQuest makes anew each time. */
function Marks({ topic, className }: { topic: Topic; className?: string }) {
  const marks = [topic.origin === "manual" && "Added by you", topic.locked && topic.origin === "generated" && "Kept as it is"].filter(Boolean);
  if (marks.length === 0) return null;
  return <span className={cn("inline-flex flex-wrap gap-1 align-middle", className)}>{marks.map((mark) => <Badge key={String(mark)}>{mark}</Badge>)}</span>;
}

function NewTopic({ mains, onDone }: { mains: Topic[]; onDone: (topic: TopicDetail) => void }) {
  const path = useProjectPath();
  const create = useSearchAction<TopicDetail>();
  const [name, setName] = useState("");
  const [parent, setParent] = useState("");
  return (
    <form
      className="space-y-4"
      aria-label="New topic"
      onSubmit={(event) => {
        event.preventDefault();
        create.mutate({ path: path("/topics"), body: { name: name.trim(), parentId: parent || null } }, { onSuccess: onDone });
      }}
    >
      <Field label="Name">
        <TextInput value={name} onChange={setName} maxLength={120} required placeholder="Running gear" autoComplete="off" />
      </Field>
      <Field label="Part of (optional)" hint="A topic inside a main topic is a subtopic.">
        <Choice value={parent} onChange={setParent} empty="Nothing: it is a main topic" options={mains.map((t) => ({ value: t.id, label: t.name }))} />
      </Field>
      <ActionResult error={create.error} />
      <Button type="submit" variant="primary" disabled={!name.trim() || create.isPending}>{create.isPending ? "Adding…" : "Add the topic"}</Button>
      <p className="text-[0.8125rem] text-ink-muted">You choose its keyword groups next.</p>
    </form>
  );
}

function Archived({ topics, loading, showing, onShow }: { topics: Topic[]; loading: boolean; showing: boolean; onShow: (on: boolean) => void }) {
  const path = useProjectPath();
  const restore = useSearchAction();
  return (
    <Card>
      <CardHeader title="Archived topics" description="Topics you put away, and earlier ones that were replaced when you grouped again.">
        <Button size="sm" aria-expanded={showing} onClick={() => onShow(!showing)}>{showing ? "Hide them" : "Show them"}</Button>
      </CardHeader>
      {showing && !loading && (
        <div className="border-t border-line text-[0.8125rem]">
          {topics.length === 0 ? (
            <p className="px-5 py-5 text-ink-soft">There are none.</p>
          ) : (
            <ul className="max-h-80 divide-y divide-line overflow-y-auto">
              {topics.map((t) => (
                <li key={t.id} className="flex items-center justify-between gap-3 px-5 py-2">
                  <span className="min-w-0 wrap-anywhere">
                    {t.name}
                    {t.archivedAt && <span className="block text-xs text-ink-muted">Archived {formatDate(t.archivedAt)}</span>}
                  </span>
                  <Button size="sm" aria-label={`Restore ${t.name}`} disabled={restore.isPending} onClick={() => restore.mutate({ path: path(`/topics/${t.id}`), body: { archived: false } })}>
                    Restore
                  </Button>
                </li>
              ))}
            </ul>
          )}
          {restore.error && <div className="px-5 py-3"><ActionResult error={restore.error} /></div>}
        </div>
      )}
    </Card>
  );
}

// One topic ----------------------------------------------------------------------------------------

function TopicDrawer({ id, onClose, onOpen }: { id: string; onClose: () => void; onOpen: (id: string) => void }) {
  const detail = useProjectQuery<TopicDetail>(`/topics/${id}`);
  const data = detail.data;
  return (
    <Drawer
      open
      onOpenChange={(open) => !open && onClose()}
      title={data?.name ?? "Topic"}
      description={data && (data.parent ? `Subtopic of “${data.parent.name}”` : "Main topic")}
      className="max-w-2xl"
    >
      <SearchView query={detail} label="the topic" missing={(e) => (e.status === 404 ? { title: "Topic not found", reason: "It is not in the project shown." } : null)}>
        {(topic) => <TopicBody key={topic.id} data={topic} onOpen={onOpen} />}
      </SearchView>
    </Drawer>
  );
}

const linkButton = "min-h-6 text-start text-cobalt-deep underline decoration-cobalt-deep/40 underline-offset-4 wrap-anywhere hover:decoration-current";

/** How many words two topics' keywords share, from an overlap of 0 to 1. */
const overlapWords = (overlap: number) => (overlap >= 0.5 ? "Most words in common" : overlap >= 0.25 ? "Many words in common" : "Some words in common");

function TopicBody({ data, onOpen }: { data: TopicDetail; onOpen: (id: string) => void }) {
  const archived = data.archivedAt !== null;
  return (
    <div className="space-y-5 text-[0.8125rem]">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1.5">
          <Facts>
            <Fact label="Keywords">{formatNumber(data.keywords)}</Fact>
            <Fact label="With a page">{data.keywords === 0 ? "No keywords yet" : data.mappedKeywords === 0 ? "None yet" : `${formatNumber(data.mappedKeywords)} of ${formatNumber(data.keywords)}`}</Fact>
            <Fact label="Seen in search"><Figure value={data.measuredKeywords} missing="Not measured" /></Fact>
          </Facts>
          <p><Marks topic={data} /> {archived && <Badge tone="caution">Archived</Badge>}</p>
        </div>
        {data.keywords > 0 && (
          <Button asChild size="sm">
            <Link href={`/search/keywords?topicId=${data.id}`}>See its keywords</Link>
          </Button>
        )}
      </div>

      {data.subtopics.length > 0 && (
        <section>
          <h3 className="mb-1.5 font-medium text-ink">Subtopics</h3>
          <ul className="divide-y divide-line rounded-md border border-line">
            {data.subtopics.map((s) => (
              <li key={s.id} className="flex items-center justify-between gap-3 px-3 py-1.5">
                <button type="button" className={linkButton} onClick={() => onOpen(s.id)}>{s.name}</button>
                <span className="shrink-0 text-ink-muted tabular-nums">{formatCount(s.keywords, "keywords")}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section>
        <h3 className="mb-1.5 font-medium text-ink">Keyword groups in it</h3>
        {data.clusterList.length === 0 ? (
          <p className="text-ink-soft">None yet. Add some below.</p>
        ) : (
          <ul className="divide-y divide-line rounded-md border border-line">
            {data.clusterList.map((c) => (
              <li key={c.id} className="flex items-center justify-between gap-3 px-3 py-1.5">
                <TextLink href={`/search/clusters?cluster=${c.id}`}>{c.name}</TextLink>
                <span className="shrink-0 text-end text-ink-muted tabular-nums">
                  {formatCount(c.size, "keywords")}
                  {c.topicId !== data.id && <span className="block text-xs">in a subtopic</span>}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <ChangeTopic data={data} archived={archived} />

      {(data.related.length > 0 || data.topTerms.length > 0) && (
        <section className="grid gap-5 sm:grid-cols-2">
          {data.related.length > 0 && (
            <div>
              <h3 className="mb-1.5 font-medium text-ink">Related topics</h3>
              <ul className="space-y-1">
                {data.related.map((r) => (
                  <li key={r.id}>
                    <button type="button" className={linkButton} onClick={() => onOpen(r.id)}>{r.name}</button>
                    <span className="block text-xs text-ink-muted" title={`Overlap ${r.overlap.toFixed(2)} of 1`}>{overlapWords(r.overlap)}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {data.topTerms.length > 0 && (
            <div>
              <h3 className="mb-1.5 font-medium text-ink">Words its keywords share most</h3>
              <p className="flex flex-wrap gap-1.5">
                {data.topTerms.map((t) => (
                  <Badge key={t.term}>
                    {t.term} <span className="tabular-nums text-ink-soft">{formatNumber(t.keywords)}</span>
                  </Badge>
                ))}
              </p>
            </div>
          )}
        </section>
      )}
      <Details summary="History">
        <ChangeLog items={data.history} />
      </Details>
    </div>
  );
}

function ChangeTopic({ data, archived }: { data: TopicDetail; archived: boolean }) {
  const path = useProjectPath();
  const update = useSearchAction();
  const assign = useSearchAction();
  const tree = useProjectQuery<TopicTree>("/topics");
  const groups = useProjectQuery<ClusterList>("/clusters?sort=name&limit=200");
  const [name, setName] = useState(data.name);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [done, setDone] = useState<string | null>(null);
  const own = path(`/topics/${data.id}`);
  const mains = (tree.data?.items ?? []).filter((t) => t.id !== data.id);
  const free = (groups.data?.items ?? []).filter((g) => !data.clusterList.some((m) => m.id === g.id));
  const change = (body: Record<string, unknown>, words: string) => {
    setDone(null);
    update.mutate({ path: own, body }, { onSuccess: () => setDone(words) });
  };
  const add = () => {
    const count = chosen.size;
    setDone(null);
    assign.mutate(
      { path: `${own}/clusters`, body: { clusterIds: [...chosen] } },
      {
        onSuccess: () => {
          setChosen(new Set());
          setDone(`${formatCount(count, "groups")} added to the topic.`);
        },
      },
    );
  };
  return (
    <section className="space-y-4 rounded-md border border-line p-4">
      <h3 className="font-medium text-ink">Change this topic</h3>
      {!archived && free.length > 0 && (
        <Details summary="Add keyword groups to it" open={data.clusterList.length === 0}>
          <div className="space-y-2.5">
            <ul className="max-h-60 space-y-1 overflow-y-auto">
              {free.map((g) => (
                <li key={g.id}>
                  <Check
                    label={
                      <span className="wrap-anywhere">
                        {g.name}{" "}
                        <span className="text-ink-muted">
                          ({formatNumber(g.size)}
                          {g.topic ? `, now in “${g.topic.name}”` : ""})
                        </span>
                      </span>
                    }
                    checked={chosen.has(g.id)}
                    onChange={(on) =>
                      setChosen((current) => {
                        const next = new Set(current);
                        if (on) next.add(g.id);
                        else next.delete(g.id);
                        return next;
                      })
                    }
                  />
                </li>
              ))}
            </ul>
            <Button size="sm" variant="primary" disabled={chosen.size === 0 || assign.isPending} onClick={add}>
              {chosen.size === 0 ? "Add groups" : `Add ${formatCount(chosen.size, "groups")}`}
            </Button>
          </div>
        </Details>
      )}
      <form
        className="flex flex-wrap items-end gap-2"
        aria-label="Change its name"
        onSubmit={(event) => {
          event.preventDefault();
          change({ name: name.trim() }, "The topic has its new name.");
        }}
      >
        <Field label="Name" className="min-w-48 flex-1">
          <TextInput value={name} onChange={setName} maxLength={120} />
        </Field>
        <Button type="submit" disabled={!name.trim() || name.trim() === data.name || update.isPending}>Rename</Button>
      </form>
      {!archived &&
        (data.subtopics.length === 0 ? (
          <Field label="Part of">
            <Choice
              value={data.parentId ?? ""}
              empty="Nothing: it is a main topic"
              options={mains.map((t) => ({ value: t.id, label: t.name }))}
              disabled={update.isPending}
              onChange={(parentId) => change(parentId ? { parentId } : { clearParent: true }, parentId ? "It is a subtopic now." : "It is a main topic now.")}
            />
          </Field>
        ) : (
          <p className="text-xs text-ink-muted">It has subtopics, so it stays a main topic: topics go two levels deep.</p>
        ))}
      {data.origin === "generated" && !archived && (
        <Check label="Keep this topic as it is when I group again" checked={data.locked} disabled={update.isPending} onChange={(on) => change({ locked: on }, on ? "The topic will be kept as it is." : "The topic may be replaced the next time you group.")} />
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" disabled={update.isPending} onClick={() => change({ archived: !archived }, archived ? "The topic is back." : "The topic is archived. You can restore it at any time.")}>
          {archived ? "Restore this topic" : "Archive this topic"}
        </Button>
        {!archived && <span className="text-ink-muted">Its groups and keywords stay.</span>}
      </div>
      <ActionResult error={update.error ?? assign.error} success={done} />
    </section>
  );
}
