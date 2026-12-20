import type { Scope } from "@/lib/scope";
import { previewScope, simulateDelay, type PreviewState } from "@/lib/service";
import { mockAiSearch } from "@/mocks/ai-search";
import { aiSearchSchema, type AiSearch } from "./schema";

/** The only place that knows where AI Search data comes from. FastAPI connects here. */
export async function fetchAiSearch(scope: Scope, preview: PreviewState, signal?: AbortSignal): Promise<AiSearch> {
  await simulateDelay(preview, signal);
  return aiSearchSchema.parse(mockAiSearch(previewScope(scope, preview)));
}
