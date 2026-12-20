import type { Scope } from "@/lib/scope";
import { previewScope, simulateDelay, type PreviewState } from "@/lib/service";
import { mockOverview } from "@/mocks/overview";
import { overviewSchema, type Overview } from "./schema";

/** The only place that knows where core overview data comes from. FastAPI connects here. */
export async function fetchOverview(scope: Scope, preview: PreviewState, signal?: AbortSignal): Promise<Overview> {
  await simulateDelay(preview, signal);
  return overviewSchema.parse(mockOverview(previewScope(scope, preview)));
}
