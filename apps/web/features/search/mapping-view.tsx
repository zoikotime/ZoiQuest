"use client";

import { Plus, Search, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Drawer } from "@/components/ui/overlay";
import { ActionResult, TextLink } from "@/features/website/ui";
import { formatCount, formatDate, formatDateTime, formatNumber } from "@/lib/format";
import { exactFirst, type ClusterDetail, type Conflict, type KeywordDetail, type KeywordPage, type MappedPage, type Mapping, type MappingResult } from "@/lib/search";
import { query } from "@/lib/website";
import { DataRows, OffsetPager, type DataColumn } from "./data-table";
import { ExportMenu } from "./export-menu";
import { SearchFrame } from "./frame";
import { useAddress, useExport, useProject, useProjectPath, useProjectQuery, useSearchAction, useSteady } from "./hooks";
import { Check, Details, EmptyNote, Explain, Field, Folded, Kpi, NotCheckedBadge, Notice, SearchBox, SearchView, TextInput, Welcome } from "./ui";

const PAGE = 25;
/** The API takes this many keywords at once. */
const MOST = 200;
const ENDED: Record<string, string> = { changed: "Changed", removed: "Removed" };

function RoleBadge({ role }: { role: string }) {
  return <Badge tone={role === "primary" ? "info" : "neutral"}>{role === "primary" ? "Main keyword" : "Supporting"}</Badge>;
}

const linkButton = "min-h-6 text-start text-cobalt-deep underline decoration-cobalt-deep/40 underline-offset-4 break-all hover:decoration-current";

export function MappingView() {
  const address = useAddress();
  const [adding, setAdding] = useState<string | null>(null);
  const exports = useExport();
  const all = useProjectQuery<{ total: number }>("/pages?limit=1");
  const [keyword, cluster, page] = [address.get("keyword"), address.get("cluster"), address.get("page")];
  const show = (hash: string | null) => address.set({ page: hash });
  const close = () => {
    setAdding(null);
    address.set({ keyword: null, cluster: null });
  };
  return (
    <SearchFrame
      title="Page mapping"
      description="Choose which page of your website should answer each keyword, so every keyword that matters has one clear home."
      // Before the first page the page itself starts with this button.
      actions={
        all.data && all.data.total > 0 ? (
          <>
            <ExportMenu onSave={(format) => exports.save("mappings", format)} pending={exports.pending !== null} />
            <Button variant="primary" onClick={() => setAdding("")}>
              <Plus aria-hidden /> Map a page
            </Button>
          </>
        ) : undefined
      }
    >
      <ActionResult error={exports.error} />
      <SearchView query={all} label="your pages">
        {(data) =>
          data.total === 0 ? (
            <NoPages onAdd={() => setAdding("")} />
          ) : (
            <>
              <Summary pages={data.total} />
              <Overlaps />
              <Pages onOpen={show} />
              <History />
            </>
          )
        }
      </SearchView>
      <Drawer
        open={adding !== null || Boolean(keyword) || Boolean(cluster)}
        onOpenChange={(open) => !open && close()}
        title="Map a page"
        description="Choose the page and the keywords it should be found for."
        className="max-w-xl"
      >
        <MapForm
          startUrl={adding ?? ""}
          keywordId={keyword}
          clusterId={cluster}
          onOpenPage={(hash) => {
            setAdding(null);
            address.set({ keyword: null, cluster: null, page: hash });
          }}
        />
      </Drawer>
      {page && (
        <PageDrawer
          hash={page}
          onClose={() => show(null)}
          onAdd={(url) => {
            show(null);
            setAdding(url);
          }}
        />
      )}
    </SearchFrame>
  );
}

