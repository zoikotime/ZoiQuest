"use client";

import { Check as Tick, ChevronDown, FolderOpen, FolderPlus, Settings2 } from "lucide-react";
import Link from "next/link";
import { DropdownMenu } from "radix-ui";
import { useState, useSyncExternalStore, type FormEvent, type ReactNode } from "react";
import { PageHeader } from "@/components/shell/page-header";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Drawer } from "@/components/ui/overlay";
import { useOrganization, useZq } from "@/features/website/hooks";
import { ActionResult } from "@/features/website/ui";
import { formatCount } from "@/lib/format";
import { onProjectChosen, storedProjectId, storeProjectId } from "@/lib/organization";
import type { Project } from "@/lib/search";
import { ProjectContext, useProject, useSearchAction } from "./hooks";
import { Choice, CountryChoice, Details, Field, LANGUAGES, MENU_ITEM, Placeholder, QueryError, TextInput } from "./ui";

/** Loads the organization's research projects and keeps the one chosen in this browser, so it stays the same from page to page. */
export function ProjectProvider({ children }: { children: ReactNode }) {
  const { organization } = useOrganization();
  const projects = useZq<{ items: Project[] }>("/search/projects");
  const stored = useSyncExternalStore(onProjectChosen, () => organization && storedProjectId(organization.id), () => null);
  const items = projects.data?.items ?? [];
  const project = items.find((p) => p.id === stored) ?? items[0] ?? null;
  const select = (id: string | null) => {
    if (organization) storeProjectId(organization.id, id);
  };
  return <ProjectContext.Provider value={{ projects, project, select }}>{children}</ProjectContext.Provider>;
}

/**
 * The header and project choice every Search Intelligence page shares. Pages that work inside a
 * research project show their content once one exists; until then they offer to create one.
 */
export function SearchFrame({
  title,
  description,
  parent,
  actions,
  status,
  needsProject = true,
  figures,
  children,
}: {
  title: string;
  description?: string;
  parent?: boolean;
  /** The page's own actions, the main one last. They act on the project, so they wait until it is known. */
  actions?: ReactNode;
  status?: ReactNode;
  needsProject?: boolean;
  /** The page opens with headline figures, so its placeholder does too. */
  figures?: boolean;
  children: ReactNode;
}) {
  const { project } = useProject();
  return (
    <>
      <PageHeader
        title={title}
        description={description}
        parent={parent}
        status={status}
        actions={
          project ? (
            <>
              <ProjectMenu />
              {actions}
            </>
          ) : undefined
        }
      />
      {needsProject ? <ProjectGate figures={figures}>{children}</ProjectGate> : children}
    </>
  );
}

/** What needs a project, or a form to create the first one. */
export function ProjectGate({ figures, children }: { figures?: boolean; children: ReactNode }) {
  const { projects, select } = useProject();
  if (projects.error) return <QueryError error={projects.error} onRetry={() => void projects.refetch()} />;
  if (projects.isPending || !projects.data) return <Placeholder label="Loading your projects" figures={figures} />;
  if (projects.data.items.length === 0) {
    return (
      <Card>
        <div className="mx-auto max-w-xl px-6 py-8">
          <h2 className="text-lg font-semibold text-ink">Start with a project</h2>
          <p className="mt-1 mb-5 text-ink-soft">
            A project holds the keyword research for one website: its keywords, lists, imports and results. Give it a name to begin. You can change
            everything later.
          </p>
          <ProjectForm onDone={(created) => select(created.id)} />
        </div>
      </Card>
    );
  }
  return <>{children}</>;
}

