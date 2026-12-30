"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { useOrganization } from "@/features/website/hooks";
import { ActionResult, TextLink } from "@/features/website/ui";
import { formatCount, formatDateTime, formatNumber } from "@/lib/format";
import type { Project, SearchSettings } from "@/lib/search";
import { ProjectGate, SearchFrame, splitTerms } from "./frame";
import { useAddress, useProject, useSearchAction, useSearchQuery } from "./hooks";
import { SearchConsolePanel, useGsc } from "./search-console";
import { SegmentsPanel } from "./segments";
import { ADMIN_ONLY, Choice, ConfirmByName, CountryChoice, Fact, Facts, Field, LANGUAGES, Notice, SearchView, TextInput, ViewTabs, languageName } from "./ui";

type Tab = "project" | "search-console" | "segments" | "limits";
const TABS: { value: Tab; label: string }[] = [
  { value: "project", label: "Project" },
  { value: "search-console", label: "Search Console" },
  { value: "segments", label: "Segments" },
  { value: "limits", label: "Limits" },
];

/** How the Google sign-in ended, by the outcome its return route puts in the address. */
const CALLBACK_MESSAGE: Record<string, string> = {
  connected: "Search Console is connected. Next, find your website below and choose “Use for this project”.",
  denied: "The Google sign-in was cancelled, so nothing was connected.",
  expired: "The sign-in took too long and expired. Start it again.",
  failed: "Google did not complete the connection. The reason is shown below.",
  no_code: "Google sent no authorization, so nothing was connected. Start again.",
  unknown_state: "This sign-in is not valid or was already used. Start again from this page.",
  forbidden: "Only an admin of the organization can connect Search Console.",
  sign_in_unavailable: "Sign-in is not available, so the connection could not be finished.",
  api_unreachable: "The ZoiQuest API did not respond, so the connection could not be finished. Start again.",
};

export function SettingsView() {
  const address = useAddress();
  const { project } = useProject();
  const outcome = address.get("gsc");
  const tab = TABS.find(({ value }) => value === address.get("tab"))?.value ?? (outcome ? "search-console" : "project");
  const [deleted, setDeleted] = useState<string | null>(null);
  return (
    <SearchFrame title="Settings" description="Your project, its connection to Google and how your searches are split." needsProject={false}>
      <ViewTabs label="Settings" value={tab} options={TABS} onChange={(value) => address.set({ tab: value === "project" ? null : value, gsc: null })} />
      {outcome && tab === "search-console" && (
        <div role="status">
          <Notice tone={outcome === "connected" ? "neutral" : "caution"}>{CALLBACK_MESSAGE[outcome] ?? `The connection was not completed (${outcome.replace(/_/g, " ")}).`}</Notice>
        </div>
      )}
      {deleted && tab === "project" && (
        <ActionResult error={null} success={`The project “${deleted}” is deleted.${project ? ` You are in “${project.name}” now.` : ""}`} />
      )}
      {tab === "project" && (
        <ProjectGate>
          {project && (
            <>
              <ProjectSettings key={`settings-${project.id}`} project={project} />
              {/* A key of its own: two parts with one key left an old copy of the first on the page. */}
              <DeleteProject key={`delete-${project.id}`} project={project} onDeleted={() => setDeleted(project.name)} />
            </>
          )}
        </ProjectGate>
      )}
      {tab === "search-console" && <SearchConsolePanel key={project?.id ?? "none"} project={project} />}
      {tab === "segments" && (
        <ProjectGate>
          <SegmentsPanel key={project?.id} />
        </ProjectGate>
      )}
      {tab === "limits" && <Limits />}
    </SearchFrame>
  );
}

