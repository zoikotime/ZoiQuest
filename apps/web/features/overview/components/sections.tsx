import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { NavIcon } from "@/components/shell/nav-icon";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { formatDateTime } from "@/lib/format";
import type { Tone } from "@/lib/status";
import { WORKSPACES } from "@/lib/workspaces";
import type { Activity, Insight, Source } from "../schema";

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
                    <li key={item.area}>
                      <Link href={href} className="group flex gap-2.5 rounded">
                        <NavIcon name={icon} className="mt-0.5 size-4 shrink-0 text-ink-muted" />
                        <span className="text-[0.8125rem]">
                          <span className="font-medium text-cobalt-deep group-hover:underline">{short}</span>
                          <span className="block text-ink-soft">{item.text}</span>
                        </span>
                      </Link>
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

const SOURCE: Record<Source["status"], { label: string; tone: Tone }> = {
  REPORTING: { label: "Reporting", tone: "positive" },
  PARTIAL: { label: "Partial", tone: "caution" },
  RIGHTS_BLOCKED: { label: "Rights blocked", tone: "critical" },
  NOT_CONNECTED: { label: "Not connected", tone: "neutral" },
};

export function SourceHealth({ sources }: { sources: Source[] }) {
  return (
    <Card>
      <CardHeader title="Data coverage and sources" description="Example statuses. No real source is connected.">
        <Link href="/connections-rights" className="inline-flex h-8 items-center gap-1 text-[0.8125rem] font-medium text-cobalt-deep hover:underline">
          Connections & Rights <ArrowRight className="size-3.5 rtl:rotate-180" aria-hidden />
        </Link>
      </CardHeader>
      <div className="relative overflow-x-auto border-t border-line">
        <table className="w-full text-[0.8125rem]">
          <caption className="sr-only">Data sources, their status and coverage</caption>
          <thead className="bg-sunken text-xs text-ink-soft">
            <tr>
              <th scope="col" className="px-5 py-2 text-start font-medium">Source</th>
              <th scope="col" className="hidden px-3 py-2 text-start font-medium sm:table-cell">Coverage</th>
              <th scope="col" className="hidden px-3 py-2 text-start font-medium sm:table-cell">Updated</th>
              <th scope="col" className="px-5 py-2 text-end font-medium">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {sources.map((source) => (
              <tr key={source.id}>
                <th scope="row" className="px-5 py-2 text-start font-medium">
                  {source.name}
                  <span className="block text-xs font-normal text-ink-muted sm:hidden">{source.coverage}</span>
                </th>
                <td className="hidden px-3 py-2 text-ink-soft sm:table-cell">{source.coverage}</td>
                <td className="hidden px-3 py-2 whitespace-nowrap text-ink-soft sm:table-cell">
                  {source.updatedAt ? formatDateTime(source.updatedAt) : "Never"}
                </td>
                <td className="px-5 py-2 text-end">
                  <Badge tone={SOURCE[source.status].tone}>{SOURCE[source.status].label}</Badge>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