/** The project in use: switch to another one, start a new one or open its settings. */
export function ProjectMenu() {
  const { projects, project, select } = useProject();
  const [creating, setCreating] = useState(false);
  if (!project) return null;
  return (
    <>
      <DropdownMenu.Root modal={false}>
        {/* The header sizes itself to this button, so a share of its width means nothing: a phone's own width limits it. */}
        <DropdownMenu.Trigger asChild>
          <Button aria-label={`Project: ${project.name}. Change project`} className="max-w-[min(calc(100vw-3rem),20rem)]">
            <FolderOpen className="text-ink-muted" aria-hidden />
            <span className="truncate">{project.name}</span>
            <ChevronDown className="text-ink-muted" aria-hidden />
          </Button>
        </DropdownMenu.Trigger>
        <DropdownMenu.Portal>
          <DropdownMenu.Content
            align="end"
            sideOffset={6}
            collisionPadding={12}
            className="z-50 max-h-(--radix-dropdown-menu-content-available-height) w-72 overflow-y-auto rounded-card border border-line bg-surface p-1 shadow-float"
          >
            <DropdownMenu.Label className="px-2 py-1.5 text-xs font-medium text-ink-muted">Your projects</DropdownMenu.Label>
            <DropdownMenu.RadioGroup value={project.id} onValueChange={select}>
              {(projects.data?.items ?? []).map((p) => (
                <DropdownMenu.RadioItem key={p.id} value={p.id} className={MENU_ITEM}>
                  <span className="flex size-4 shrink-0 items-center justify-center">
                    <DropdownMenu.ItemIndicator>
                      <Tick className="text-cobalt" aria-hidden />
                    </DropdownMenu.ItemIndicator>
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">{p.name}</span>
                    <span className="block text-xs text-ink-muted">{formatCount(p.keywordCount, "keywords")}</span>
                  </span>
                </DropdownMenu.RadioItem>
              ))}
            </DropdownMenu.RadioGroup>
            <DropdownMenu.Separator className="my-1 h-px bg-line" />
            <DropdownMenu.Item className={MENU_ITEM} onSelect={() => setCreating(true)}>
              <FolderPlus className="text-ink-muted" aria-hidden /> New project
            </DropdownMenu.Item>
            <DropdownMenu.Item className={MENU_ITEM} asChild>
              <Link href="/search/settings">
                <Settings2 className="text-ink-muted" aria-hidden /> Project settings
              </Link>
            </DropdownMenu.Item>
          </DropdownMenu.Content>
        </DropdownMenu.Portal>
      </DropdownMenu.Root>
      <Drawer
        open={creating}
        onOpenChange={setCreating}
        title="New project"
        description="A project holds the keyword research for one website or product line."
      >
        <ProjectForm
          onDone={(created) => {
            select(created.id);
            setCreating(false);
          }}
        />
      </Drawer>
    </>
  );
}

export const splitTerms = (value: string) =>
  value
    .split(/[,\n]/)
    .map((t) => t.trim())
    .filter(Boolean);

/** Creates a research project. Only the name is needed; every field can be changed later in Settings. */
export function ProjectForm({ onDone }: { onDone: (project: Project) => void }) {
  const { organization } = useOrganization();
  const create = useSearchAction<Project>();
  const [name, setName] = useState("");
  const [language, setLanguage] = useState("en");
  const [country, setCountry] = useState("");
  const [category, setCategory] = useState("");
  const [brands, setBrands] = useState("");
  const [site, setSite] = useState("");
  const submit = (event: FormEvent) => {
    event.preventDefault();
    create.mutate(
      {
        path: "/projects",
        body: {
          name: name.trim(),
          language,
          country: country || null,
          category: category.trim() || null,
          brandTerms: splitTerms(brands),
          siteUrl: site.trim() || null,
        },
      },
      { onSuccess: onDone },
    );
  };
  return (
    <form onSubmit={submit} className="space-y-4" aria-label="New project">
      <Field label="Project name" hint="For example your website, or the product line you are researching.">
        <TextInput required maxLength={120} value={name} onChange={setName} placeholder="My online shop" autoComplete="off" />
      </Field>
      <Field label="Your website (optional)" hint="Only saved with the project. ZoiQuest does not visit it from here.">
        <TextInput type="url" value={site} onChange={setSite} maxLength={2048} placeholder="https://www.example.com/" />
      </Field>
      <Field label="Main country (optional)" hint="Where your customers search from.">
        <CountryChoice value={country} onChange={setCountry} />
      </Field>
      <Details summary="More options">
        <div className="space-y-4 rounded-md border border-line p-4">
          <Field label="Language of the keywords" hint="Search intent and question ideas work in English only for now. In other languages they are left out, never guessed.">
            <Choice value={language} onChange={setLanguage} options={LANGUAGES} />
          </Field>
          <Field label="Your brand names (optional)" hint="Separate them with commas. Searches that contain one count as searches for your brand.">
            <TextInput value={brands} onChange={setBrands} placeholder="trailco, trail co" />
          </Field>
          <Field label="Category (optional)" hint="A note for yourself, such as the product line.">
            <TextInput value={category} onChange={setCategory} maxLength={120} placeholder="Outdoor footwear" />
          </Field>
        </div>
      </Details>
      <ActionResult error={create.error} />
      <Button type="submit" variant="primary" disabled={!organization || !name.trim() || create.isPending}>
        {create.isPending ? "Creating…" : "Create project"}
      </Button>
    </form>
  );
}
