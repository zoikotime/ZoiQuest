import Link from "next/link";
import { EvidenceLink } from "@/components/evidence/evidence-button";
import { NavIcon } from "@/components/shell/nav-icon";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { formatDateTime } from "@/lib/format";
import type { Tone } from "@/lib/status";
import { WORKSPACES } from "@/lib/workspaces";
import type { Activity, Insight } from "../schema";

/** Findings backed by two or more areas. Each piece of evidence has its own link. */
export function Insights({ insights }: { insights: Insight[] }) {
  return (
    <Card>
      <CardHeader title="What connects across sources" description="Shown only when at least two areas support the same finding" />
      {insights.length === 0 ? (
        <p className="border-t border-line px-5 py-8 text-center text-ink-soft">
          No finding has enough evidence from two areas in this scope.
        </p>
      ) : (
        <ul className="grid divide-y divide-line border-t border-line lg:grid-flow-col lg:auto-cols-fr lg:divide-x lg:divide-y-0">
          {insights.map((insight) => (
            <li key={insight.id} className="flex flex-col p-5">
              <h3 className="font-semibold text-balance">{insight.title}</h3>
              <ul className="mt-3 space-y-2.5">
                {insight.evidence.map((item) => {
                  const { icon, short, href } = WORKSPACES[item.area];
                  return (
                    <li key={item.area} className="flex gap-2.5 text-[0.8125rem]">
                      <NavIcon name={icon} className="mt-1 size-4 shrink-0 text-ink-muted" />
                      <div>
                        <Link href={href} className="inline-flex min-h-6 items-center text-ink-muted hover:underline">{short}</Link>
                        <EvidenceLink id={item.evidenceId} className="block">{item.text}</EvidenceLink>
                      </div>
                    </li>
                  );
                })}
              </ul>
              <p className="mt-auto pt-4 text-xs text-ink-muted">{insight.caveat}</p>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

const ACTIVITY: Record<Activity["status"], { label: string; tone: Tone }> = {
  COMPLETED: { label: "Completed", tone: "positive" },
  PARTIAL: { label: "Partial", tone: "caution" },
  FAILED: { label: "Failed", tone: "critical" },
  BLOCKED: { label: "Blocked", tone: "critical" },
};

export function RecentActivity({ items }: { items: Activity[] }) {
  return (
    <Card>
      <CardHeader title="Recent activity" description="Synthetic examples. No real job has run." />
      {items.length === 0 ? (
        <p className="border-t border-line px-5 py-8 text-center text-ink-soft">Nothing has run in this area yet.</p>
      ) : (
        <ol className="divide-y divide-line border-t border-line">
          {items.map((item) => (
            <li key={item.id} className="flex gap-3 px-5 py-2.5">
              <NavIcon name={WORKSPACES[item.area].icon} className="mt-0.5 size-4 shrink-0 text-ink-muted" />
              <div className="min-w-0 flex-1">
                <p className="font-medium">{item.title}</p>
                <p className="text-xs text-ink-muted">
                  {item.detail}. <time dateTime={item.at}>{formatDateTime(item.at)}</time>
                </p>
              </div>
              <span><Badge tone={ACTIVITY[item.status].tone}>{ACTIVITY[item.status].label}</Badge></span>
            </li>
          ))}
        </ol>
      )}
    </Card>
  );
}
