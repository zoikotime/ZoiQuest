"use client";

import { ListChecks, RotateCw } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ActionResult, TextLink } from "@/features/website/ui";
import { formatCount, formatDateTime, formatNumber, formatPercent } from "@/lib/format";
import { INTENTS, INTENT_HELP, INTENT_LABEL, anyClassified, intentLabel, type KeywordRow, type Page } from "@/lib/search";
import { DataTable } from "./data-table";
import { SearchFrame } from "./frame";
import { useProjectPath, useProjectQuery, useSearchAction } from "./hooks";
import { INTENT_COLOR, IntentBar } from "./segmented-bar";
import { Choice, Details, EmptyNote, SearchView, ViewTabs, Welcome, languageName } from "./ui";

interface IntentOverview {
  byIntent: Record<string, number>;
  manual: number;
  unsupportedLanguage: number;
  ruleset: number;
  algorithm: string;
  supportedLanguages: string[];
  ambiguousBelow: number;
  lastRun: { id: string; at: string; summary: Record<string, unknown> } | null;
  rules: { rule: string; intent: string; words: string; weight: number }[];
}
interface Classified {
  classified: number;
  byIntent: Record<string, number>;
  manual: number;
  unsupportedLanguage: number;
}

/** The four things a searcher can want. */
const WANTS = ["informational", "commercial", "transactional", "navigational"] as const;
/** Keywords without one of the four: the rules left them open, or have not looked at them yet. */
const REST = ["ambiguous", "unknown", "unclassified"] as const;

export function IntentView() {
  const overview = useProjectQuery<IntentOverview>("/intent");
  return (
    <SearchFrame title="Search intent" description="What people want when they search for each of your keywords. It tells you which kind of page to make.">
      <SearchView query={overview} label="search intent">
        {(data) => <Body data={data} />}
      </SearchView>
    </SearchFrame>
  );
}

function Body({ data }: { data: IntentOverview }) {
  const total = Object.values(data.byIntent).reduce((a, b) => a + b, 0);
  if (total === 0) {
    return (
      <Welcome
        title="Add keywords first"
        text="ZoiQuest then works out what the people who search for them want, and which kind of page would answer them."
        actions={
          <Button asChild variant="primary">
            <Link href="/search/discover">Find keywords</Link>
          </Button>
        }
        parts={WANTS.map((intent) => ({ title: INTENT_LABEL[intent], text: `${INTENT_HELP[intent].text} ${INTENT_HELP[intent].page}.` }))}
      />
    );
  }
  return (
    <>
      <Wants data={data} total={total} />
      <ReviewQueue counts={data.byIntent} />
      <HowItWorks data={data} />
    </>
  );
}

