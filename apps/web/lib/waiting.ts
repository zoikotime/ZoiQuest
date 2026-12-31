/** Why work in the background does not go on at the moment, as the API gives it. */
export interface Waiting {
  /**
   * worker: none of its workers is running. memory: other work has the computer's memory now, and the
   * parts of ZoiQuest take turns. queue: a worker takes it as soon as it is free.
   */
  waitingFor: "worker" | "memory" | "queue";
  /** The parts whose work is running meanwhile, such as website. */
  busyModules: string[];
}

export type BackgroundPart = "website" | "search";
const WORKER: Record<BackgroundPart, string> = { website: "website worker", search: "Search worker" };
const WORK: Record<string, string> = { website: "a website analysis", search: "a Search task" };

/** What a part's work waits for, in words for whoever waits for it; null when it does not wait. `begun`: it was under way before. */
export function waitingText(part: BackgroundPart, work: Partial<Waiting> | null | undefined, begun = false): string | null {
  const then = `This ${begun ? "goes on" : "starts"}`;
  switch (work?.waitingFor) {
    case "worker":
      return `The ${WORKER[part]} is not running at the moment. ${then} by itself once it is.`;
    case "memory": {
      const busy = (work.busyModules ?? []).filter((other) => other !== part).map((other) => WORK[other] ?? "other work");
      if (busy.length === 0) return `Waiting for free memory. ${then} by itself.`;
      return `Waiting for memory: ${busy.join(" and ")} ${busy.length > 1 ? "are" : "is"} running. ${then} by itself.`;
    }
    case "queue":
      return `${then} in a moment, or as soon as the work before it is done.`;
    default:
      return null;
  }
}
