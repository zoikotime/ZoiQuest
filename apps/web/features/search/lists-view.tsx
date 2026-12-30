"use client";

import { ListPlus, Plus, Search } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Drawer } from "@/components/ui/overlay";
import { ActionResult, CursorPager, TextLink, useCursor } from "@/features/website/ui";
import { formatCount, formatDate, formatDateTime, formatNumber } from "@/lib/format";
import { METRIC_HELP, anyClassified, metricText, type KeywordList, type KeywordListDetail, type KeywordPage, type KeywordRow } from "@/lib/search";
import { cn } from "@/lib/utils";
import { query } from "@/lib/website";
import { DataRows, DataTable, type DataColumn } from "./data-table";
import { EnterKeywordsForm } from "./discover-view";
import { ExportMenu } from "./export-menu";
import { SearchFrame } from "./frame";
import { useAddress, useExport, useProjectPath, useProjectQuery, useSearchAction, useSteady } from "./hooks";
import { IntentBar } from "./segmented-bar";
import { BackLink, ChangeLog, ConfirmByName, Details, EmptyNote, Field, IntentBadge, SearchView, TextInput, Welcome } from "./ui";

/** The project's lists, or the one its address names. */
export function ListsView() {
  const address = useAddress();
  const [deleted, setDeleted] = useState<string | null>(null);
  const id = address.get("list");
  if (!id) return <AllLists deleted={deleted} />;
  return (
    <ListPage
      key={id}
      id={id}
      onDeleted={(name) => {
        setDeleted(name);
        address.set({ list: null });
      }}
    />
  );
}

// Every list ---------------------------------------------------------------------------------------

const COLUMNS: DataColumn<KeywordList>[] = [
  {
    key: "name",
    label: "List",
    value: (l) => l.name,
    render: (l) => (
      <>
        <TextLink href={`/search/lists?list=${l.id}`}>{l.name}</TextLink>
        {l.description && <span className="block text-xs font-normal text-ink-muted">{l.description}</span>}
      </>
    ),
  },
  { key: "keywords", label: "Keywords", numeric: true, value: (l) => l.keywordCount },
  { key: "created", label: "Made", numeric: true, from: "sm", value: (l) => l.createdAt, render: (l) => formatDate(l.createdAt) },
];

function AllLists({ deleted }: { deleted: string | null }) {
  const lists = useProjectQuery<{ items: KeywordList[] }>("/lists");
  const [creating, setCreating] = useState(false);
  const add = (
    <Button variant="primary" onClick={() => setCreating(true)}>
      <Plus aria-hidden /> New list
    </Button>
  );
  return (
    <SearchFrame
      title="Keyword lists"
      description="Keep keywords together, for example for one page, a campaign or a colleague. A keyword can be in several lists."
      // Without lists the page itself starts with this button.
      actions={lists.data?.items.length ? add : undefined}
    >
      {deleted && <ActionResult error={null} success={`The list “${deleted}” is deleted. Its keywords are still in the project.`} />}
      <SearchView query={lists} label="your lists">
        {(data) =>
          data.items.length === 0 ? (
            <Welcome
              title="You have no lists yet"
              text="A list is a named set of your keywords. Make one, put keywords in it, and work with just those."
              actions={add}
              parts={[
                { title: "For one page", text: "The keywords a page should be found for, all in one place." },
                { title: "For a campaign", text: "Only the keywords that matter for a season or a launch." },
                { title: "For a colleague", text: "Hand over a list as an Excel or CSV file." },
                { title: "For later", text: "Good ideas you do not want to lose." },
              ]}
            />
          ) : (
            <DataTable
              title="Your lists"
              description="Open a list to see its keywords, add more or save it as a file."
              columns={COLUMNS}
              rows={data.items}
              rowKey={(l) => l.id}
              searchable={data.items.length > 10}
            />
          )
        }
      </SearchView>
      <Drawer open={creating} onOpenChange={setCreating} title="New list" description="Give it a name now. You choose its keywords next.">
        <NewList />
      </Drawer>
    </SearchFrame>
  );
}

function NewList() {
  const path = useProjectPath();
  const router = useRouter();
  const create = useSearchAction<KeywordList>();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  return (
    <form
      className="space-y-4"
      aria-label="New list"
      onSubmit={(event) => {
        event.preventDefault();
        create.mutate(
          { path: path("/lists"), body: { name: name.trim(), description: description.trim() || null } },
          { onSuccess: (list) => router.push(`/search/lists?list=${list.id}`) },
        );
      }}
    >
      <Field label="Name">
        <TextInput required maxLength={120} value={name} onChange={setName} placeholder="Shoes page" autoComplete="off" />
      </Field>
      <Field label="What it is for (optional)">
        <TextInput maxLength={500} value={description} onChange={setDescription} />
      </Field>
      <ActionResult error={create.error} />
      <Button type="submit" variant="primary" disabled={!name.trim() || create.isPending}>
        {create.isPending ? "Making the list…" : "Make the list"}
      </Button>
    </form>
  );
}

