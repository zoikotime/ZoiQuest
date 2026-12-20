"use client";

import { EyeOff, Lock } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import type { ReactNode } from "react";
import { EvidenceChip, StatusBadge } from "@/components/evidence/badges";
import { EvidenceLink } from "@/components/evidence/evidence-button";
import { SourceList } from "@/components/evidence/source-status";
import { CopyId, EmptyState, ErrorState, Skeleton, UnavailableState } from "@/components/evidence/states";
import { useConsole } from "@/components/shell/console-provider";
import { NavIcon } from "@/components/shell/nav-icon";
import { useScopedQuery } from "@/components/shell/use-scoped-query";
import { Badge } from "@/components/ui/badge";
import { Drawer } from "@/components/ui/overlay";
import { answersHref } from "@/lib/answers";
import { EVIDENCE_PARAM, showEvidence, type EvidenceRecord } from "@/lib/evidence";
import { formatDateTime, formatNumber } from "@/lib/format";
import { ServiceError } from "@/lib/service";
import { WORKSPACES } from "@/lib/workspaces";
import { evidenceFetcher } from "./service";

/** One inspector for the whole console. It shows the record named in the address. */
export function EvidenceInspector() {
  const id = useSearchParams().get(EVIDENCE_PARAM);
  return (
    <Drawer
      title="Evidence Inspector"
      description="The same record opens from every page. All content is synthetic."
      open={Boolean(id)}
      onOpenChange={(open) => !open && showEvidence(null)}
      className="max-w-xl"
    >
      {id && <Content key={id} id={id} />}
    </Drawer>
  );
}

function Content({ id }: { id: string }) {
  const { data, error, refetch } = useScopedQuery(`evidence:${id}`, evidenceFetcher(id));
  if (error) {
    const known = error instanceof ServiceError;
    return (
      <ErrorState
        title="This evidence could not be loaded"
        message={known ? error.message : "The response did not match the expected format."}
        requestId={known ? error.requestId : undefined}
        onRetry={() => void refetch()}
      />
    );
  }
  if (!data) {
    return (
      <div role="status" className="space-y-4">
        <span className="sr-only">Loading the evidence record</span>
        <Skeleton className="h-6 w-4/5" />
        <Skeleton className="h-5 w-2/5" />
        <Skeleton className="h-24 w-full" />
        <Skeleton className="h-40 w-full" />
      </div>
    );
  }
  if (data.kind === "empty") return <EmptyState title={data.title} reason={data.reason} requestId={data.requestId} />;
  if (data.kind === "unavailable") {
    return <UnavailableState status={data.status} title={data.title} reason={data.reason} requestId={data.requestId} />;
  }
  return <RecordView record={data.record} />;
}

