// Which of a person's organizations the console shows, and which Search project in each. Both are only a
// choice of view, kept in this browser: the API checks access on every request.

const ORGANIZATION = "zq.organization";
const PROJECT = "zq.search.project";
const PROJECT_CHANGED = "zq-search-project";

/** Where a browser refuses storage, a choice is not remembered, and nothing fails. */
function stored<T>(access: () => T): T | null {
  try {
    return access();
  } catch {
    return null;
  }
}

/** The chosen organization, or the first one when none was chosen or it is no longer the person's. */
export function chosenOrganization<T extends { id: string }>(organizations: T[], chosen: string | null): T | null {
  return organizations.find((organization) => organization.id === chosen) ?? organizations[0] ?? null;
}

/** This tab's organization. A new tab has none yet and takes the last one chosen in any tab. */
export function storedOrganizationId(): string | null {
  return stored(() => window.sessionStorage.getItem(ORGANIZATION) ?? window.localStorage.getItem(ORGANIZATION));
}

/** Keeps the organization a tab shows, so choosing another one in another tab does not move this one. */
export function keepOrganization(id: string) {
  stored(() => window.sessionStorage.setItem(ORGANIZATION, id));
}

/** Changes the organization of this tab and of later ones. The Overview is loaded afresh: nothing of the one before stays. */
export function switchOrganization(id: string) {
  keepOrganization(id);
  stored(() => window.localStorage.setItem(ORGANIZATION, id));
  // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- the router would keep what the pages hold
  window.location.assign("/overview");
}

/** A page brought back by the browser's back button is as it was left, while its tab may have changed organization since. */
export function onPageShown(changed: () => void) {
  window.addEventListener("pageshow", changed);
  return () => window.removeEventListener("pageshow", changed);
}

const projectOf = (organizationId: string) => `${PROJECT}.${organizationId}`;

/** The project chosen in an organization. The key without one is from before organizations could be changed. */
export function storedProjectId(organizationId: string): string | null {
  return stored(() => window.localStorage.getItem(projectOf(organizationId)) ?? window.localStorage.getItem(PROJECT));
}

export function storeProjectId(organizationId: string, id: string | null) {
  for (const key of [projectOf(organizationId), PROJECT]) {
    stored(() => (id ? window.localStorage.setItem(key, id) : window.localStorage.removeItem(key)));
  }
  window.dispatchEvent(new Event(PROJECT_CHANGED));
}

/** Tells when a project was chosen, in this tab or in another one. */
export function onProjectChosen(changed: () => void) {
  window.addEventListener("storage", changed);
  window.addEventListener(PROJECT_CHANGED, changed);
  return () => {
    window.removeEventListener("storage", changed);
    window.removeEventListener(PROJECT_CHANGED, changed);
  };
}
