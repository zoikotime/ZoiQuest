"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";
import { createContext, useContext, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useOrganization, useZq, type ZqResult } from "@/features/website/hooks";
import { aboutDeleted, download, exportName, type Project } from "@/lib/search";
import { api, query } from "@/lib/website";

// The research project the Search pages show is kept in this browser, so it stays the same from page
// to page and after a reload. It is only a choice of view: the API checks access on every request.
const STORAGE_KEY = "zq.search.project";
const CHANGED = "zq-search-project";

function subscribe(onChange: () => void) {
  window.addEventListener("storage", onChange);
  window.addEventListener(CHANGED, onChange);
  return () => {
    window.removeEventListener("storage", onChange);
    window.removeEventListener(CHANGED, onChange);
  };
}

export function useStoredProjectId() {
  return useSyncExternalStore(
    subscribe,
    () => window.localStorage.getItem(STORAGE_KEY),
    () => null,
  );
}

export function storeProjectId(id: string | null) {
  if (id) window.localStorage.setItem(STORAGE_KEY, id);
  else window.localStorage.removeItem(STORAGE_KEY);
  window.dispatchEvent(new Event(CHANGED));
}

export interface ProjectState {
  projects: ZqResult<{ items: Project[] }>;
  /** The chosen project, the organization's first one when none was chosen, or null without any. */
  project: Project | null;
  select: (id: string | null) => void;
}

export const ProjectContext = createContext<ProjectState | null>(null);

export function useProject(): ProjectState {
  const state = useContext(ProjectContext);
  if (!state) throw new Error("useProject must be used inside the Search layout");
  return state;
}

/** Reads a path of the current project, such as /keywords. Null waits. `poll` re-reads every few seconds while it returns true. */
export function useProjectQuery<T>(path: string | null, poll?: (data: T) => boolean) {
  const { project } = useProject();
  return useZq<T>(project && path !== null ? `/search/projects/${project.id}${path}` : null, poll);
}

/**
 * Keeps a list on screen while a changed filter, order or page is read, instead of blinking to a loading
 * state. `stale` says the rows shown are still the ones from before, and `before` keeps the last ones
 * read when the change could not be. Another project's rows are never kept.
 */
export function useSteady<T>(query: ZqResult<T>): ZqResult<T> & { stale: boolean; before: T | undefined } {
  const { project } = useProject();
  const [last, setLast] = useState<{ project: string | undefined; data: T } | null>(null);
  if (query.data !== undefined && (last?.data !== query.data || last.project !== project?.id)) setLast({ project: project?.id, data: query.data });
  const before = last !== null && last.project === project?.id ? last.data : undefined;
  const stale = query.data === undefined && !query.error && before !== undefined;
  return { ...query, data: stale ? before : query.data, isPending: query.isPending && !stale, stale, before };
}

/** The page of a list the API reads with cursors. Whatever the list shows (`key`) changing starts it at the first page. */
export function usePages(key: string) {
  const [at, setAt] = useState<{ key: string; cursors: string[] }>({ key, cursors: [] });
  const cursors = at.key === key ? at.cursors : [];
  return {
    cursor: cursors.at(-1) ?? null,
    page: cursors.length + 1,
    next: (value: string) => setAt({ key, cursors: [...cursors, value] }),
    previous: () => setAt({ key, cursors: cursors.slice(0, -1) }),
  };
}

/** Reads an organization-wide Search path, such as /gsc. */
export function useSearchQuery<T>(path: string | null, poll?: (data: T) => boolean) {
  return useZq<T>(path === null ? null : `/search${path}`, poll);
}

/**
 * The filters, order and tab a page shows, kept in its address: a reload, a link and the browser's back
 * button bring them back. A null or empty value takes its part out of the address.
 *
 * Next.js passes a changed address on a moment later, in which a clicked tab or option would jump back to
 * the old one. Until it does, the page shows what was asked for.
 */
export function useAddress() {
  const address = useSearchParams().toString();
  const [asked, setAsked] = useState<{ over: string; address: string } | null>(null);
  const waiting = asked !== null && asked.over === address;
  if (asked !== null && !waiting) setAsked(null);
  const params = new URLSearchParams(waiting ? asked.address : address);
  const set = (changes: Record<string, string | null | undefined>) => {
    const next = new URLSearchParams(window.location.search);
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    const text = next.toString();
    setAsked({ over: address, address: text });
    window.history.replaceState(null, "", `${window.location.pathname}${text ? `?${text}` : ""}`);
  };
  return { get: (key: string) => params.get(key), set };
}

export interface Action<Body> {
  /** Below /search, such as /projects/{id}/keywords. */
  path: string;
  body?: Body;
  method?: "POST" | "DELETE";
  /**
   * What this deletes, such as /projects/{id}/keywords/{id}. The open page does not read it, or a list
   * filtered by it, again: the answer, "Not found", would replace the part that is about to close.
   */
  deletes?: string;
}

/**
 * Changes something through the API, then re-reads everything the organization's pages show. What `mutate`
 * is given as `onSuccess` follows once that is done, also when the re-read took away the part of the page
 * that asked, such as a file that is no longer waiting. It does not follow someone who has moved on meanwhile.
 */
export function useSearchAction<Result = unknown, Body = unknown>() {
  const { organization } = useOrganization();
  const client = useQueryClient();
  const shown = useRef(false);
  useEffect(() => {
    shown.current = true;
    return () => {
      shown.current = false;
    };
  }, []);
  const action = useMutation<Result, Error, Action<Body> & { then?: (result: Result) => void }>({
    mutationFn: ({ path, body, method = "POST" }) => {
      const full = `/orgs/${organization!.id}/search${path}`;
      return method === "DELETE" ? api.delete<Result>(full) : api.post<Result>(full, body ?? {});
    },
    onSuccess: async (result, { deletes, then }) => {
      const asked = shown.current;
      const page = window.location.pathname;
      const queryKey = ["zq", organization?.id];
      const gone = (query: { queryKey: readonly unknown[] }) => deletes !== undefined && aboutDeleted(String(query.queryKey[2]), deletes);
      void client.invalidateQueries({ queryKey, predicate: gone, refetchType: "none" });
      await client.invalidateQueries({ queryKey, predicate: (query) => !gone(query) });
      if (asked && window.location.pathname === page) then?.(result);
    },
  });
  return {
    ...action,
    mutate: (variables: Action<Body>, after: { onSuccess?: (result: Result) => void } = {}) => action.mutate({ ...variables, then: after.onSuccess }),
  };
}

/** The path of the current project below /search. */
export function useProjectPath() {
  const { project } = useProject();
  return (path: string) => `/projects/${project!.id}${path}`;
}

/**
 * Downloads an export of the current project. The API checks access, writes only stored results and
 * neutralizes spreadsheet formulas; the file is saved under the project's name, the kind and the date.
 */
export function useExport() {
  const { organization } = useOrganization();
  const { project } = useProject();
  const [error, setError] = useState<Error | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  /** `as` names the file after part of the project, such as one of its lists. */
  const save = (kind: string, format: "csv" | "xlsx", params: Record<string, string | number | boolean | null | undefined> = {}, as?: { name: string; kind: string }) => {
    if (!organization || !project) return;
    setError(null);
    setPending(`${kind}.${format}`);
    download(`/orgs/${organization.id}/search/projects/${project.id}/exports/${kind}${query({ format, ...params })}`, exportName(as ? { name: `${project.name} ${as.name}` } : project, as?.kind ?? kind, format))
      .catch(setError)
      .finally(() => setPending(null));
  };
  return { save, error, pending };
}