/** How the keywords split, with what each intent means and the page that answers it. */
function Wants({ data, total }: { data: IntentOverview; total: number }) {
  const path = useProjectPath();
  const classify = useSearchAction<Classified>();
  const waiting = data.byIntent.unclassified ?? 0;
  // Before the first classification there is nothing to count, so the page explains instead of showing 0%.
  const known = anyClassified(data.byIntent);
  const rest = REST.filter((name) => (data.byIntent[name] ?? 0) > 0);
  const run = (scope: "unclassified" | "all") => classify.mutate({ path: path("/intent/classify"), body: { scope } });
  const done = classify.data;
  return (
    <Card>
      <CardHeader
        title={known ? `What the searchers of your ${formatCount(total, "keywords")} want` : "Find out what your searchers want"}
        description={
          !known
            ? `${formatCount(total, "keywords")} ${total === 1 ? "is" : "are"} waiting. ZoiQuest reads the words of each one and sorts it into one of these four kinds, or leaves it for you to decide.`
            : waiting > 0
              ? `${formatCount(waiting, "keywords")} ${waiting === 1 ? "is" : "are"} not classified yet.`
              : undefined
        }
      >
        {waiting > 0 ? (
          <Button variant="primary" disabled={classify.isPending} onClick={() => run("unclassified")}>
            <ListChecks aria-hidden /> {classify.isPending ? "Working it out…" : `Classify ${formatCount(waiting, "keywords")}`}
          </Button>
        ) : (
          <Button size="sm" disabled={classify.isPending} onClick={() => run("all")}>
            <RotateCw aria-hidden /> {classify.isPending ? "Checking…" : "Check all again"}
          </Button>
        )}
      </CardHeader>
      {(known || done || classify.error) && (
        <div className="space-y-3 px-5 pb-4">
          {known && <IntentBar counts={data.byIntent} legend={false} />}
          <ActionResult
            error={classify.error}
            success={
              done
                ? `${formatCount(done.classified, "keywords")} classified.${done.manual > 0 ? ` ${formatNumber(done.manual)} set by hand ${done.manual === 1 ? "was" : "were"} kept as ${done.manual === 1 ? "it was" : "they were"}.` : ""}`
                : null
            }
          />
        </div>
      )}
      <ul className="divide-y divide-line border-t border-line">
        {WANTS.map((intent) => {
          const count = data.byIntent[intent] ?? 0;
          const help = INTENT_HELP[intent];
          return (
            <li key={intent} className="flex items-start gap-3 px-5 py-3.5 text-[0.8125rem]">
              <span aria-hidden className="mt-1.5 size-2.5 shrink-0 rounded-sm" style={{ backgroundColor: INTENT_COLOR[intent] }} />
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium text-ink">{INTENT_LABEL[intent]}</p>
                <p className="text-ink-soft">
                  {help.text} For example “{help.example}”.
                </p>
                <p className="mt-0.5 text-ink-soft">
                  <span className="font-medium text-ink">Make:</span> {help.page!.charAt(0).toLowerCase() + help.page!.slice(1)}.
                </p>
              </div>
              {known && (
                <div className="shrink-0 text-end">
                  <p className="text-lg font-semibold text-ink tabular-nums">{formatNumber(count)}</p>
                  <p className="text-xs text-ink-muted tabular-nums">{formatPercent(count / total, 0)}</p>
                  {count > 0 && (
                    <TextLink href={`/search/keywords?intent=${intent}`}>
                      See them<span className="sr-only">, {INTENT_LABEL[intent]}</span>
                    </TextLink>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ul>
      {known && rest.length > 0 && (
        <div className="flex flex-wrap gap-x-5 gap-y-1.5 border-t border-line px-5 py-3 text-[0.8125rem]">
          <p id="intent-rest" className="text-ink-soft">The rest:</p>
          <ul aria-labelledby="intent-rest" className="flex flex-wrap gap-x-5 gap-y-1.5">
            {rest.map((name) => (
              <li key={name} className="flex items-center gap-2">
                <span aria-hidden className="size-2.5 shrink-0 rounded-sm" style={{ backgroundColor: INTENT_COLOR[name] }} />
                <span className="text-ink-soft">{INTENT_LABEL[name]}</span>
                <span className="font-medium text-ink tabular-nums">{formatNumber(data.byIntent[name])}</span>
                <span className="text-xs text-ink-muted tabular-nums">{formatPercent(data.byIntent[name] / total, 0)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {known && (
        <p className="border-t border-line px-5 py-3 text-xs text-ink-muted">
          {data.manual > 0 && `${formatCount(data.manual, "keywords")} set by hand, which ZoiQuest never overwrites. `}
          {data.lastRun && `Last looked at ${formatDateTime(data.lastRun.at)}. `}
          Open a keyword to see why it got its intent, or to change it.
        </p>
      )}
    </Card>
  );
}

// Keywords to decide by hand -----------------------------------------------------------------------

type Queue = (typeof REST)[number];
const WHY: Record<Queue, string> = {
  ambiguous: "Their words fit more than one intent about equally. Pick the one you mean.",
  unknown: "None of the rules knows their words. Set the intent if you know it, or leave them.",
  unclassified: "ZoiQuest has not looked at these yet. Classify them above, or set them here.",
};

/** Listed at first: enough to start with, without pushing the rest of the page away. */
const FIRST = 10;

/** Keywords the rules could not decide. */
function ReviewQueue({ counts }: { counts: Record<string, number> }) {
  const path = useProjectPath();
  const waiting = REST.filter((queue) => (counts[queue] ?? 0) > 0);
  const [chosen, setChosen] = useState<Queue | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [more, setMore] = useState(false);
  const [open, setOpen] = useState(false);
  const which = waiting.find((queue) => queue === chosen) ?? waiting[0];
  // Keywords that only wait for the button above are listed when asked for.
  const optional = waiting.length === 1 && which === "unclassified";
  const shown = which && (open || !optional);
  const page = useProjectQuery<Page<KeywordRow>>(shown ? `/keywords?intent=${which}&limit=50` : null);
  const correct = useSearchAction();
  if (!which) {
    return (
      <Card>
        <CardHeader title="Keywords to decide yourself" />
        <EmptyNote title="Nothing is waiting for you">Every keyword has an intent.</EmptyNote>
        {done && <div className="px-5 pb-4"><ActionResult error={null} success={done} /></div>}
      </Card>
    );
  }
  return (
    <Card>
      {optional ? (
        <CardHeader title="Set them by hand" description="Only if you want to: choose yourself what the searchers of a keyword want.">
          <Button size="sm" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? "Hide the keywords" : "Show the keywords"}
          </Button>
        </CardHeader>
      ) : (
        <CardHeader title="Keywords to decide yourself" description={WHY[which]}>
          <ViewTabs
            label="Which keywords"
            value={which}
            options={waiting.map((value) => ({ value, label: INTENT_LABEL[value], count: counts[value] }))}
            onChange={(next) => {
              setChosen(next);
              setMore(false);
            }}
          />
        </CardHeader>
      )}
      {(correct.error || done) && (
        <div className="px-5 pb-3">
          <ActionResult error={correct.error} success={done} />
        </div>
      )}
      {shown && (
        <SearchView part query={page} label="these keywords">
          {(data) => (
            <>
              <ul className="divide-y divide-line border-t border-line">
                {data.items.slice(0, more ? undefined : FIRST).map((k) => (
                  <li key={k.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-5 py-2 text-[0.8125rem]">
                    <TextLink href={`/search/keywords/${k.id}`}>{k.text}</TextLink>
                    <Choice
                      aria-label={`Intent of ${k.text}`}
                      value=""
                      empty="Choose the intent"
                      disabled={correct.isPending}
                      options={INTENTS.filter((intent) => intent !== "ambiguous" && intent !== which).map((value) => ({ value, label: INTENT_LABEL[value] }))}
                      onChange={(intent) => {
                        if (!intent) return;
                        setDone(null);
                        correct.mutate(
                          { path: path(`/keywords/${k.id}/intent`), body: { intent } },
                          { onSuccess: () => setDone(`“${k.text}” is set to ${INTENT_LABEL[intent]}. ZoiQuest will not overwrite it.`) },
                        );
                      }}
                      className="h-8 w-52 text-[0.8125rem]"
                    />
                  </li>
                ))}
              </ul>
              {!more && data.items.length > FIRST && (
                <div className="border-t border-line px-5 py-3">
                  <Button size="sm" onClick={() => setMore(true)}>
                    Show {data.total === null || data.total > data.items.length ? "the first" : "all"} {formatNumber(data.items.length)}
                  </Button>
                </div>
              )}
              {more && data.total !== null && data.total > data.items.length && (
                <p className="border-t border-line px-5 py-3 text-[0.8125rem] text-ink-soft">
                  These are the first {formatNumber(data.items.length)} of {formatNumber(data.total)}.{" "}
                  <TextLink href={`/search/keywords?intent=${which}`} inline>See all of them</TextLink>, to set several at once.
                </p>
              )}
            </>
          )}
        </SearchView>
      )}
    </Card>
  );
}

function HowItWorks({ data }: { data: IntentOverview }) {
  return (
    <Details summary="How ZoiQuest works it out">
      <div className="space-y-4">
        <div className="max-w-[75ch] space-y-2 text-ink-soft">
          <p>
            It looks for words that show what the searcher wants, such as “how to” or “buy”. Each one adds weight to an intent, and the intent with the most weight wins. If the first two are close, the
            keyword is left for you to decide. These are fixed rules, not an AI: the same keyword always gets the same answer, and you can read every rule below.
          </p>
          <p>
            The rules know {data.supportedLanguages.map(languageName).join(", ")} words only.
            {data.unsupportedLanguage > 0 && ` ${formatCount(data.unsupportedLanguage, "keywords")} of yours ${data.unsupportedLanguage === 1 ? "is" : "are"} in another language, so ${data.unsupportedLanguage === 1 ? "its intent is" : "their intent is"} left open instead of guessed.`}
          </p>
          <p className="text-xs text-ink-muted">
            Method {data.algorithm}, rules version {data.ruleset}. “Close” means a lead of less than {data.ambiguousBelow} on a scale from 0 to 1.
          </p>
        </div>
        <DataTable
          title="Every rule"
          description="The words each rule looks for, the intent they point to and how much they weigh."
          columns={[
            { key: "words", label: "Words", value: (r) => r.words },
            { key: "intent", label: "Points to", value: (r) => intentLabel(r.intent), facet: true },
            { key: "weight", label: "Weight", numeric: true, value: (r) => r.weight },
            { key: "rule", label: "Rule", from: "md", value: (r) => r.rule, render: (r) => <span className="font-mono text-xs text-ink-soft">{r.rule}</span> },
          ]}
          rows={data.rules}
          rowKey={(r) => r.rule}
          empty="No rules are loaded."
        />
      </div>
    </Details>
  );
}
