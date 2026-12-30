"use client";

import { Search, Upload } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ActionResult, TextLink } from "@/features/website/ui";
import { countryName } from "@/lib/countries";
import { formatCount, formatDateTime, formatNumber } from "@/lib/format";
import { METHOD_HELP, METHOD_LABEL, measuredPeriods, similarityWords, type AddResult, type Candidate, type Discovery, type DiscoverySummary } from "@/lib/search";
import { cn } from "@/lib/utils";
import { SearchFrame } from "./frame";
import { useAddress, useProject, useProjectPath, useProjectQuery, useSearchAction } from "./hooks";
import { ListChoice, useListChoice } from "./list-choice";
import { Check, Chips, CountryChoice, Details, EmptyNote, Field, Notice, OriginBadge, SearchView, TABLE, TextArea, TextInput, ViewTabs, languageName } from "./ui";

type Mode = "ideas" | "enter";
const METHODS = ["related", "modifiers", "questions", "word_order", "context"] as const;
/** These use word patterns, which exist for English only. */
const ENGLISH_ONLY = ["modifiers", "questions"];

export const splitLines = (value: string) =>
  value
    .split(/\n|,/)
    .map((line) => line.trim())
    .filter(Boolean);

export function DiscoverView() {
  const { project } = useProject();
  const router = useRouter();
  const address = useAddress();
  const mode: Mode = address.get("mode") === "enter" ? "enter" : "ideas";
  // Imports have their own page now; links to their old place still lead to it.
  const moved = address.get("mode") === "import";
  useEffect(() => {
    if (moved) router.replace("/search/import");
  }, [moved, router]);
  return (
    <SearchFrame
      title="Discover keywords"
      description="Find the words your customers type into a search engine, and save the ones that matter to you."
      actions={
        <Button asChild>
          <Link href="/search/import">
            <Upload aria-hidden /> Import a file
          </Link>
        </Button>
      }
    >
      <ViewTabs<Mode>
        label="How to add keywords"
        value={mode}
        options={[
          { value: "ideas", label: "Get ideas" },
          { value: "enter", label: "Type or paste your own" },
        ]}
        onChange={(next) => address.set({ mode: next === "ideas" ? null : next })}
      />
      {mode === "ideas" ? <Ideas key={project?.id} /> : <EnterKeywords key={project?.id} />}
    </SearchFrame>
  );
}

// Ideas from a few words ---------------------------------------------------------------------------

