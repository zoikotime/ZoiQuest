import { describe, expect, it } from "vitest";
import { activityText, inBackground, isChecking } from "@/lib/search";
import { waitingText } from "@/lib/waiting";

describe("what work in the background waits for", () => {
  it("says whose work needs the memory now, in the same words for both parts", () => {
    expect(waitingText("search", { waitingFor: "memory", busyModules: ["website"] })).toBe("Waiting for memory: a website analysis is running. This starts by itself.");
    expect(waitingText("website", { waitingFor: "memory", busyModules: ["search"] })).toBe("Waiting for memory: a Search task is running. This starts by itself.");
  });

  it("says that work already begun goes on", () => {
    expect(waitingText("website", { waitingFor: "memory", busyModules: ["search"] }, true)).toBe("Waiting for memory: a Search task is running. This goes on by itself.");
  });

  it("names several, one it does not know, and none", () => {
    expect(waitingText("search", { waitingFor: "memory", busyModules: ["trial", "website"] })).toBe("Waiting for memory: other work and a website analysis are running. This starts by itself.");
    expect(waitingText("search", { waitingFor: "memory", busyModules: [] })).toBe("Waiting for free memory. This starts by itself.");
    expect(waitingText("search", { waitingFor: "memory", busyModules: ["search"] })).toBe("Waiting for free memory. This starts by itself.");
  });

  it("says when its worker is not running", () => {
    expect(waitingText("search", { waitingFor: "worker", busyModules: [] })).toBe("The Search worker is not running at the moment. This starts by itself once it is.");
    expect(waitingText("website", { waitingFor: "worker", busyModules: [] }, true)).toBe("The website worker is not running at the moment. This goes on by itself once it is.");
  });

  it("says that other work goes first", () => {
    expect(waitingText("search", { waitingFor: "queue", busyModules: [] })).toBe("This starts in a moment, or as soon as the work before it is done.");
  });

  it("says nothing about work that does not wait", () => {
    for (const work of [null, undefined, {}]) expect(waitingText("search", work)).toBeNull();
  });
});

describe("files the worker prepares", () => {
  it("follows a file while it is read or imported", () => {
    expect(["reading", "importing"].map((status) => inBackground({ status }))).toEqual([true, true]);
    expect(["staged", "committed", "failed", "cancelled", "expired"].some((status) => inBackground({ status }))).toBe(false);
  });

  it("tells a check under way from its result", () => {
    const run = { id: "r", status: "queued" as const, attempts: 0, queuedAt: "2026-12-30T10:00:00+00:00", startedAt: null, note: null };
    expect(isChecking({ checking: true, run })).toBe(true);
    expect(isChecking(undefined)).toBe(false);
    const result = { rows: 2, validRows: 2, invalidRows: 0, duplicateRows: 0, keywordsInFile: 2, existingKeywords: 0, newKeywords: 2, metricValues: {}, performanceRows: 0, warnings: [], invalid: [] };
    expect(isChecking(result)).toBe(false);
  });
});

describe("stopped work in the history", () => {
  it("says what was stopped and what is kept", () => {
    const said = (action: string) => activityText({ action, detail: { runId: "r" } });
    expect(said("search.import.stopped")).toBe("Import stopped; nothing from the file was saved");
    expect(said("search.clustering.stopped")).toBe("Grouping keywords stopped; the groups are as they were");
    expect(said("search.gsc.sync_stopped")).toBe("Search Console sync stopped; the days already read are kept");
  });
});