function RecordView({ record }: { record: EvidenceRecord }) {
  const { scope, catalog } = useConsole();
  const market = catalog.markets.find((m) => m.value === scope.market)!.label;
  const outside = record.markets.length > 0 && !record.markets.includes(market);
  const { count, collected } = record;
  return (
    <article aria-label={record.title} className="space-y-6">
      <div>
        <h3 className="text-lg leading-6 font-semibold text-balance">{record.title}</h3>
        <div className="mt-2.5 flex flex-wrap items-center gap-2">
          <StatusBadge status={record.status} />
          {record.evidenceClass && <EvidenceChip evidenceClass={record.evidenceClass} />}
          <CopyId id={record.id} />
        </div>
        {outside && (
          <p className="mt-3 rounded-md border border-line-strong bg-sunken px-3 py-2 text-ink-soft">
            This record is from {record.markets.join(" and ")}. The page is set to {market}.
          </p>
        )}
      </div>

      {record.access === "HIDDEN" ? (
        <Section title="The content of this record is hidden">
          <HiddenList items={record.hidden} />
        </Section>
      ) : (
        <>
          <Section title="What was observed">
            <p className="text-ink-soft">{record.summary}</p>
            {record.excerpt && (
              <figure className="mt-3 rounded-md border border-line bg-sunken p-3.5">
                <figcaption className="text-xs font-medium text-ink-muted">{record.excerpt.label}</figcaption>
                <blockquote className="mt-1 break-words">{record.excerpt.text}</blockquote>
              </figure>
            )}
            <Rows className="mt-3" rows={record.facts.map((f) => [f.term, f.value])} />
          </Section>
          <Section title="Evidence against it">
            <p className="text-ink-soft">{record.counterEvidence}</p>
          </Section>
          {record.access === "PARTLY_HIDDEN" && (
            <Section title="Hidden from this record">
              <HiddenList items={record.hidden} />
            </Section>
          )}
        </>
      )}

      <Section title="Limits">
        <ul className="list-disc space-y-1 ps-5 text-ink-soft">
          {record.limits.map((limit) => (
            <li key={limit}>{limit}</li>
          ))}
        </ul>
      </Section>

      <Section title="Scope and collection">
        <Rows
          rows={[
            ["Source", record.sourceName],
            ["Amount", count ? `${formatNumber(count.value)} ${count.unit}` : "Not shown"],
            ["First collected", collected ? formatDateTime(collected.from) : "Not collected"],
            ["Last collected", collected ? formatDateTime(collected.to) : "Not collected"],
            ["Markets", record.markets.join(", ") || "Not split by market"],
            ["Engines", record.engines.join(", ") || "Not an AI answer"],
          ]}
        />
        {record.hasAnswers && !outside && (
          <p className="mt-3 text-ink-soft">
            <Link
              href={answersHref({ filters: { record: record.id } })}
              className="font-medium text-cobalt-deep underline-offset-4 hover:underline"
            >
              Read its answers
            </Link>
            . The list follows the Period and Engine set on the page.
          </p>
        )}
      </Section>

      <Section title="How it was produced">
        <ol className="space-y-2.5">
          {record.provenance.map(({ step, detail }) => (
            <li key={step} className="border-s-2 border-line-strong ps-3">
              <p className="text-xs text-ink-muted">{step}</p>
              <p>{detail}</p>
            </li>
          ))}
        </ol>
      </Section>

      <Section title="Source status now">
        <SourceList sources={record.sources} />
      </Section>

      {record.related.length > 0 && (
        <Section title="Related evidence">
          <ul className="space-y-2.5">
            {record.related.map((item) => (
              <li key={item.id}>
                <EvidenceLink id={item.id}>{item.title}</EvidenceLink>
                <p className="text-xs text-ink-muted">{item.relation}</p>
              </li>
            ))}
          </ul>
        </Section>
      )}

      <Section title="Used in">
        <ul className="flex flex-wrap gap-2">
          {record.usedIn.map((area) => (
            <li key={area}>
              <Link
                href={WORKSPACES[area].href}
                className="inline-flex min-h-8 items-center gap-1.5 rounded-md border border-line-strong px-2.5 text-[0.8125rem] font-medium hover:bg-sunken"
              >
                <NavIcon name={WORKSPACES[area].icon} className="size-3.5 text-ink-muted" />
                {WORKSPACES[area].short}
              </Link>
            </li>
          ))}
        </ul>
      </Section>

      <p className="flex gap-2 border-t border-line pt-4 text-xs text-ink-muted">
        <Lock className="mt-0.5 size-3.5 shrink-0" aria-hidden />
        Private to this organization. Sharing and export are not available.
      </p>
    </article>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h4 className="mb-1.5 font-semibold">{title}</h4>
      {children}
    </section>
  );
}

function HiddenList({ items }: { items: { what: string; reason: string }[] }) {
  return (
    <ul className="space-y-2.5 rounded-md border border-line-strong bg-sunken p-3.5">
      {items.map((item) => (
        <li key={item.what}>
          <p className="flex flex-wrap items-center gap-2 font-medium">
            <Badge tone="critical"><EyeOff aria-hidden /> Hidden</Badge> {item.what}
          </p>
          <p className="mt-0.5 text-ink-soft">{item.reason}</p>
        </li>
      ))}
    </ul>
  );
}

function Rows({ rows, className }: { rows: [string, string][]; className?: string }) {
  return (
    <dl className={className}>
      {rows.map(([term, value]) => (
        <div key={term} className="flex justify-between gap-6 border-t border-line py-2 last:border-b">
          <dt className="text-ink-muted">{term}</dt>
          <dd className="min-w-0 text-end font-medium break-words">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
