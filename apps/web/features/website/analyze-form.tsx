"use client";

import { Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/select";
import { formatNumber } from "@/lib/format";
import { PURPOSE, publicAvailabilityText, type PublicAvailability, type StartedAnalysis } from "@/lib/website";
import { crawlHref } from "./crawl-frame";
import { useOrganization, useZqAction } from "./hooks";
import { ActionResult, inputClass } from "./ui";

const PAGE_CHOICES = [10, 25, 50, 100, 250, 500, 1000];

/**
 * Analyse a website from its address: the site is registered as a public analysis (never as the
 * organization's own) and crawled at once; the report opens and fills in as the crawl runs.
 */
export function AnalyzeForm({ availability, compact = false }: { availability: PublicAvailability; compact?: boolean }) {
  const { isAdmin } = useOrganization();
  const router = useRouter();
  const [url, setUrl] = useState("");
  const [purpose, setPurpose] = useState(availability.purposes.includes("market_research") ? "market_research" : (availability.purposes[0] ?? ""));
  const choices = PAGE_CHOICES.filter((n) => n <= availability.firstCrawlMaxPages);
  const [pages, setPages] = useState(String(choices.includes(50) ? 50 : (choices.at(-1) ?? availability.firstCrawlMaxPages)));
  const [confirmed, setConfirmed] = useState(false);
  const start = useZqAction<{ url: string; purpose: string; confirmLawfulPurpose: boolean; maxPages: number }, StartedAnalysis>("/analyses");
  const usable = isAdmin && availability.enabled;
  const note =
    availability.scope === "development_public_sites"
      ? "Development setting: real public websites can be analysed from this computer. Public analysis stays off in production until the legal review is complete."
      : availability.scope === "local_test_sites_only"
        ? `Development environment: only configured local test sites can be analysed. ${publicAvailabilityText(availability) ?? ""}`
        : !availability.enabled
          ? (publicAvailabilityText(availability) ?? "Public analysis of third-party websites is not available.")
          : null;
  return (
    <form
      aria-label="Analyze a website"
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        start.mutate(
          { url: url.trim(), purpose, confirmLawfulPurpose: confirmed, maxPages: Number(pages) },
          { onSuccess: (result) => router.push(crawlHref(result.site.id, result.crawl.id)) },
        );
      }}
    >
      <div className="flex flex-col gap-2 sm:flex-row">
        <label className="min-w-0 flex-1">
          <span className="sr-only">Website address</span>
          <input
            type="text"
            inputMode="url"
            autoComplete="url"
            required
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="Enter a website, such as example.com"
            className={`${inputClass} h-11 text-base`}
            disabled={!usable}
          />
        </label>
        <Button type="submit" variant="primary" className="h-11 px-5" disabled={!usable || !confirmed || !url.trim() || start.isPending}>
          <Search aria-hidden /> {start.isPending ? "Checking the site" : "Analyze website"}
        </Button>
      </div>
      <div className={compact ? "grid gap-3 sm:grid-cols-2" : "grid gap-3 sm:grid-cols-[1fr_12rem]"}>
        <div className="grid gap-1 text-[0.8125rem] text-ink-soft">
          <span aria-hidden>Purpose</span>
          <Select label="Purpose of the analysis" value={purpose} options={availability.purposes.map((value) => ({ value, label: PURPOSE[value] ?? value }))} onChange={setPurpose} className="w-full" />
        </div>
        <div className="grid gap-1 text-[0.8125rem] text-ink-soft">
          <span aria-hidden>Pages to read</span>
          <Select
            label="Pages to read"
            value={pages}
            options={choices.map((n) => ({ value: String(n), label: `Up to ${formatNumber(n)}` }))}
            onChange={setPages}
            className="w-full"
          />
        </div>
      </div>
      <label className="flex items-start gap-2 text-[0.8125rem] text-ink-soft">
        <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} className="mt-0.5" disabled={!usable} />
        I confirm the organization has a lawful purpose for this analysis, and that it does not claim to own this website.
      </label>
      {note && (
        <p role="status" className="rounded-md bg-amber-wash px-3 py-2 text-[0.8125rem] text-amber-deep">
          {note}
        </p>
      )}
      {!isAdmin && <p className="text-[0.8125rem] text-ink-muted">Only an admin of the organization can start an analysis.</p>}
      <p className="text-xs text-ink-muted">
        ZoiQuest follows robots.txt, waits at least {formatNumber(availability.minDelayMs)} ms between requests to the site, reads only public pages,
        and identifies itself as {availability.userAgent.split(" ")[0]}.
      </p>
      <ActionResult error={start.error} />
    </form>
  );
}