// One list -----------------------------------------------------------------------------------------

function ListPage({ id, onDeleted }: { id: string; onDeleted: (name: string) => void }) {
  const detail = useProjectQuery<KeywordListDetail>(`/lists/${id}`);
  const exports = useExport();
  const [adding, setAdding] = useState(false);
  const list = detail.data;
  return (
    <SearchFrame
      title={list?.name ?? "Keyword list"}
      description={list?.description ?? undefined}
      actions={
        list && (
          <>
            {list.keywordCount > 0 && (
              <ExportMenu pending={exports.pending !== null} onSave={(format) => exports.save("keywords", format, { listId: id }, { name: list.name, kind: "list" })} />
            )}
            <Button variant="primary" onClick={() => setAdding(true)}>
              <Plus aria-hidden /> Add keywords
            </Button>
          </>
        )
      }
    >
      <BackLink href="/search/lists">All lists</BackLink>
      <ActionResult error={exports.error} />
      <SearchView query={detail} label="the list" missing={(e) => (e.status === 404 ? { title: "List not found", reason: "It is not in the project shown, or it was deleted." } : null)}>
        {(data) => (
          <div className="grid items-start gap-5 xl:grid-cols-3">
            <ListKeywords list={data} onAdd={() => setAdding(true)} />
            <div className="space-y-5">
              {data.keywordCount > 0 && (
                <Card>
                  <CardHeader title="What its searchers want" />
                  <div className="px-5 pb-5">
                    {anyClassified(data.intents) ? (
                      <IntentBar counts={data.intents} />
                    ) : (
                      <p className="text-[0.8125rem] text-ink-soft">
                        Their search intent is not classified yet. <TextLink href="/search/intent" inline>Classify it</TextLink>
                      </p>
                    )}
                  </div>
                </Card>
              )}
              <Manage data={data} onDeleted={() => onDeleted(data.name)} />
            </div>
          </div>
        )}
      </SearchView>
      {list && (
        <Drawer open={adding} onOpenChange={setAdding} title={`Add keywords to “${list.name}”`} description="Ones you already have are only put on the list, never saved twice.">
          <div className="space-y-5">
            <EnterKeywordsForm listId={id} />
            <p className="border-t border-line pt-4 text-[0.8125rem] text-ink-soft">
              Or <TextLink href="/search/keywords" inline>pick from your keywords</TextLink>: tick them there and choose “Add to a list”.
            </p>
          </div>
        </Drawer>
      )}
    </SearchFrame>
  );
}

function ListKeywords({ list, onAdd }: { list: KeywordListDetail; onAdd: () => void }) {
  const path = useProjectPath();
  const cursor = useCursor();
  const page = useSteady(useProjectQuery<KeywordPage>(`/keywords${query({ listId: list.id, limit: 25, cursor: cursor.cursor })}`));
  const take = useSearchAction<{ changed: number }>();
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  if (list.keywordCount === 0) {
    return (
      <Card className="xl:col-span-2">
        <EmptyNote
          line={false}
          title="This list is empty"
          actions={
            <>
              <Button variant="primary" onClick={onAdd}>
                <Plus aria-hidden /> Type or paste keywords
              </Button>
              <Button asChild>
                <Link href="/search/keywords">
                  <ListPlus aria-hidden /> Pick from your keywords
                </Link>
              </Button>
              <Button asChild>
                <Link href="/search/discover">
                  <Search aria-hidden /> Find new ones
                </Link>
              </Button>
            </>
          }
        >
          Put keywords in it to see them here.
        </EmptyNote>
      </Card>
    );
  }
  const remove = () =>
    take.mutate(
      { path: path("/keywords/bulk"), body: { action: "remove_from_list", keywordIds: [...chosen], listId: list.id } },
      {
        onSuccess: () => {
          setChosen(new Set());
          cursor.reset();
        },
      },
    );
  return (
    <Card className="xl:col-span-2">
      <CardHeader title={formatCount(list.keywordCount, "keywords")} description="Tick keywords to take them off the list. They stay in your project.">
        <Button asChild size="sm">
          <Link href={`/search/keywords?listId=${list.id}`}>Filter and sort them</Link>
        </Button>
      </CardHeader>
      <SearchView part query={page} label="its keywords">
        {(data) => (
          <div aria-busy={page.stale} className={cn("transition-opacity", page.stale && "opacity-60")}>
            <DataRows
              title="Keywords of the list"
              columns={columnsFor(data)}
              rows={data.items}
              rowKey={(k) => k.id}
              select={{
                allLabel: "Choose every keyword shown",
                label: (k) => `Choose ${k.text}`,
                chosen: (k) => chosen.has(k.id),
                onChange: (rows, on) => {
                  take.reset();
                  setChosen((current) => {
                    const next = new Set(current);
                    for (const k of rows) {
                      if (on) next.add(k.id);
                      else next.delete(k.id);
                    }
                    return next;
                  });
                },
              }}
            />
            {(chosen.size > 0 || take.error || take.data) && (
              <div className="flex flex-wrap items-center gap-3 border-t border-line px-5 py-3 text-[0.8125rem]">
                {chosen.size > 0 && (
                  <Button size="sm" disabled={take.isPending} onClick={remove}>
                    Take {formatNumber(chosen.size)} off the list
                  </Button>
                )}
                <ActionResult error={take.error} success={take.data ? `${formatCount(take.data.changed, "keywords")} taken off the list.` : null} />
              </div>
            )}
            <CursorPager
              label="Keywords of the list"
              page={cursor.page}
              nextCursor={data.nextCursor}
              onNext={cursor.next}
              onPrevious={cursor.previous}
              total={data.total}
              shown={data.items.length}
            />
          </div>
        )}
      </SearchView>
    </Card>
  );
}

