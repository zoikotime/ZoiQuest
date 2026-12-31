"use client";

import { ChevronDown, ExternalLink, RefreshCw } from "lucide-react";
import { DropdownMenu } from "radix-ui";
import { useState, type ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ActionResult } from "@/features/website/ui";
import { formatCount, formatDate, formatDateTime, formatNumber } from "@/lib/format";
import { GSC_STATUS, PROPERTY_KIND, SYNC_ASKED, accessText, askedSyncText, gscProblemText, syncText, type GscOverview, type GscProperty, type GscSync, type Project } from "@/lib/search";
import { waitingText } from "@/lib/waiting";
import { useSearchAction, useSearchQuery } from "./hooks";
import { ADMIN_ONLY, ConfirmByName, DANGER, Details, Fact, Facts, Folded, MENU_ITEM, Notice, RunBadge, SearchView } from "./ui";

const inProgress = (sync: GscSync) => sync.status === "queued" || sync.status === "running";

/** The organization's Search Console connection, read again every few seconds while a sync waits or runs. */
export const useGsc = () => useSearchQuery<GscOverview>("/gsc", (data) => data.syncs.some(inProgress));

/** Connecting Search Console, choosing the website a project uses, and what was synced. */
export function SearchConsolePanel({ project }: { project: Project | null }) {
  const gsc = useGsc();
  return (
    <SearchView query={gsc} label="the Search Console connection">
      {(data) => (
        <>
          <Connection data={data} />
          {data.properties.length > 0 && <Websites data={data} project={project} />}
          {data.syncs.length > 0 && <SyncHistory data={data} />}
          {data.configured && data.connection?.status !== "active" && <DeleteSynced admin={data.isAdmin} any={data.properties.some((p) => p.rows > 0)} />}
        </>
      )}
    </SearchView>
  );
}

function Connection({ data }: { data: GscOverview }) {
  const connect = useSearchAction<{ authorizationUrl: string; expiresAt: string }>();
  const disconnect = useSearchAction<GscOverview & { revokedAtGoogle: boolean }>();
  const [leaving, setLeaving] = useState(false);
  const status = data.configured ? (data.connection?.status ?? "not_connected") : "not_connected";
  const active = status === "active";
  const again = status === "needs_reconnect";
  const problem = data.configured ? data.connection?.lastErrorCode : null;
  return (
    <Card>
      <CardHeader
        title="Google Search Console"
        description="Google's own free service. It counts how often your website is shown and clicked in Google Search. Connect it, and those figures appear beside your keywords every day."
      >
        <Badge tone={active ? "positive" : again || status === "failed" ? "caution" : "neutral"}>{GSC_STATUS[status] ?? status}</Badge>
      </CardHeader>
      <div className="space-y-4 border-t border-line px-5 py-4 text-[0.8125rem] text-ink-soft">
        {problem && (
          <Notice tone="caution">
            Last problem{data.connection?.lastErrorAt && `, ${formatDateTime(data.connection.lastErrorAt)}`}: {gscProblemText(problem)}
          </Notice>
        )}
        {!data.configured ? (
          <NotSetUp />
        ) : active ? (
          <p>
            Connected{data.connection?.connectedAt && ` since ${formatDateTime(data.connection.connectedAt)}`}. ZoiQuest can only read your figures. It cannot change anything in Search Console.
          </p>
        ) : (
          <div className="space-y-3">
            <p className="font-medium text-ink">{again ? "Connect again so that new figures keep arriving. The figures synced so far are kept." : "Connect in three steps"}</p>
            <ol className="list-decimal space-y-1 ps-5">
              <li>Sign in with the Google account that can open your website in Search Console.</li>
              <li>Allow ZoiQuest to read your figures. It cannot change anything in Search Console.</li>
              <li>You come back to this page. Choose the website to use for your project.</li>
            </ol>
            <Button
              variant="primary"
              disabled={!data.isAdmin || connect.isPending}
              onClick={() =>
                connect.mutate(
                  { path: "/gsc/connect", body: { returnTo: "/search/settings?tab=search-console" } },
                  { onSuccess: (result) => window.location.assign(result.authorizationUrl) },
                )
              }
            >
              <ExternalLink aria-hidden /> {again ? "Reconnect with Google" : "Connect with Google"}
            </Button>
          </div>
        )}
        {data.configured && !data.isAdmin && <Notice>{ADMIN_ONLY} You can still choose which connected website a project uses.</Notice>}
        {active &&
          (leaving ? (
            <Confirm text="Disconnect Search Console? No new figures arrive after that. The ones already synced are kept until you delete them." keep="Stay connected" onKeep={() => setLeaving(false)}>
              <Button size="sm" className={DANGER} disabled={disconnect.isPending} onClick={() => disconnect.mutate({ path: "/gsc/disconnect" }, { onSuccess: () => setLeaving(false) })}>
                {disconnect.isPending ? "Disconnecting…" : "Disconnect"}
              </Button>
            </Confirm>
          ) : (
            data.isAdmin && (
              <Button size="sm" onClick={() => setLeaving(true)}>
                Disconnect…
              </Button>
            )
          ))}
        <ActionResult
          error={connect.error ?? disconnect.error}
          success={
            disconnect.data && !active
              ? disconnect.data.revokedAtGoogle
                ? "Disconnected, and ZoiQuest's access was revoked at Google."
                : "Disconnected. Google could not confirm that it revoked the access, so remove ZoiQuest in your Google account's security settings."
              : null
          }
        />
        <p className="text-xs text-ink-muted">Search Console has no search volume, keyword difficulty or cost per click. Those come from the keyword files you import.</p>
        {data.configured && (
          <Details summary="Connection details">
            <Facts>
              <Fact label="Status">{GSC_STATUS[status] ?? status}</Fact>
              <Fact label="Connected">{data.connection?.connectedAt ? formatDateTime(data.connection.connectedAt) : <span className="text-ink-muted">Never</span>}</Fact>
              <Fact label="Access asked for">Read only ({data.scope.split("/").at(-1)})</Fact>
              <Fact label="Return address">{data.redirectUri}</Fact>
            </Facts>
          </Details>
        )}
      </div>
    </Card>
  );
}

