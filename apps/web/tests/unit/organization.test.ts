import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { chosenOrganization, keepOrganization, storedOrganizationId, storedProjectId, storeProjectId, switchOrganization } from "@/lib/organization";
import { awaitsResults, latestFirst, type SiteOverview } from "@/lib/website";

const NORTH = { id: "north", name: "North", role: "admin" as const };
const SOUTH = { id: "south", name: "South", role: "member" as const };

function storage() {
  const values = new Map<string, string>();
  return {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => void values.set(key, value),
    removeItem: (key: string) => void values.delete(key),
  };
}

/** The browser's tabs: each with a session storage of its own, all with one local storage. */
let shared = storage();
const newTab = () => ({ sessionStorage: storage(), localStorage: shared, location: { assign: vi.fn() }, dispatchEvent: vi.fn() });
const inTab = (tab: ReturnType<typeof newTab>) => vi.stubGlobal("window", tab);

beforeEach(() => {
  shared = storage();
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the organization shown", () => {
  it("is the chosen one, or the first when none was chosen or it is no longer theirs", () => {
    expect(chosenOrganization([NORTH, SOUTH], "south")).toBe(SOUTH);
    expect(chosenOrganization([NORTH, SOUTH], null)).toBe(NORTH);
    expect(chosenOrganization([NORTH, SOUTH], "somebody-elses")).toBe(NORTH);
    expect(chosenOrganization([], "north")).toBeNull();
  });

  it("stays the same in a tab when another tab changes it, and a new tab opens in the last one chosen", () => {
    const first = newTab();
    inTab(first);
    expect(storedOrganizationId()).toBeNull();
    keepOrganization(NORTH.id);
    const second = newTab();
    inTab(second);
    switchOrganization(SOUTH.id);
    expect(storedOrganizationId()).toBe(SOUTH.id);
    inTab(first);
    expect(storedOrganizationId()).toBe(NORTH.id);
    inTab(newTab());
    expect(storedOrganizationId()).toBe(SOUTH.id);
  });

  it("is not chosen for later tabs by only being shown", () => {
    inTab(newTab());
    keepOrganization(NORTH.id);
    inTab(newTab());
    expect(storedOrganizationId()).toBeNull();
  });

  it("is changed by loading the Overview afresh, so nothing of the one before stays on screen", () => {
    const tab = newTab();
    inTab(tab);
    switchOrganization(SOUTH.id);
    expect(tab.location.assign).toHaveBeenCalledExactlyOnceWith("/overview");
  });

  it("is the first one in a browser that refuses storage, without a failure", () => {
    const refuse = () => {
      throw new DOMException("Access is denied for this document.", "SecurityError");
    };
    const tab = { ...newTab(), sessionStorage: { getItem: refuse, setItem: refuse }, localStorage: { getItem: refuse, setItem: refuse, removeItem: refuse } };
    vi.stubGlobal("window", tab);
    expect(storedOrganizationId()).toBeNull();
    expect(() => keepOrganization(NORTH.id)).not.toThrow();
    expect(storedProjectId(NORTH.id)).toBeNull();
    expect(() => storeProjectId(NORTH.id, "project")).not.toThrow();
  });
});

describe("the research project shown", () => {
  it("is remembered for each organization, so one chosen elsewhere does not change it", () => {
    inTab(newTab());
    storeProjectId(NORTH.id, "north-project");
    storeProjectId(SOUTH.id, "south-project");
    expect(storedProjectId(NORTH.id)).toBe("north-project");
    expect(storedProjectId(SOUTH.id)).toBe("south-project");
  });

  it("is the one chosen before organizations could be changed, until another is chosen", () => {
    inTab(newTab());
    shared.setItem("zq.search.project", "chosen-earlier");
    expect(storedProjectId(NORTH.id)).toBe("chosen-earlier");
    storeProjectId(NORTH.id, "chosen-now");
    expect(storedProjectId(NORTH.id)).toBe("chosen-now");
  });

  it("is forgotten once it is deleted", () => {
    inTab(newTab());
    storeProjectId(NORTH.id, "north-project");
    storeProjectId(NORTH.id, null);
    expect(storedProjectId(NORTH.id)).toBeNull();
  });
});

describe("the Overview's websites", () => {
  const site = (id: string, added: string, crawl: { createdAt: string; finishedAt: string | null } | null) =>
    ({ site: { id, createdAt: added }, latestCrawl: crawl, latestChecked: null }) as unknown as SiteOverview;

  it("are the ones added or analysed last, first", () => {
    const sites = [
      site("old", "2026-12-01T10:00:00Z", { createdAt: "2026-12-02T10:00:00Z", finishedAt: "2026-12-02T10:20:00Z" }),
      site("running", "2026-12-03T10:00:00Z", { createdAt: "2026-12-20T09:00:00Z", finishedAt: null }),
      // The API states times with an offset, so they are compared as times and not as text.
      site("latest", "2026-12-04T10:00:00Z", { createdAt: "2026-12-20T14:00:00+05:30", finishedAt: "2026-12-20T15:00:00+05:30" }),
      site("just added", "2026-12-20T09:45:00Z", null),
    ];
    expect(latestFirst(sites).map((s) => s.site.id)).toEqual(["just added", "latest", "running", "old"]);
    expect(sites[0].site.id).toBe("old");
  });

  it("are read again while a crawl runs, and after it until its results are there", () => {
    const now = Date.parse("2026-12-20T12:00:00Z");
    const crawled = (status: string, finishedAt: string | null, checked: string | null) =>
      ({ latestCrawl: { id: "latest", status, finishedAt }, latestChecked: checked && { crawlId: checked } }) as unknown as SiteOverview;
    expect(awaitsResults(crawled("running", null, "earlier"), now)).toBe(true);
    // The results come a moment after the crawl's end, or minutes later when its worker waits for its turn.
    expect(awaitsResults(crawled("completed", "2026-12-20T11:59:58Z", null), now)).toBe(true);
    expect(awaitsResults(crawled("completed", "2026-12-20T17:24:00+05:30", "earlier"), now)).toBe(true);
    expect(awaitsResults(crawled("completed", "2026-12-20T11:59:58Z", "latest"), now)).toBe(false);
    // Results that never come are not waited for without end.
    expect(awaitsResults(crawled("failed", "2026-12-20T11:30:00Z", null), now)).toBe(false);
    expect(awaitsResults(site("just added", "2026-12-20T11:59:00Z", null), now)).toBe(false);
  });
});