function NoPages({ onAdd }: { onAdd: () => void }) {
  const { project } = useProject();
  const ready = (project?.keywordCount ?? 0) > 0;
  return (
    <Welcome
      title={ready ? "Give your keywords a home" : "Add keywords first"}
      text={ready ? "Pick a page of your website and the keywords it should be found for. ZoiQuest then shows which keywords still have no page." : "You choose pages for the keywords in your project. Add the ones that matter to you, then come back."}
      actions={
        ready ? (
          <Button variant="primary" onClick={onAdd}>
            <Plus aria-hidden /> Map your first page
          </Button>
        ) : (
          <Button asChild variant="primary">
            <Link href="/search/discover">
              <Search aria-hidden /> Find keywords
            </Link>
          </Button>
        )
      }
      parts={[
        { title: "One main keyword", text: "The search a page should be found for first." },
        { title: "Supporting keywords", text: "Similar searches the same page can answer." },
        { title: "Gaps", text: "Keywords that no page of yours is meant to answer yet." },
        { title: "Overlaps", text: "Keywords you gave to more than one page by accident." },
      ]}
    />
  );
}

function Summary({ pages }: { pages: number }) {
  const without = useProjectQuery<KeywordPage>("/keywords?mapped=false&limit=1");
  const several = useProjectQuery<{ items: Conflict[] }>("/mappings/conflicts");
  const missing = without.error || several.error ? "Could not be read" : "Loading";
  const count = without.data?.total ?? null;
  return (
    <section aria-label="Your pages at a glance" className="grid gap-3 max-sm:min-[22rem]:grid-cols-2 max-sm:min-[22rem]:*:last:col-span-2 sm:grid-cols-3 sm:gap-4">
      <Kpi small label="Pages with keywords" value={formatNumber(pages)} />
      <Kpi
        small
        label="Keywords without a page"
        value={count === null ? null : formatNumber(count)}
        missing={missing}
        href={count ? "/search/keywords?mapped=no" : undefined}
        linkLabel="See them"
      />
      <Kpi
        small
        label="Keywords on several pages"
        help="Each of these is given to more than one page. One page per keyword is usually clearer, for you and for searchers."
        value={several.data ? formatNumber(several.data.items.length) : null}
        missing={missing}
      />
    </section>
  );
}

// The pages ----------------------------------------------------------------------------------------

function Pages({ onOpen }: { onOpen: (hash: string) => void }) {
  const address = useAddress();
  const [offset, setOffset] = useState(0);
  const q = address.get("q") ?? "";
  const pages = useSteady(useProjectQuery<{ items: MappedPage[]; total: number }>(`/pages${query({ q: q || undefined, limit: PAGE, offset })}`));
  const find = (text: string) => {
    address.set({ q: text });
    setOffset(0);
  };
  const columns: DataColumn<MappedPage>[] = [
    {
      key: "url",
      label: "Page",
      value: (p) => p.url,
      render: (p) => (
        <button type="button" onClick={() => onOpen(p.urlHash)} className={linkButton}>
          {p.url}
        </button>
      ),
    },
    {
      key: "main",
      label: "Main keyword",
      help: "The one keyword the page should be found for first.",
      value: (p) => p.primary?.keyword ?? null,
      missing: "Not chosen yet",
      from: "sm",
    },
    { key: "keywords", label: "Keywords", help: "The main keyword and the supporting ones.", numeric: true, value: (p) => p.keywords },
    {
      key: "shared",
      label: "Also on other pages",
      help: "How many of its keywords you gave to another page as well.",
      numeric: true,
      from: "md",
      value: (p) => p.duplicateTargeting,
      render: (p) => (p.duplicateTargeting > 0 ? <Badge tone="caution">{formatNumber(p.duplicateTargeting)}</Badge> : "0"),
    },
    { key: "changed", label: "Last change", from: "lg", value: (p) => p.lastChangedAt, render: (p) => <span className="whitespace-nowrap text-ink-soft">{formatDate(p.lastChangedAt)}</span> },
  ];
  return (
    <Card>
      <CardHeader title="Your pages" description="Open a page to change its keywords. Addresses are as you typed them: ZoiQuest has not visited them.">
        <SearchBox label="Find a page" value={q} onSearch={find} className="w-56" />
      </CardHeader>
      <SearchView part query={pages} label="your pages">
        {(data) =>
          data.items.length === 0 ? (
            <EmptyNote title={`No address contains “${q}”`} actions={<Button size="sm" onClick={() => find("")}>Show every page</Button>} />
          ) : (
            <>
              <DataRows title="Mapped pages" columns={columns} rows={data.items} rowKey={(p) => p.urlHash} className={pages.stale ? "opacity-60" : undefined} />
              <OffsetPager label="Pages" offset={offset} total={data.total} shown={data.items.length} size={PAGE} onChange={setOffset} />
            </>
          )
        }
      </SearchView>
    </Card>
  );
}