function NotSetUp() {
  return (
    <>
      <p>
        <span className="font-medium text-ink">This ZoiQuest server is not set up for it yet.</span> An administrator does that once, with a free Google OAuth client. No paid Google service is needed. Everything else here works without Search Console. Until it is connected, its figures are shown as not available, never as 0.
      </p>
      <Details summary="How an administrator sets it up">
        <ol className="list-decimal space-y-1 ps-5">
          <li>In Google Cloud, create a project and turn on the Search Console API.</li>
          <li>
            Create an OAuth client of the type “Web application”. Its return address is this console&apos;s own address followed by <code className="wrap-anywhere">/api/search/gsc-callback</code>.
          </li>
          <li>Put the client ID, its secret, the return address and a token key in the API&apos;s local environment file. The example file next to it names each one.</li>
          <li>Restart the API and the Search worker, then come back to this page to connect.</li>
        </ol>
      </Details>
    </>
  );
}

/** Asks once more, in place, before something that takes figures or access away. */
function Confirm({ text, keep, onKeep, children }: { text: string; keep: string; onKeep: () => void; children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-md bg-sunken px-3 py-2.5">
      <span className="me-2 text-ink">{text}</span>
      {children}
      <Button size="sm" variant="ghost" onClick={onKeep}>
        {keep}
      </Button>
    </div>
  );
}

// Websites -----------------------------------------------------------------------------------------

type Run = (path: string, body: object, message: string | null, then?: (result: { id: string }) => void) => void;

const REFRESH = "/gsc/properties/refresh";

