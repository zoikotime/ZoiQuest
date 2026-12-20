"use client";

import { useState, type ReactNode } from "react";
import { EvidenceChip } from "@/components/evidence/badges";
import { EvidenceButton } from "@/components/evidence/evidence-button";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Drawer } from "@/components/ui/overlay";
import { formatNumber } from "@/lib/format";
import type { Recommendation } from "@/lib/recommendation";
import type { Tone } from "@/lib/status";
import { WORKSPACES } from "@/lib/workspaces";

const ROUTE: Record<Recommendation["route"], { label: string; detail: string }> = {
  A1: { label: "Site change", detail: "A reversible change to a customer-owned asset. It needs separate approval of the exact change." },
  A2: { label: "External action proposal", detail: "An external action. It needs opt-in and separate approval." },
  INVESTIGATE: { label: "Investigate first", detail: "The evidence does not support an action yet." },
};
const GRADE: Record<Recommendation["priority"]["evidence"], Tone> = { Reviewed: "positive", Mixed: "caution", Low: "neutral" };
const stateTone = (state: string): Tone => (state === "Awaiting review" ? "info" : "neutral");

/** A ranked list that shows every input behind its order. */
export function Recommendations({
  title,
  items,
  rankingRule,
  children,
}: {
  title: string;
  items: Recommendation[];
  rankingRule: string;
  children?: ReactNode;
}) {
  const [open, setOpen] = useState<Recommendation | null>(null);
  return (
    <Card>
      <CardHeader title={title} description={rankingRule}>{children}</CardHeader>
      {items.length === 0 ? (
        <p className="border-t border-line px-5 py-8 text-center text-ink-soft">
          There are no recommendations, because there is no evidence to base them on.
        </p>
      ) : (
        <>
          <div aria-hidden className="hidden grid-cols-[1fr_6rem_7.5rem_5rem_5rem_10rem] gap-4 border-t border-line bg-sunken px-5 py-2 text-xs font-medium text-ink-soft lg:grid">
            <span>Finding</span>
            <span>Evidence</span>
            <span>Possible impact</span>
            <span>Urgency</span>
            <span>Effort</span>
            <span>Depends on</span>
          </div>
          <ol className="divide-y divide-line border-t border-line">
            {items.map((item) => (
              <li key={item.id}>
                <button
                  type="button"
                  onClick={() => setOpen(item)}
                  className="grid w-full gap-x-4 gap-y-2 px-5 py-3 text-start hover:bg-sunken lg:grid-cols-[1fr_6rem_7.5rem_5rem_5rem_10rem] lg:items-center"
                >
                  <span className="min-w-0">
                    <span className="block font-medium">{item.finding}</span>
                    <span className="block text-xs text-ink-muted">
                      {item.type}. {formatNumber(item.evidenceCount)} {item.evidenceUnit}. {item.caveat}.
                    </span>
                  </span>
                  <span className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[0.8125rem] lg:contents">
                    <span><Badge tone={GRADE[item.priority.evidence]}><Sr>Evidence: </Sr>{item.priority.evidence}</Badge></span>
                    <Input name="Impact" value={item.priority.impact ?? "Not estimated"} />
                    <Input name="Urgency" value={item.priority.urgency} />
                    <Input name="Effort" value={item.priority.effort} />
                    <Input name="Depends on" value={item.priority.dependsOn} />
                  </span>
                </button>
              </li>
            ))}
          </ol>
        </>
      )}
      <Drawer title={open?.finding ?? ""} description={open?.id} open={open !== null} onOpenChange={(next) => !next && setOpen(null)}>
        {open && <Detail item={open} />}
      </Drawer>
    </Card>
  );
}

const Sr = ({ children }: { children: ReactNode }) => <span className="sr-only">{children}</span>;

/** Named on small screens, where the column headings are hidden. */
function Input({ name, value }: { name: string; value: string }) {
  return (
    <span className="text-ink-soft">
      <span className="text-ink-muted lg:sr-only">{name}: </span>
      {value}
    </span>
  );
}

function Detail({ item }: { item: Recommendation }) {
  const { priority } = item;
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2">
        <Badge>{WORKSPACES[item.area].short}</Badge>
        {item.evidenceClass && <EvidenceChip evidenceClass={item.evidenceClass} />}
        <Badge tone={GRADE[priority.evidence]}>{priority.evidence} evidence</Badge>
        <Badge tone={stateTone(item.state)}>{item.state}</Badge>
      </div>
      {[
        ["What was observed", item.observed],
        ["Another possible explanation", item.alternative],
        ["Evidence against it", item.counterEvidence],
        [ROUTE[item.route].label, ROUTE[item.route].detail],
      ].map(([title, text]) => (
        <section key={title}>
          <h3 className="font-semibold">{title}</h3>
          <p className="mt-0.5 text-ink-soft">{text}</p>
        </section>
      ))}
      <div className="flex flex-wrap gap-2">
        {item.evidenceIds.map((id, i, all) => (
          <EvidenceButton key={id} id={id} about={item.finding} label={all.length > 1 ? `View evidence ${i + 1} of ${all.length}` : undefined} />
        ))}
      </div>
      <dl className="divide-y divide-line border-y border-line">
        {[
          ["Evidence", `${formatNumber(item.evidenceCount)} ${item.evidenceUnit}`],
          ["Source", item.evidenceSource],
          ["Limit", item.caveat],
          ["Possible impact", priority.impact ?? "Not estimated"],
          ["Basis for impact", priority.impactBasis],
          ["Urgency", priority.urgency],
          ["Effort", priority.effort],
          ["Depends on", priority.dependsOn],
        ].map(([term, value]) => (
          <div key={term} className="flex justify-between gap-6 py-2.5">
            <dt className="text-ink-muted">{term}</dt>
            <dd className="text-end font-medium">{value}</dd>
          </div>
        ))}
      </dl>
      <div>
        <Button variant="primary" disabled>Propose change</Button>
        <p className="mt-2 text-xs text-ink-muted">Not yet available. Planned for release stage G3.</p>
      </div>
    </div>
  );
}