/** Keywords given to several pages, where one click takes them off the wrong one. */
function Overlaps() {
  const path = useProjectPath();
  const conflicts = useProjectQuery<{ items: Conflict[] }>("/mappings/conflicts");
  const remove = useSearchAction();
  const [all, setAll] = useState(false);
  const items = conflicts.data?.items ?? [];
  if (items.length === 0) return null;
  const shown = all ? items : items.slice(0, 5);
  return (
    <Card>
      <CardHeader
        title="Keywords on several pages"
        description="Usually one page should answer one keyword. Take each keyword off the pages that are not meant for it. This comes from what you entered: whether the pages compete in Google is not known from it."
      />
      <ul className="divide-y divide-line border-t border-line text-[0.8125rem]">
        {shown.map((c) => (
          <li key={c.keywordId} className="px-5 py-3">
            <p className="flex flex-wrap items-center gap-2 font-medium">
              <TextLink href={`/search/keywords/${c.keywordId}`}>{c.text}</TextLink>
              {c.primaryOnSeveral && <Badge tone="caution">Main keyword on several pages</Badge>}
            </p>
            <ul className="mt-1 space-y-1">
              {c.pages.map((p) => (
                <li key={p.mappingId} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
                  <span className="min-w-0 flex-1 break-all text-ink-soft">
                    {p.url} <RoleBadge role={p.role} />
                  </span>
                  <Button size="sm" disabled={remove.isPending} aria-label={`Take it off: “${c.text}”, ${p.url}`} onClick={() => remove.mutate({ path: path(`/mappings/${p.mappingId}`), method: "DELETE" })}>
                    Take it off
                  </Button>
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
      {(items.length > 5 || remove.error) && (
        <div className="space-y-2 border-t border-line px-5 py-3">
          <ActionResult error={remove.error} />
          {items.length > 5 && <Button size="sm" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${formatNumber(items.length)}`}</Button>}
        </div>
      )}
    </Card>
  );
}

function History() {
  return (
    <Folded title="History" description="Which keywords each page had, and when that changed.">
      <HistoryRows />
    </Folded>
  );
}

function HistoryRows() {
  const [offset, setOffset] = useState(0);
  const history = useSteady(useProjectQuery<{ items: Mapping[]; total: number }>(`/mappings/history${query({ limit: PAGE, offset })}`));
  const columns: DataColumn<Mapping>[] = [
    { key: "keyword", label: "Keyword", value: (m) => m.keyword },
    { key: "url", label: "Page", value: (m) => m.url, render: (m) => <span className="break-all">{m.url}</span> },
    { key: "role", label: "Role", from: "sm", value: (m) => m.role, render: (m) => <RoleBadge role={m.role} /> },
    {
      key: "from",
      label: "Since",
      from: "md",
      value: (m) => m.createdAt,
      render: (m) => (
        <span className="text-ink-soft">
          {formatDateTime(m.createdAt)}
          {m.by && <span className="block text-xs text-ink-muted">{m.by}</span>}
        </span>
      ),
    },
    {
      key: "until",
      label: "Until",
      value: (m) => m.removedAt ?? "now",
      render: (m) => (m.removedAt ? <span className="text-ink-soft">{`${ENDED[m.removalReason ?? ""] ?? "Ended"} ${formatDateTime(m.removedAt)}`}</span> : <Badge tone="positive">In use</Badge>),
    },
  ];
  return (
    <SearchView part query={history} label="the history">
      {(data) => (
        <>
          <DataRows title="Mapping history" columns={columns} rows={data.items} rowKey={(m) => m.id} className={history.stale ? "opacity-60" : undefined} />
          <OffsetPager label="Mapping history" offset={offset} total={data.total} shown={data.items.length} size={PAGE} onChange={setOffset} />
        </>
      )}
    </SearchView>
  );
}

// Choosing a page and its keywords -----------------------------------------------------------------

/** The value once the person has stopped typing. */
function useSettled(value: string) {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), 400);
    return () => clearTimeout(timer);
  }, [value]);
  return settled;
}

interface Saved {
  url: string;
  hash: string;
  text: string;
  shared: MappingResult["duplicateTargeting"];
}

/** Loads the keyword or the group the page is chosen for, then shows the form with it filled in. */
function MapForm({ startUrl, keywordId, clusterId, onOpenPage }: { startUrl: string; keywordId: string | null; clusterId: string | null; onOpenPage: (hash: string) => void }) {
  const keyword = useProjectQuery<KeywordDetail>(keywordId ? `/keywords/${keywordId}` : null);
  const cluster = useProjectQuery<ClusterDetail>(clusterId ? `/clusters/${clusterId}` : null);
  const [saved, setSaved] = useState<Saved | null>(null);
  const [round, setRound] = useState(0);
  if (saved) {
    return (
      <SavedNote
        saved={saved}
        onOpen={() => onOpenPage(saved.hash)}
        onAgain={() => {
          setSaved(null);
          setRound(round + 1);
        }}
      />
    );
  }
  // Another page after the first starts empty: the keyword or group it was opened for has its page now.
  if (round > 0 || (!keywordId && !clusterId)) return <PageForm key={round} startUrl={round > 0 ? "" : startUrl} onSaved={setSaved} />;
  if (keywordId) {
    return (
      <SearchView
        query={keyword}
        label="the keyword"
        missing={(error) => (error.status === 404 ? { title: "This keyword is no longer in the project", reason: "Someone may have deleted it. Close this panel and choose “Map a page” to use another one." } : null)}
      >
        {(data) => {
          const active = data.mappings.filter((m) => m.active);
          return <PageForm startUrl="" start={[[data.keyword.id, data.keyword.text]]} elsewhere={active} onSaved={setSaved} />;
        }}
      </SearchView>
    );
  }
  return (
    <SearchView
      query={cluster}
      label="the group"
      missing={(error) => (error.status === 404 ? { title: "This group no longer exists", reason: "The keywords may have been grouped again since. Open Keyword groups to see the groups there are now." } : null)}
    >
      {(data) => {
        const free = data.members.filter((m) => !m.mapped);
        const wanted = free.length > 0 ? free : data.members;
        const left = data.members.length - wanted.length;
        return (
          <PageForm
            startUrl=""
            start={wanted.slice(0, MOST).map((m) => [m.keywordId, m.text])}
            lead={data.leadKeywordId}
            note={[
              `For the group “${data.name}”.`,
              left > 0 && `${formatNumber(left)} of its keywords already ${left === 1 ? "has a page and is" : "have a page and are"} left out.`,
              wanted.length > MOST && `Only ${MOST} keywords can be saved at once, so come back for the others.`,
            ]
              .filter(Boolean)
              .join(" ")}
            onSaved={setSaved}
          />
        );
      }}
    </SearchView>
  );
}

function SavedNote({ saved, onOpen, onAgain }: { saved: Saved; onOpen: () => void; onAgain: () => void }) {
  return (
    <div className="space-y-4 text-[0.8125rem]">
      <ActionResult error={null} success={saved.text} />
      {saved.shared.length > 0 && (
        <Notice tone="caution">
          <p className="font-medium">
            {saved.shared.length === 1 ? "One of these keywords is" : `${formatNumber(saved.shared.length)} of these keywords are`} on another page too
          </p>
          <ul className="mt-1 list-disc space-y-1 ps-4">
            {saved.shared.map((d) => (
              <li key={d.keywordId} className="break-words">
                “{d.text}” is also on {d.otherPages.map((p) => p.url).join(" and ")}
              </li>
            ))}
          </ul>
          <p className="mt-1">Usually one page per keyword is clearer. You can take a keyword off a page under “Keywords on several pages”.</p>
        </Notice>
      )}
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" onClick={onOpen}>See this page</Button>
        <Button onClick={onAgain}>Map another page</Button>
      </div>
    </div>
  );
}

function PageForm({
  startUrl,
  start = [],
  lead = null,
  elsewhere = [],
  note,
  onSaved,
}: {
  startUrl: string;
  /** The keywords chosen from the start, by id. */
  start?: [string, string][];
  /** The one of them that should be the page's main keyword. */
  lead?: string | null;
  /** The pages the one keyword from the start has now. */
  elsewhere?: { id: string; url: string }[];
  note?: string;
  onSaved: (saved: Saved) => void;
}) {
  const path = useProjectPath();
  const map = useSearchAction<MappingResult>();
  const remove = useSearchAction();
  const [url, setUrl] = useState(startUrl);
  const [picked, setPicked] = useState(() => new Map(start));
  // Undefined until the person chooses: then the page's own main keyword is never replaced unasked.
  const [main, setMain] = useState<string | null | undefined>(undefined);
  const [remark, setRemark] = useState("");
  const [move, setMove] = useState(true);
  const asked = useSettled(url.trim());
  const found = useProjectQuery<{ items: MappedPage[] }>(asked.length > 8 ? `/pages${query({ q: asked, limit: 20 })}` : null);
  const known = found.data?.items.find((p) => p.url === asked || p.url === `${asked}/`);
  const usual = known?.primary ? null : lead && picked.has(lead) ? lead : (picked.keys().next().value ?? null);
  const mainId = main === undefined ? usual : main !== null && picked.has(main) ? main : null;
  const pick = (id: string, text: string, on: boolean) =>
    setPicked((current) => {
      const next = new Map(current);
      if (on) next.set(id, text);
      else next.delete(id);
      return next;
    });
  const pending = map.isPending || remove.isPending;
  const earlier = elsewhere.filter((m) => m.url !== known?.url);

  const save = async () => {
    setMain(mainId);
    const others = [...picked.keys()].filter((id) => id !== mainId);
    const send = (keywordIds: string[], role: "primary" | "secondary") =>
      map.mutateAsync({ path: path("/mappings"), body: { url: url.trim(), keywordIds, role, note: remark.trim() || null } });
    try {
      // The main keyword goes first, as it may take the place of an earlier one that is in the list too.
      const results: MappingResult[] = [];
      if (mainId) results.push(await send([mainId], "primary"));
      if (others.length > 0) results.push(await send(others, "secondary"));
      const page = results[0];
      const old = move ? elsewhere.filter((m) => m.url !== page.url) : [];
      for (const mapping of old) await remove.mutateAsync({ path: path(`/mappings/${mapping.id}`), method: "DELETE" });
      const changed = results.some((r) => r.added + r.changed > 0);
      const replaced = known?.primary && results.some((r) => r.demotedKeywordId !== null) ? known.primary.keyword : null;
      onSaved({
        url: page.url,
        hash: page.urlHash,
        text: [
          changed ? `Saved. ${page.url} has the ${picked.size === 1 ? "keyword" : `${formatNumber(picked.size)} keywords`} you chose.` : `Nothing changed: ${page.url} has ${picked.size === 1 ? "this keyword" : "these keywords"} already.`,
          replaced && `“${replaced}”, its main keyword until now, is a supporting one.`,
          old.length > 0 && "The keyword was taken off its earlier page.",
        ]
          .filter(Boolean)
          .join(" "),
        shared: results.flatMap((r) => r.duplicateTargeting).filter((d) => !(old.length > 0 && d.otherPages.every((p) => old.some((m) => m.url === p.url)))),
      });
    } catch {
      // Shown below the form. Saving again is safe: what was saved already counts as unchanged.
    }
  };

  return (
    <form
      className="space-y-5 text-[0.8125rem]"
      aria-label="Map a page"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      {note && <Notice>{note}</Notice>}
      <div className="space-y-2">
        <Field label="Page address" hint="Copy it from your browser. It starts with https://.">
          <TextInput type="url" value={url} onChange={setUrl} maxLength={2048} required placeholder="https://www.example.com/page" autoComplete="off" className="h-11 text-base" />
        </Field>
        {known && (
          <Notice>
            This page has {formatCount(known.keywords, "keywords")} already{known.primary ? `. Its main keyword is “${known.primary.keyword}”` : ""}. The ones you choose are added.
          </Notice>
        )}
        {earlier.length > 0 && (
          <Check
            label={<span className="wrap-anywhere">Take it off the page it has now: {earlier.map((m) => m.url).join(", ")}</span>}
            checked={move}
            onChange={setMove}
          />
        )}
      </div>

      <fieldset className="space-y-2">
        <legend className="flex items-center gap-0.5 font-medium text-ink">
          Its keywords
          <Explain label="the keywords of a page">
            The main keyword is the one search the page should be found for first. Supporting keywords are similar searches it can answer too. SEO tools call them primary and secondary keywords.
          </Explain>
        </legend>
        {picked.size === 0 ? (
          <p className="text-ink-muted">None chosen yet. Add some below.</p>
        ) : (
          <ul aria-label="Chosen keywords" className="max-h-64 divide-y divide-line overflow-y-auto rounded-md border border-line">
            {[...picked].map(([id, text]) => (
              <li key={id} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 px-3 py-1.5">
                <span className="min-w-0 flex-1 wrap-anywhere">
                  {text} <RoleBadge role={id === mainId ? "primary" : "secondary"} />
                </span>
                <span className="flex items-center gap-1">
                  <Button size="sm" onClick={() => setMain(id === mainId ? null : id)} aria-label={`${id === mainId ? "Make supporting" : "Make main"}: “${text}”`}>
                    {id === mainId ? "Make supporting" : "Make main"}
                  </Button>
                  <button type="button" aria-label={`Leave out “${text}”`} className="inline-flex size-8 items-center justify-center rounded text-ink-muted hover:bg-sunken hover:text-ink" onClick={() => pick(id, text, false)}>
                    <X className="size-4" aria-hidden />
                  </button>
                </span>
              </li>
            ))}
          </ul>
        )}
        <KeywordFinder picked={picked} full={picked.size >= MOST} onPick={(id, text) => pick(id, text, true)} />
      </fieldset>

      <Details summary="Add a note">
        <Field label="Note (optional)" hint="For example why this page was chosen. It is kept with each of these keywords.">
          <TextInput value={remark} onChange={setRemark} maxLength={300} />
        </Field>
      </Details>

      <ActionResult error={map.error ?? remove.error} />
      <Button type="submit" variant="primary" className="h-11 px-5" disabled={!url.trim() || picked.size === 0 || pending}>
        {pending ? "Saving…" : picked.size === 0 ? "Save" : `Save ${formatCount(picked.size, "keywords")} for this page`}
      </Button>
    </form>
  );
}

/** Finds keywords of the project to add. Before anything is typed it offers those without a page. */
function KeywordFinder({ picked, full, onPick }: { picked: Map<string, string>; full: boolean; onPick: (id: string, text: string) => void }) {
  const [q, setQ] = useState("");
  const found = useSteady(useProjectQuery<KeywordPage>(`/keywords${query(q ? { q, limit: 20 } : { mapped: false, limit: 20 })}`));
  const items = exactFirst(found.data?.items ?? [], q).filter((k) => !picked.has(k.id));
  const [shown, total] = [found.data?.items.length ?? 0, found.data?.total ?? 0];
  const cut = total > shown ? `The first ${formatNumber(shown)} of ${formatNumber(total)}` : null;
  return (
    <div className="space-y-1.5">
      <SearchBox label="Find a keyword to add" value={q} onSearch={setQ} />
      {full ? (
        <p className="text-ink-muted">You have chosen {MOST} keywords, the most that can be saved at once.</p>
      ) : found.error ? (
        <ActionResult error={found.error} />
      ) : (
        found.data && (
          <>
            <p className="text-xs text-ink-muted" aria-live="polite">
              {items.length === 0
                ? q
                  ? `No other keyword contains “${q}”.`
                  : "Every keyword has a page. Search to add one that is on another page."
                : q
                  ? cut
                    ? `${cut} matching keywords. Type more to narrow them down.`
                    : "Matching keywords"
                  : cut
                    ? `${cut} keywords without a page. Search to find the others.`
                    : "Keywords without a page"}
            </p>
            {items.length > 0 && (
              <ul className="max-h-48 divide-y divide-line overflow-y-auto rounded-md border border-line">
                {items.map((k) => (
                  <li key={k.id} className="flex items-center justify-between gap-2 px-3 py-1">
                    <span className="min-w-0 wrap-anywhere">
                      {k.text}
                      {k.pages > 0 && <span className="ms-2 text-xs text-ink-muted">on {formatCount(k.pages, "pages")}</span>}
                    </span>
                    <Button size="sm" aria-label={`Add “${k.text}”`} onClick={() => onPick(k.id, k.text)}>
                      <Plus aria-hidden /> Add
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </>
        )
      )}
    </div>
  );
}

// One page -----------------------------------------------------------------------------------------

function PageDrawer({ hash, onClose, onAdd }: { hash: string; onClose: () => void; onAdd: (url: string) => void }) {
  const path = useProjectPath();
  const page = useProjectQuery<{ url: string; active: Mapping[]; history: Mapping[] }>(`/pages/${hash}/history`);
  const change = useSearchAction();
  const [done, setDone] = useState<string | null>(null);
  const run = (action: Parameters<typeof change.mutate>[0], words: string) => {
    setDone(null);
    change.mutate(action, { onSuccess: () => setDone(words) });
  };
  return (
    <Drawer open onOpenChange={(open) => !open && onClose()} title="Page and its keywords" className="max-w-2xl">
      <SearchView query={page} label="the page" missing={(e) => (e.status === 404 ? { title: "Page not found", reason: "No keyword of the project shown has ever been given to it." } : null)}>
        {(data) => (
          <div className="space-y-5 text-[0.8125rem]">
            <div className="flex flex-wrap items-center gap-2">
              <p className="min-w-0 text-base font-medium break-all text-ink">{data.url}</p>
              <NotCheckedBadge />
            </div>
            <section className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="font-medium text-ink">Its keywords</h3>
                <Button size="sm" onClick={() => onAdd(data.url)}>
                  <Plus aria-hidden /> Add keywords
                </Button>
              </div>
              {data.active.length === 0 ? (
                <p className="text-ink-soft">No keyword is on this page now.</p>
              ) : (
                <ul className="divide-y divide-line rounded-md border border-line">
                  {data.active.map((m) => (
                    <li key={m.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
                      <span className="min-w-0 flex-1">
                        <span className="flex flex-wrap items-center gap-2">
                          <TextLink href={`/search/keywords/${m.keywordId}`}>{m.keyword}</TextLink>
                          <RoleBadge role={m.role} />
                        </span>
                        {m.note && <span className="mt-0.5 block text-xs text-ink-muted">{m.note}</span>}
                      </span>
                      <span className="flex gap-1.5">
                        <Button
                          size="sm"
                          disabled={change.isPending}
                          onClick={() =>
                            run(
                              { path: path(`/mappings/${m.id}`), body: { role: m.role === "primary" ? "secondary" : "primary" } },
                              m.role === "primary" ? `“${m.keyword}” is a supporting keyword now.` : `“${m.keyword}” is the main keyword now.`,
                            )
                          }
                        >
                          {m.role === "primary" ? "Make supporting" : "Make main"}
                        </Button>
                        <Button size="sm" disabled={change.isPending} aria-label={`Take it off: “${m.keyword}”`} onClick={() => run({ path: path(`/mappings/${m.id}`), method: "DELETE" }, `“${m.keyword}” is off this page. It stays in your project.`)}>
                          Take it off
                        </Button>
                      </span>
                    </li>
                  ))}
                </ul>
              )}
              <ActionResult error={change.error} success={done} />
            </section>
            <Details summary="History">
              <ul className="divide-y divide-line">
                {data.history.map((m) => (
                  <li key={m.id} className="flex flex-wrap justify-between gap-x-4 gap-y-0.5 py-2 first:pt-0 last:pb-0">
                    <span className="flex flex-wrap items-center gap-2 text-ink">
                      {m.keyword} <RoleBadge role={m.role} />
                    </span>
                    <span className="text-ink-muted">
                      {m.by ?? "ZoiQuest"}, {formatDateTime(m.createdAt)}
                      {m.removedAt && ` · ${ENDED[m.removalReason ?? ""] ?? "Ended"} ${formatDateTime(m.removedAt)}`}
                    </span>
                  </li>
                ))}
              </ul>
            </Details>
          </div>
        )}
      </SearchView>
    </Drawer>
  );
}