function Websites({ data, project }: { data: GscOverview; project: Project | null }) {
  const change = useSearchAction<{ id: string }>();
  const refreshing = change.isPending && change.variables?.path === REFRESH;
  const [message, setMessage] = useState<string | null>(null);
  // The sync asked for here: what is said about it changes as it goes on.
  const [asked, setAsked] = useState<string | null>(null);
  const followed = data.syncs.find((s) => s.id === asked);
  const done = followed ? askedSyncText(followed) : message;
  const run: Run = (path, body, said, then) => {
    setMessage(null);
    setAsked(null);
    change.mutate(
      { path, body },
      {
        onSuccess: (result) => {
          setMessage(said);
          then?.(result);
        },
      },
    );
  };
  const active = data.connection?.status === "active";
  const linked = data.properties.some((p) => p.id === project?.gscPropertyId);
  return (
    <Card>
      <CardHeader
        title="Websites in your Search Console"
        description={project && !linked ? `Find your website and choose “Use for this project” to see its figures in ${project.name}.` : "The websites the connected Google account can open. Google calls them properties."}
      >
        {active && data.isAdmin && (
          <Button size="sm" disabled={change.isPending} onClick={() => run(REFRESH, {}, "The list is up to date.")}>
            <RefreshCw aria-hidden /> {refreshing ? "Refreshing…" : "Refresh the list"}
          </Button>
        )}
      </CardHeader>
      {(change.error || done) && (
        <div className="border-t border-line px-5 py-3">
          <ActionResult error={change.error} success={done} />
        </div>
      )}
      <ul className="divide-y divide-line border-t border-line text-[0.8125rem]" aria-label="Search Console properties">
        {data.properties.map((property) => (
          <Website key={property.id} property={property} data={data} project={project} busy={change.isPending} run={run} onSync={setAsked} />
        ))}
      </ul>
      <div className="space-y-3 border-t border-line px-5 py-4">
        <Details summary="What the two kinds of property cover">
          <p className="max-w-[80ch] text-ink-soft">
            A Domain property covers every address of a domain, with and without www. A URL-prefix property covers only the addresses that start with it. A project&apos;s website must be inside the property it uses, or the figures would not be about that website.
          </p>
        </Details>
        <Details summary="How syncing works">
          <SyncRules data={data} />
        </Details>
      </div>
    </Card>
  );
}

const PERIODS = [
  { days: 28, label: "Sync the last 28 days" },
  { days: 90, label: "Sync the last 90 days" },
  { days: 480, label: "Sync the last 16 months" },
];