function Ideas() {
  const { project } = useProject();
  const address = useAddress();
  const path = useProjectPath();
  const discover = useSearchAction<Discovery>();
  const [seeds, setSeeds] = useState(address.get("seed") ?? "");
  const [country, setCountry] = useState(project?.country ?? "");
  const [category, setCategory] = useState(project?.category ?? "");
  const [brand, setBrand] = useState(project?.brandTerms[0] ?? "");
  const [website, setWebsite] = useState(project?.siteUrl ?? "");
  const [methods, setMethods] = useState<string[]>([...METHODS]);
  const past = useProjectQuery<{ items: DiscoverySummary[] }>("/discoveries");
  const runId = address.get("run");
  const language = project?.language ?? "en";
  const offered = METHODS.filter((method) => language === "en" || !ENGLISH_ONLY.includes(method));
  const used = offered.filter((method) => methods.includes(method));
  const words = splitLines(seeds);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (words.length === 0 || used.length === 0 || discover.isPending) return;
    discover.mutate(
      {
        path: path("/discoveries"),
        body: {
          seeds: words,
          country: country || null,
          category: category.trim() || null,
          brand: brand.trim() || null,
          website: website.trim() || null,
          methods,
        },
      },
      { onSuccess: (result) => address.set({ run: result.runId, seed: null }) },
    );
  };
  return (
    <>
      <Card>
        <form onSubmit={submit} className="space-y-3 px-5 py-5" aria-label="Find keywords">
          <Field label="What do you offer, or what would people search for?" hint="A few words are enough. Separate several with commas, or paste a list of up to 50.">
            <TextArea
              required
              rows={1}
              value={seeds}
              onChange={setSeeds}
              placeholder="trail running shoes, waterproof hiking boots"
              className="field-sizing-content max-h-48 min-h-11 py-2.5 text-base"
              onKeyDown={(event) => {
                // Enter searches, as in a search box. Shift and Enter starts a new line.
                if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
                event.preventDefault();
                event.currentTarget.form?.requestSubmit();
              }}
            />
          </Field>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <Button type="submit" variant="primary" className="h-11 px-5" disabled={discover.isPending || words.length === 0 || used.length === 0}>
              <Search aria-hidden /> {discover.isPending ? "Finding keywords…" : "Find keywords"}
            </Button>
            <p className="text-[0.8125rem] text-ink-muted">
              {country ? countryName(country) : "No particular country"}, {languageName(language)}
              {used.length < offered.length && `, ${used.length} of ${offered.length} ways to find them`}
            </p>
          </div>
          <Details summary="Options">
            <div className="grid gap-5 rounded-md border border-line p-4 lg:grid-cols-2">
              <div className="grid content-start gap-4 sm:grid-cols-2">
                <Field label="Country">
                  <CountryChoice value={country} onChange={setCountry} />
                </Field>
                <Field label="Category or topic">
                  <TextInput value={category} onChange={setCategory} maxLength={120} placeholder="outdoor footwear" />
                </Field>
                <Field label="Your brand">
                  <TextInput value={brand} onChange={setBrand} maxLength={100} />
                </Field>
                <Field label="Your website" hint="Only its name is used. It is not visited.">
                  <TextInput type="url" value={website} onChange={setWebsite} maxLength={2048} />
                </Field>
              </div>
              <fieldset className="space-y-2.5">
                <legend className="mb-1 text-[0.8125rem] font-medium text-ink">Ways to find keywords</legend>
                {METHODS.map((method) => {
                  const on = (offered as string[]).includes(method);
                  return (
                    <div key={method}>
                      <Check
                        label={METHOD_LABEL[method]}
                        checked={on && methods.includes(method)}
                        disabled={!on}
                        onChange={(next) => setMethods((current) => (next ? [...current, method] : current.filter((m) => m !== method)))}
                      />
                      <p className="ms-6 text-xs text-ink-muted">{on ? METHOD_HELP[method] : `Works in English only for now, and this project is in ${languageName(language)}.`}</p>
                    </div>
                  );
                })}
              </fieldset>
            </div>
          </Details>
          <ActionResult error={discover.error} />
        </form>
      </Card>
      {runId ? (
        <Results runId={runId} />
      ) : (
        <Card>
          <EmptyNote line={false} title="Your ideas will appear here">
            They come from your words with common additions, from questions people ask, and from your own data. They are ideas: how many people search for one shows only when a file or Search
            Console says so.
          </EmptyNote>
        </Card>
      )}
      <EarlierSearches searches={past} current={runId} onOpen={(id) => address.set({ run: id })} />
    </>
  );
}

function EarlierSearches({ searches, current, onOpen }: { searches: ReturnType<typeof useProjectQuery<{ items: DiscoverySummary[] }>>; current: string | null; onOpen: (id: string) => void }) {
  if (searches.data?.items.length === 0) return null;
  return (
    <Card>
      <CardHeader title="Earlier searches" description="Their ideas are kept, so you can come back to them." />
      <SearchView part query={searches} label="your earlier searches">
        {(data) => (
          <ul className="max-h-72 divide-y divide-line overflow-y-auto border-t border-line">
            {data.items.map((run) => (
              <li key={run.runId} className="flex items-center justify-between gap-3 px-5 py-2.5 text-[0.8125rem]">
                <span className="min-w-0">
                  <span className="block truncate font-medium text-ink">{run.seeds.join(", ")}</span>
                  <span className="text-xs text-ink-muted">
                    {formatCount(run.kept, "ideas")}, {formatDateTime(run.at)}
                  </span>
                </span>
                <Button size="sm" onClick={() => onOpen(run.runId)} disabled={run.runId === current} aria-label={`Open the ideas for ${run.seeds.join(", ")}`}>
                  {run.runId === current ? "Shown above" : "Open"}
                </Button>
              </li>
            ))}
          </ul>
        )}
      </SearchView>
    </Card>
  );
}

function Results({ runId }: { runId: string }) {
  const run = useProjectQuery<Discovery>(`/discoveries/${runId}`);
  return (
    <SearchView
      query={run}
      label="your ideas"
      missing={(error) => (error.status === 404 ? { title: "These ideas are not in this project", reason: "They belong to another project, or were removed. Search again to get new ones." } : null)}
    >
      {(data) => <IdeaTable key={data.runId} data={data} />}
    </SearchView>
  );
}

/** Where an idea comes from, in one line. */
function reasonWords(c: Candidate): string {
  if (c.method === "seed") return METHOD_LABEL.seed;
  const from = c.seed ? ` “${c.seed}”` : "";
  if (c.similarity !== null) return `${similarityWords(c.similarity)} to${from}`;
  return `${METHOD_LABEL[c.method] ?? c.method}${from && `, from${from}`}`;
}

const ALL = "all";

