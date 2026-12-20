import type { ReactNode } from "react";
import Link from "next/link";
import { EmptyState, ErrorState, StatusSkeleton, UnavailableState } from "@/components/evidence/states";
import { Button } from "@/components/ui/button";
import { ServiceError } from "@/lib/service";
import type { UiStatus } from "@/lib/status";
import { cn } from "@/lib/utils";

interface Blocked {
  kind: "empty" | "unavailable";
  title: string;
  reason: string;
  requestId: string;
  status?: UiStatus;
}

/** Shows the right state for a page's data: loading, error, empty, blocked or ready. */
export function QueryView<Data extends { kind: "ready" } | Blocked>({
  query,
  label,
  children,
}: {
  query: { data?: Data; error: Error | null; isPlaceholderData: boolean; refetch: () => unknown };
  label: string;
  children: (data: Extract<Data, { kind: "ready" }>) => ReactNode;
}) {
  const { data, error, isPlaceholderData, refetch } = query;
  if (error) {
    const known = error instanceof ServiceError;
    return (
      <ErrorState
        message={known ? error.message : "The response did not match the expected format."}
        requestId={known ? error.requestId : undefined}
        onRetry={() => void refetch()}
      />
    );
  }
  if (!data) return <StatusSkeleton label={label} />;
  if (data.kind !== "ready") {
    const { kind, title, reason, requestId, status } = data as Blocked;
    const actions = (
      <Button asChild>
        <Link href="/connections-rights">Go to Connections & Rights</Link>
      </Button>
    );
    return kind === "empty" ? (
      <EmptyState title={title} reason={reason} requestId={requestId} actions={actions} />
    ) : (
      <UnavailableState status={status ?? "UNAVAILABLE"} title={title} reason={reason} requestId={requestId} actions={actions} />
    );
  }
  return (
    <div aria-busy={isPlaceholderData} className={cn("transition-opacity", isPlaceholderData && "opacity-55")}>
      {children(data as Extract<Data, { kind: "ready" }>)}
    </div>
  );
}
