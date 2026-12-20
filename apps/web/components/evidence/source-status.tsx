import { Badge } from "@/components/ui/badge";
import { formatDateTime } from "@/lib/format";
import { SOURCE_STATUS, type Source, type SourceStatus } from "@/lib/source";

export function SourceBadge({ status }: { status: SourceStatus }) {
  return <Badge tone={SOURCE_STATUS[status].tone}>{SOURCE_STATUS[status].label}</Badge>;
}

/** The current state of each source, for narrow places such as a drawer. */
export function SourceList({ sources }: { sources: Source[] }) {
  return (
    <ul className="divide-y divide-line border-y border-line">
      {sources.map((source) => (
        <li key={source.id} className="flex items-start justify-between gap-4 py-2.5">
          <div className="min-w-0">
            <p className="font-medium">{source.name}</p>
            <p className="text-xs text-ink-muted">
              {source.coverage}. {source.updatedAt ? `Updated ${formatDateTime(source.updatedAt)}` : "Never updated"}.
            </p>
          </div>
          <SourceBadge status={source.status} />
        </li>
      ))}
    </ul>
  );
}
