import { Unplug } from "lucide-react";
import type { ReactNode } from "react";
import { PageHeader } from "@/components/shell/page-header";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { WORKSPACES, type WorkspaceId } from "@/lib/workspaces";

/** The layout every core workspace shares: header, real status, content, plan. */
export function WorkspaceFrame({
  id,
  page,
  actions,
  children,
}: {
  id: WorkspaceId;
  /** For a page inside the workspace. `parent` adds a link back to its list. */
  page?: { title: string; description: string; parent?: boolean };
  actions?: ReactNode;
  children: ReactNode;
}) {
  const workspace = WORKSPACES[id];
  return (
    <>
      <PageHeader
        title={page?.title ?? workspace.name}
        description={page?.description ?? workspace.description}
        parent={page?.parent}
        status={
          <>
            <Badge tone="info">In development</Badge>
            <Badge tone="modeled">Synthetic example</Badge>
          </>
        }
        actions={actions}
      />
      <div className="flex gap-3 rounded-card border border-line-strong bg-sunken px-4 py-3">
        <Unplug className="mt-0.5 size-4 shrink-0 text-ink-muted" aria-hidden />
        <p className="max-w-[110ch] text-ink-soft">
          <strong className="font-semibold text-ink">No real data is connected.</strong> It needs: {workspace.needs}. Release
          stage {workspace.gate}
          {workspace.gateProposed && ", proposed"}.
        </p>
      </div>
      {children}
      {!page && workspace.planned.length > 0 && (
        <Card>
          <CardHeader title="Still to be built" description="Approved for this workspace, and not available yet" />
          <ul className="grid gap-x-8 gap-y-4 border-t border-line p-5 sm:grid-cols-2 xl:grid-cols-4">
            {workspace.planned.map(([name, purpose]) => (
              <li key={name}>
                <p className="flex flex-wrap items-center gap-2 font-medium">
                  {name} <Badge>Planned</Badge>
                </p>
                <p className="mt-0.5 text-[0.8125rem] text-ink-soft">{purpose}</p>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </>
  );
}