function IdeaTable({ data }: { data: Discovery }) {
  const path = useProjectPath();
  const save = useSearchAction<AddResult>();
  const list = useListChoice();
  const [method, setMethod] = useState(ALL);
  const [find, setFind] = useState("");
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const needle = find.trim().toLowerCase();
  const shown = data.candidates.filter((c) => (method === ALL || c.method === method) && c.normalized.includes(needle));
  const selectable = shown.filter((c) => !c.inProject);
  const allChosen = selectable.length > 0 && selectable.every((c) => chosen.has(c.normalized));
  const pick = (keys: string[], on: boolean) =>
    setChosen((current) => {
      const next = new Set(current);
      for (const key of keys) {
        if (on) next.add(key);
        else next.delete(key);
      }
      return next;
    });
  const picked = data.candidates.filter((c) => chosen.has(c.normalized) && !c.inProject);
  const store = async () => {
    let listId: string | null;
    try {
      listId = await list.resolve();
    } catch {
      return; // The list choice shows why.
    }
    save.mutate(
      {
        path: path("/keywords"),
        body: { keywords: picked.map((c) => ({ text: c.text, method: c.method, seed: c.seed })), origin: "discovery", runId: data.runId, listId },
      },
      { onSuccess: () => setChosen(new Set()) },
    );
  };
  return (
    <Card>
      <CardHeader
        title={`${formatCount(data.kept, "ideas")} for “${data.params.seeds.join(", ")}”`}
        description={`Tick the ones that fit, then save them.${data.found > data.kept ? ` ${formatNumber(data.found)} were found; the first ${formatNumber(data.kept)} are kept.` : ""}`}
      >
        <label className="relative block">
          <span className="sr-only">Find in these ideas</span>
          <Search className="pointer-events-none absolute start-2.5 top-2 size-4 text-ink-muted" aria-hidden />
          <input
            type="search"
            value={find}
            onChange={(event) => setFind(event.target.value)}
            placeholder="Find in these ideas"
            className="h-8 w-48 rounded-md border border-line-strong bg-surface ps-8 pe-2 text-[0.8125rem] placeholder:text-ink-muted"
          />
        </label>
      </CardHeader>
      <div className="space-y-2 px-5 pb-3">
        <Chips
          label="Where the ideas come from"
          value={method}
          onChange={setMethod}
          options={[{ value: ALL, label: "All", count: data.kept }, ...Object.entries(data.byMethod).map(([m, count]) => ({ value: m, label: METHOD_LABEL[m] ?? m, count }))]}
        />
        {data.unsupportedMethods.length > 0 && (
          <Notice>Left out, as they work in English only for now: {data.unsupportedMethods.map((m) => METHOD_LABEL[m] ?? m).join(", ")}.</Notice>
        )}
        {data.invalidSeeds.map((s) => <Notice key={s.text} tone="caution">“{s.text}” was left out: {s.reason}</Notice>)}
        {measuredPeriods(data.candidates).map((period) => <p key={period} className="text-xs text-ink-muted">{period}</p>)}
      </div>
      <div className={cn(TABLE.region, "max-h-[34rem] overflow-y-auto")} role="region" aria-label="Keyword ideas" tabIndex={0}>
        <table className={TABLE.table}>
          <thead className={cn(TABLE.head, "sticky top-0 z-10")}>
            <tr>
              <th scope="col" className={cn(TABLE.th, "w-10")}>
                <input
                  type="checkbox"
                  className="size-4 align-middle accent-cobalt"
                  aria-label="Choose every idea shown that is not saved yet"
                  checked={allChosen}
                  disabled={selectable.length === 0}
                  onChange={(event) => pick(selectable.map((c) => c.normalized), event.target.checked)}
                />
              </th>
              <th scope="col" className={TABLE.th}>Keyword</th>
              <th scope="col" className={cn(TABLE.th, "hidden md:table-cell")}>Why it is suggested</th>
              <th scope="col" className={cn(TABLE.th, "hidden sm:table-cell")}>Source</th>
              <th scope="col" className={TABLE.th}>Saved</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((c) => (
              <tr key={c.normalized} className={TABLE.row}>
                <td className={TABLE.td}>
                  <input
                    type="checkbox"
                    className="size-4 align-middle accent-cobalt"
                    aria-label={`Choose ${c.text}`}
                    checked={chosen.has(c.normalized) && !c.inProject}
                    disabled={c.inProject}
                    onChange={(event) => pick([c.normalized], event.target.checked)}
                  />
                </td>
                <th scope="row" className={cn(TABLE.td, TABLE.name, "font-medium")}>
                  {c.keywordId ? <TextLink href={`/search/keywords/${c.keywordId}`}>{c.text}</TextLink> : c.text}
                  <span className="block text-xs font-normal text-ink-muted md:hidden">{reasonWords(c)}</span>
                </th>
                <td className={cn(TABLE.td, "hidden text-ink-soft md:table-cell")}>{reasonWords(c)}</td>
                <td className={cn(TABLE.td, "hidden sm:table-cell")}>
                  <OriginBadge origin={c.origin} />
                  {typeof c.provenance.impressions === "number" && <span className="block text-xs text-ink-muted">Shown {formatNumber(c.provenance.impressions)} times</span>}
                </td>
                <td className={TABLE.td}>
                  {c.inProject ? (
                    <Badge tone="positive">Saved</Badge>
                  ) : c.variantOf ? (
                    <span className="text-xs text-ink-soft">Same words as “{c.variantOf.text}”, which you have</span>
                  ) : (
                    <span className="text-ink-muted">Not yet</span>
                  )}
                </td>
              </tr>
            ))}
            {shown.length === 0 && (
              <tr className="border-t border-line">
                <td colSpan={5} className="px-5 py-10 text-center text-ink-soft">
                  <p>No idea matches.</p>
                  <Button
                    size="sm"
                    className="mt-3"
                    onClick={() => {
                      setFind("");
                      setMethod(ALL);
                    }}
                  >
                    Show all of them
                  </Button>
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap items-end gap-3 border-t border-line px-5 py-4">
        <ListChoice choice={list} />
        <Button variant="primary" disabled={picked.length === 0 || !list.ready || list.pending || save.isPending} onClick={() => void store()}>
          {save.isPending || list.pending ? "Saving…" : picked.length === 0 ? "Save keywords" : `Save ${formatCount(picked.length, "keywords")}`}
        </Button>
        {picked.length === 0 && !save.data && <p className="self-center text-[0.8125rem] text-ink-muted">Tick at least one keyword to save it.</p>}
      </div>
      {(save.error || list.error || save.data) && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line px-5 py-3 text-[0.8125rem]">
          <ActionResult error={list.error ?? save.error} success={save.data ? savedWords(save.data) : null} />
          {save.data && <TextLink href="/search/keywords?sort=newest">See your keywords</TextLink>}
        </div>
      )}
    </Card>
  );
}