function columnsFor(data: KeywordPage): DataColumn<KeywordRow>[] {
  return [
    { key: "text", label: "Keyword", value: (k) => k.text, render: (k) => <TextLink href={`/search/keywords/${k.id}`}>{k.text}</TextLink> },
    { key: "intent", label: "Intent", help: METRIC_HELP.intent.text, value: (k) => k.intent ?? "", render: (k) => <IntentBadge intent={k.intent} method={k.intentMethod} /> },
    ...(data.metricsAvailable.includes("search_volume")
      ? [
          {
            key: "volume",
            label: METRIC_HELP.search_volume.label,
            help: `${METRIC_HELP.search_volume.text} As your files state it.`,
            numeric: true,
            from: "sm" as const,
            value: (k: KeywordRow) => metricText(k.metrics.search_volume),
          },
        ]
      : []),
  ];
}

/** Its name, its history and its end: rarely needed, so one click away. */
function Manage({ data, onDeleted }: { data: KeywordListDetail; onDeleted: () => void }) {
  const path = useProjectPath();
  const update = useSearchAction<KeywordList>();
  const remove = useSearchAction();
  const [name, setName] = useState(data.name);
  const [description, setDescription] = useState(data.description ?? "");
  const own = path(`/lists/${data.id}`);
  const changed = name.trim() !== data.name || description.trim() !== (data.description ?? "");
  return (
    <Card>
      <CardHeader title="About this list" description={`Made ${formatDateTime(data.createdAt)}${data.createdBy ? ` by ${data.createdBy}` : ""}.`} />
      <div className="space-y-3 border-t border-line px-5 py-4">
        <Details summary="Change its name">
          <form
            className="space-y-3"
            aria-label="Change its name"
            onSubmit={(event) => {
              event.preventDefault();
              update.mutate({ path: own, body: { name: name.trim(), description: description.trim() || null } });
            }}
          >
            <Field label="Name">
              <TextInput required maxLength={120} value={name} onChange={setName} />
            </Field>
            <Field label="What it is for">
              <TextInput maxLength={500} value={description} onChange={setDescription} />
            </Field>
            <Button type="submit" size="sm" variant="primary" disabled={!name.trim() || !changed || update.isPending}>
              {update.isPending ? "Saving…" : "Save"}
            </Button>
            <ActionResult error={update.error} success={update.isSuccess && !changed ? "Saved." : null} />
          </form>
        </Details>
        <Details summary="History">
          <ChangeLog items={data.history} />
        </Details>
        <Details summary="Delete this list">
          <div className="space-y-3">
            <p className="text-ink-soft">Only the list goes. Its keywords stay in the project.</p>
            <ConfirmByName
              name={data.name}
              action="Delete the list"
              pending={remove.isPending}
              onConfirm={(typed) => remove.mutate({ path: `${own}/delete`, body: { confirmName: typed }, deletes: own }, { onSuccess: onDeleted })}
            />
            <ActionResult error={remove.error} />
          </div>
        </Details>
      </div>
    </Card>
  );
}
