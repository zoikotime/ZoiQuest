"use client";

import { Badge } from "@/components/ui/badge";
import { TextLink } from "@/features/website/ui";
import { formatDate, formatDateTime } from "@/lib/format";
import { GSC_HEALTH, PROPERTY_KIND, nextSyncText, readableDates, recentDaysText, siteCheckText, type GscHealth } from "@/lib/search";
import { Details, Fact, Facts, Notice } from "./ui";

// States an admin can act on in Settings.
const ACT_IN_SETTINGS = new Set<GscHealth["state"]>([
  "not_configured",
  "not_connected",
  "needs_reconnect",
  "grant_expired",
  "not_linked",
  "property_unavailable",
  "failed",
  "not_synced",
  "behind",
]);

/**
 * The state of a project's Search Console data: whether it is set up and connected, how far its synced
 * days reach, the sync waiting or running, the last one that failed, the next automatic sync, the days
 * Google may still revise, and whether the project's website is inside the linked property. `brief`
 * shows the state and any warning, with the rest one click away.
 */
export function ConnectionHealth({ health, brief }: { health: GscHealth; brief?: boolean }) {
  const state = GSC_HEALTH[health.state];
  const site = siteCheckText(health.siteCheck);
  const facts = health.configured && (health.property || health.lastCompletedAt || health.lastFailure) ? <HealthFacts health={health} /> : null;
  return (
    <section aria-label="Search Console connection" className="space-y-3 text-[0.8125rem]">
      <p className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <Badge tone={state.tone}>{state.label}</Badge>
        <span className="text-ink-soft">{readableDates(health.message)}</span>
      </p>
      {site && health.siteCheck.state !== "inside" && <Notice tone={health.siteCheck.state === "outside" ? "caution" : "neutral"}>{site}</Notice>}
      {facts && (brief ? <Details summary="Connection details">{facts}</Details> : facts)}
      {ACT_IN_SETTINGS.has(health.state) && (
        <p>
          <TextLink href="/search/settings?tab=search-console">Search Console settings</TextLink>
        </p>
      )}
    </section>
  );
}

function HealthFacts({ health }: { health: GscHealth }) {
  const { property, expectedThrough } = health;
  const recent = recentDaysText(health.recentDays);
  const next = nextSyncText(health);
  return (
    <Facts>
      {property && (
        <>
          <Fact label="Property">
            {property.siteUrl} <span className="text-ink-muted">({PROPERTY_KIND[property.kind]})</span>
          </Fact>
          <Fact label="Figures up to">
            {property.syncedThrough ? formatDate(property.syncedThrough) : <span className="text-ink-muted">No day read yet</span>}
            <span className="text-ink-muted">
              {property.syncedThrough === expectedThrough
                ? ", the last full day in California, whose days Google counts by"
                : `; the last full day in California, whose days Google counts by, is ${formatDate(expectedThrough)}`}
            </span>
          </Fact>
        </>
      )}
      {health.lastCompletedAt && <Fact label="Last sync">{formatDateTime(health.lastCompletedAt)}</Fact>}
      {health.lastFailure && (
        <Fact label="Last failed sync">
          {formatDateTime(health.lastFailure.at)}
          {health.lastFailure.error && <span className="block text-ink-muted">{readableDates(health.lastFailure.error)}</span>}
        </Fact>
      )}
      {property && (
        <Fact label="Next sync">
          {next ?? <span className="text-ink-muted">{property.autoSync ? "None until the connection works again" : "Daily sync is off for this property"}</span>}
        </Fact>
      )}
      {recent && <Fact label="Google may still revise">{recent}</Fact>}
      {health.siteCheck.state === "inside" && <Fact label="Your website">{siteCheckText(health.siteCheck)}</Fact>}
    </Facts>
  );
}