/** What was saved, in one sentence, with every keyword that was not and why. */
function savedWords(result: AddResult): string {
  return [
    `${formatCount(result.added, "keywords")} saved`,
    result.existing > 0 ? `, ${formatNumber(result.existing)} you already had` : "",
    result.addedToList > 0 ? `, ${formatNumber(result.addedToList)} added to the list` : "",
    ".",
    result.invalid.length > 0 ? ` Not saved: ${result.invalid.map((i) => `“${i.text}” (${i.reason.replace(/\.$/, "")})`).join("; ")}.` : "",
  ].join("");
}

// Keywords the person already has ------------------------------------------------------------------

function EnterKeywords() {
  return (
    <Card>
      <CardHeader title="Type or paste your keywords" description="Keywords you already know. Ones you have are found and not added twice." />
      <div className="border-t border-line px-5 py-5">
        <EnterKeywordsForm />
      </div>
    </Card>
  );
}

/** Saves typed keywords, into the given list or into one chosen here. */
export function EnterKeywordsForm({ listId: given }: { listId?: string }) {
  const path = useProjectPath();
  const add = useSearchAction<AddResult>();
  const list = useListChoice();
  const [text, setText] = useState("");
  const lines = splitLines(text);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    let listId: string | null;
    try {
      listId = given ?? (await list.resolve());
    } catch {
      return; // The list choice shows why.
    }
    add.mutate({ path: path("/keywords"), body: { keywords: lines.map((t) => ({ text: t })), origin: "user", listId } }, { onSuccess: () => setText("") });
  };
  return (
    <form className="space-y-4" aria-label="Type or paste keywords" onSubmit={(event) => void submit(event)}>
      <Field label="Keywords" hint="One on each line, or separated by commas. Up to 1,000 at a time.">
        <TextArea required rows={8} value={text} onChange={setText} placeholder={"trail running shoes\nwaterproof hiking boots"} />
      </Field>
      {!given && <ListChoice choice={list} />}
      <Button type="submit" variant="primary" disabled={lines.length === 0 || !list.ready || list.pending || add.isPending}>
        {add.isPending || list.pending ? "Saving…" : lines.length === 0 ? "Save keywords" : `Save ${formatCount(lines.length, "keywords")}`}
      </Button>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[0.8125rem]">
        <ActionResult error={list.error ?? add.error} success={add.data ? savedWords(add.data) : null} />
        {add.data && !given && <TextLink href="/search/keywords?sort=newest">See your keywords</TextLink>}
      </div>
    </form>
  );
}