function ProjectSettings({ project }: { project: Project }) {
  const gsc = useGsc();
  const save = useSearchAction<Project>();
  const [name, setName] = useState(project.name);
  const [language, setLanguage] = useState(project.language);
  const [country, setCountry] = useState(project.country ?? "");
  const [category, setCategory] = useState(project.category ?? "");
  const [brands, setBrands] = useState(project.brandTerms.join(", "));
  const [site, setSite] = useState(project.siteUrl ?? "");
  const property = gsc.data?.properties.find((p) => p.id === project.gscPropertyId);
  return (
    <Card>
      <CardHeader title="About this project" description={`${formatCount(project.keywordCount, "keywords")}. Created ${formatDateTime(project.createdAt)}.`} />
      <form
        className="space-y-5 border-t border-line px-5 py-5"
        aria-label="About this project"
        onSubmit={(event) => {
          event.preventDefault();
          const clear: string[] = [];
          if (!country) clear.push("country");
          if (!category.trim()) clear.push("category");
          if (!site.trim()) clear.push("siteUrl");
          save.mutate({
            path: `/projects/${project.id}`,
            body: {
              name: name.trim(),
              language,
              country: country || null,
              category: category.trim() || null,
              brandTerms: splitTerms(brands),
              siteUrl: site.trim() || null,
              clear,
            },
          });
        }}
      >
        <div className="grid gap-x-6 gap-y-5 lg:grid-cols-2">
          <Field label="Project name">
            <TextInput required maxLength={120} value={name} onChange={setName} />
          </Field>
          <Field
            label="Your website (optional)"
            hint={
              property
                ? `Must be inside the Search Console property this project uses, ${property.siteUrl}. ZoiQuest does not visit the website from here.`
                : "Only saved with the project. ZoiQuest does not visit it from here."
            }
          >
            <TextInput type="url" value={site} onChange={setSite} maxLength={2048} placeholder="https://www.example.com/" />
          </Field>
          <Field
            label="Your brand names (optional)"
            hint="Separate them with commas. A search that contains one as a whole word counts as a search for your brand, and its intent is “Navigational” the next time intent is worked out."
          >
            <TextInput value={brands} onChange={setBrands} placeholder="trailco, trail co" />
          </Field>
          <Field label="Main country (optional)" hint="Where your customers search from. New keywords get this country.">
            <CountryChoice value={country} onChange={setCountry} />
          </Field>
          <Field label="Language of the keywords" hint="For keywords you add from now on. The ones you have keep their own language.">
            <Choice value={language} onChange={setLanguage} options={LANGUAGES} />
          </Field>
          <Field label="Category (optional)" hint="A note for yourself, such as the product line.">
            <TextInput value={category} onChange={setCategory} maxLength={120} />
          </Field>
        </div>
        <p className="text-[0.8125rem] text-ink-soft">
          Search Console property: {property ? <span className="font-medium wrap-anywhere text-ink">{property.siteUrl}</span> : "none yet"}.{" "}
          <TextLink href="/search/settings?tab=search-console" inline>
            {property ? "Change it" : "Set it up"}
          </TextLink>
        </p>
        <ActionResult error={save.error} success={save.isSuccess ? "Saved." : null} />
        <Button type="submit" variant="primary" disabled={!name.trim() || save.isPending}>
          {save.isPending ? "Saving…" : "Save the project"}
        </Button>
      </form>
    </Card>
  );
}

function DeleteProject({ project, onDeleted }: { project: Project; onDeleted: () => void }) {
  const { isAdmin } = useOrganization();
  const { select } = useProject();
  const remove = useSearchAction();
  return (
    <Card>
      <CardHeader
        title="Delete this project"
        description="Deletes it with its keywords, lists, groups, topics, page mappings, imports and opportunities. The entries of its history stay. This cannot be undone."
      />
      <div className="border-t border-line px-5 py-4">
        <div className="max-w-md space-y-2">
          <ConfirmByName
            name={project.name}
            action="Delete the project"
            pending={remove.isPending}
            disabledReason={isAdmin ? null : ADMIN_ONLY}
            onConfirm={(typed) =>
              remove.mutate(
                { path: `/projects/${project.id}/delete`, body: { confirmName: typed }, deletes: `/projects/${project.id}` },
                {
                  onSuccess: () => {
                    select(null);
                    onDeleted();
                  },
                },
              )
            }
          />
          <ActionResult error={remove.error} />
        </div>
      </div>
    </Card>
  );
}

function Limits() {
  const settings = useSearchQuery<SearchSettings>("/settings");
  const mb = (bytes: number) => `${(bytes / 1024 / 1024).toFixed(0)} MB`;
  return (
    <SearchView query={settings} label="the limits">
      {({ imports, keywords, discovery, intent, clustering, exports }) => (
        <Card>
          <CardHeader title="Limits and methods" description="How much this ZoiQuest server takes in, and how it works things out. An administrator can change the limits in the API's configuration." />
          <div className="border-t border-line px-5 py-4">
            <Facts className="gap-y-4 [&_dd]:max-w-[80ch]">
              <Fact label="Files you import">
                {imports.formats.map((format) => format.toUpperCase()).join(" or ")}, up to {mb(imports.maxBytes)}, {formatNumber(imports.maxRows)} rows and {formatNumber(imports.maxColumns)} columns. An XLSX file can have up to {formatNumber(imports.xlsxMaxCells)} filled cells. A file you have not imported yet is kept for {formatNumber(imports.stagedHours)} hours.
              </Fact>
              <Fact label="Keywords">
                Up to {formatNumber(keywords.perProject)} in a project, and up to {formatNumber(keywords.perRequest)} added at once.
              </Fact>
              <Fact label="Keyword ideas">Up to {formatNumber(discovery.maxCandidates)} at a time, made from word patterns and from your organization&apos;s own data. No paid keyword service is used.</Fact>
              <Fact label="Search intent">
                Worked out by rules, for {intent.languages.map(languageName).join(", ")} ({intent.algorithm}, rules version {intent.ruleset}). A keyword is “Ambiguous” when its two best intents are less than {intent.ambiguousBelow} apart on a scale from 0 to 1.
              </Fact>
              <Fact label="Keyword groups">
                Made by comparing the words of your keywords ({clustering.algorithm}). They must be at least {clustering.defaultThreshold} similar on a scale from 0 to 1, unless you choose another value. Up to {formatNumber(clustering.maxKeywords)} keywords; with more than {formatNumber(clustering.inlineMax)} the grouping runs in the background.
              </Fact>
              <Fact label="Downloads">Up to {formatNumber(exports.maxRows)} rows, as CSV or XLSX. Formulas are written as plain text, so a spreadsheet never runs them.</Fact>
            </Facts>
          </div>
        </Card>
      )}
    </SearchView>
  );
}