function Website({ property, data, project, busy, run, onSync }: { property: GscProperty; data: GscOverview; project: Project | null; busy: boolean; run: Run; onSync: (id: string) => void }) {
  const [stopping, setStopping] = useState(false);
  const { siteUrl: site, selected, available } = property;
  const path = `/gsc/properties/${property.id}`;
  const admin = data.isAdmin;
  const used = project !== null && project.gscPropertyId === property.id;
  const others = property.linkedProjects - (used ? 1 : 0);
  const syncs = data.syncs.filter((s) => s.propertyId === property.id);
  const current = syncs.find(inProgress);
  const failed = !current && syncs[0]?.status === "failed" ? syncs[0] : null;
  const canSync = selected && available && data.connection?.status === "active";
  const first = property.syncedThrough ? "" : " Its first sync starts within a minute while the Search worker is running.";

  const use = () => {
    const link = () => run(`/projects/${project!.id}`, { gscPropertyId: property.id }, `${project!.name} now uses ${site}.${first}`);
    if (selected) link();
    else run(`${path}/select`, { selected: true }, null, link);
  };
  const sync = (days?: number) => run(`${path}/sync`, days ? { days } : {}, SYNC_ASKED, ({ id }) => onSync(id));
  const stop = () => run(`${path}/select`, { selected: false }, `${site} is no longer synced. The figures already synced are kept.`, () => setStopping(false));

  const items: { label: string; onSelect: () => void; disabled?: boolean }[] = [
    ...(admin && canSync ? PERIODS.map(({ days, label }) => ({ label, onSelect: () => sync(days), disabled: Boolean(current) })) : []),
    ...(admin && selected && available
      ? [
          {
            label: property.autoSync ? "Turn off daily sync" : "Turn on daily sync",
            onSelect: () => run(`${path}/auto-sync`, { enabled: !property.autoSync }, `Daily sync is ${property.autoSync ? "off" : "on"} for ${site}.`),
          },
        ]
      : []),
    ...(admin && !selected && available && project ? [{ label: "Sync it without using it here", onSelect: () => run(`${path}/select`, { selected: true }, `${site} is now synced once a day.${first}`) }] : []),
    ...(admin && current ? [{ label: "Stop the sync under way", onSelect: () => run(`/runs/${current.id}/cancel`, {}, `The sync of ${site} was stopped. The days already read are kept.`) }] : []),
    ...(used ? [{ label: "Stop using it for this project", onSelect: () => run(`/projects/${project!.id}`, { clear: ["gscPropertyId"] }, `${project!.name} no longer uses ${site}. Its figures are kept.`) }] : []),
    ...(admin && selected ? [{ label: "Stop syncing it…", onSelect: () => setStopping(true) }] : []),
  ];

  return (
    <li className="space-y-3 px-5 py-4">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 flex-1 basis-72 space-y-0.5">
          <p className="flex flex-wrap items-center gap-2 font-medium text-ink">
            <span className="wrap-anywhere">{site}</span>
            {used && <Badge tone="positive">Used for this project</Badge>}
            {!available && <Badge tone="caution">No longer available</Badge>}
          </p>
          <p className="text-ink-soft">
            {[PROPERTY_KIND[property.kind], accessText(property.permissionLevel), others > 0 ? `used by ${formatCount(others, used ? "other projects" : "projects")}` : null].filter(Boolean).join(" · ")}
          </p>
          <p className="text-ink-soft">
            {[
              property.syncedFrom && property.syncedThrough ? `Synced from ${formatDate(property.syncedFrom)} to ${formatDate(property.syncedThrough)}` : "Not synced yet",
              property.rows > 0 ? `${formatCount(property.rows, "rows")} stored` : null,
              !selected || !available ? null : property.autoSync ? "Daily sync is on" : "Daily sync is off",
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
          {current && (
            <p role="status" className="flex flex-wrap items-center gap-x-2 gap-y-1 pt-1 text-ink">
              <RunBadge status={current.status} />
              {current.progress?.daysTotal
                ? `${formatNumber(current.progress.daysDone ?? 0)} of ${formatNumber(current.progress.daysTotal)} days read so far`
                : current.notBefore
                  ? `Waiting until ${formatDateTime(current.notBefore)}`
                  : (waitingText("search", current) ?? "Waiting for the Search worker")}
            </p>
          )}
          {failed && <p className="pt-1 text-rose-deep">The last sync failed. {failed.error}</p>}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {project && !used && available && (selected || admin) && (
            <Button size="sm" variant={project.gscPropertyId ? undefined : "primary"} disabled={busy} aria-label={`Use for this project: ${site}`} onClick={use}>
              Use for this project
            </Button>
          )}
          {!project && !selected && available && admin && (
            <Button size="sm" variant="primary" disabled={busy} aria-label={`Start syncing: ${site}`} onClick={() => run(`${path}/select`, { selected: true }, `${site} is now synced once a day.${first}`)}>
              Start syncing
            </Button>
          )}
          {canSync && admin && (
            <Button size="sm" disabled={busy || Boolean(current)} aria-label={`Sync now: ${site}`} onClick={() => sync()}>
              Sync now
            </Button>
          )}
          {items.length > 0 && (
            <DropdownMenu.Root modal={false}>
              <DropdownMenu.Trigger asChild>
                <Button size="sm" variant="ghost" disabled={busy} aria-label={`More for ${site}`}>
                  More <ChevronDown className="text-ink-muted" aria-hidden />
                </Button>
              </DropdownMenu.Trigger>
              <DropdownMenu.Portal>
                <DropdownMenu.Content align="end" sideOffset={6} collisionPadding={12} className="z-50 w-64 rounded-card border border-line bg-surface p-1 shadow-float">
                  {items.map((item) => (
                    <DropdownMenu.Item key={item.label} className={`${MENU_ITEM} data-disabled:text-ink-muted`} disabled={item.disabled} onSelect={item.onSelect}>
                      {item.label}
                    </DropdownMenu.Item>
                  ))}
                </DropdownMenu.Content>
              </DropdownMenu.Portal>
            </DropdownMenu.Root>
          )}
        </div>
      </div>
      {stopping && (
        <Confirm
          text={`Stop syncing ${site}?${property.linkedProjects > 0 ? ` ${formatCount(property.linkedProjects, "projects")} will no longer use it.` : ""} The figures already synced are kept.`}
          keep="Keep syncing"
          onKeep={() => setStopping(false)}
        >
          <Button size="sm" className={DANGER} disabled={busy} onClick={stop}>
            Stop syncing
          </Button>
        </Confirm>
      )}
    </li>
  );
}

function SyncRules({ data }: { data: GscOverview }) {
  const { limits, schedule } = data;
  return (
    <ul className="max-w-[80ch] list-disc space-y-1.5 ps-5 text-ink-soft">
      <li>
        A website with daily sync on is read once a day, as soon as the day is over in California, because Search Console counts days in Pacific Time (America/Los_Angeles). The last day over there is {formatDate(schedule.expectedThrough)}. The next one ends at {formatDateTime(schedule.nextDayAt)}.
      </li>
      <li>The first sync reads the last {formatNumber(limits.initialDays)} days. Later ones read every day since.</li>
      <li>
        Each sync also reads the last {formatNumber(limits.resyncDays)} synced days again, and any older day whose figures Google has not called final, because Google may still revise them.
      </li>
      <li>A recent day Google has no figures for yet does not count as synced. The next sync asks for it again.</li>
      <li>
        A sync of a longer period also reads any day missed since the last sync, so the synced days have no gap. While it works back through earlier days, they count as synced only once it reaches the days already synced.
      </li>
      <li>
        A sync reads a few days each turn, and other Search tasks may go between two turns, but one that has waited {formatNumber(schedule.maxWaitMinutes)} minutes goes first. A website has only one sync waiting or running at a time.
      </li>
      <li>Syncs happen only while the Search worker is running.</li>
      <li>
        Up to {formatNumber(limits.rowsPerDay)} rows a day are read for each grouping, and figures older than {formatNumber(limits.retentionDays)} days are not kept.
      </li>
    </ul>
  );
}

// History and deletion -----------------------------------------------------------------------------

function SyncHistory({ data }: { data: GscOverview }) {
  const site = (id: string) => data.properties.find((p) => p.id === id)?.siteUrl ?? "A removed property";
  return (
    <Folded title="Sync history" description="The last times figures were read from Google, newest first.">
      <ul className="divide-y divide-line border-t border-line text-[0.8125rem]" aria-label="Sync history">
        {data.syncs.slice(0, 10).map((sync) => (
          <li key={sync.id} className="flex flex-wrap items-start justify-between gap-x-6 gap-y-1 px-5 py-3">
            <span className="min-w-0 flex-1 basis-72">
              <span className="wrap-anywhere text-ink">{site(sync.propertyId)}</span>
              <span className="block text-ink-muted">{syncText(sync)}</span>
              {sync.error && <span className="block text-rose-deep">{sync.error}</span>}
            </span>
            <span className="flex items-center gap-2 text-ink-muted">
              <RunBadge status={sync.status} />
              {formatDateTime(sync.createdAt)}
            </span>
          </li>
        ))}
      </ul>
    </Folded>
  );
}

/** Offered once disconnected, while there is something to delete; afterwards it says what was deleted. */
function DeleteSynced({ admin, any }: { admin: boolean; any: boolean }) {
  const remove = useSearchAction<{ deletedRows: number }>();
  const deleted = remove.data ? `${formatCount(remove.data.deletedRows, "rows")} of Search Console figures deleted.` : null;
  if (!any) return <ActionResult error={null} success={deleted} />;
  return (
    <Card>
      <CardHeader title="Delete the synced figures" description="Removes every Search Console figure stored for your organization. Your keywords and research stay, and their measured figures become not available. This cannot be undone." />
      <div className="max-w-md space-y-2 border-t border-line px-5 py-4">
        <ConfirmByName
          name="delete"
          action="Delete the synced figures"
          pending={remove.isPending}
          disabledReason={admin ? null : ADMIN_ONLY}
          onConfirm={() => remove.mutate({ path: "/gsc/delete-data", body: { confirm: "delete" } })}
        />
        <ActionResult error={remove.error} />
      </div>
    </Card>
  );
}
