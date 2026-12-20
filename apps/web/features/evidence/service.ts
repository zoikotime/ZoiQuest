import { evidenceListSchema, evidenceResponseSchema } from "@/lib/evidence";
import type { Scope } from "@/lib/scope";
import { previewScope, simulateDelay, type PreviewState } from "@/lib/service";
import { mockEvidence, mockEvidenceList } from "@/mocks/evidence";

/** The only place that knows where evidence comes from. FastAPI connects here. */
export const evidenceFetcher = (id: string) => async (scope: Scope, preview: PreviewState, signal?: AbortSignal) => {
  await simulateDelay(preview, signal);
  return evidenceResponseSchema.parse(mockEvidence(previewScope(scope, preview), id));
};

export async function fetchEvidenceList(scope: Scope, preview: PreviewState, signal?: AbortSignal) {
  await simulateDelay(preview, signal);
  return evidenceListSchema.parse(mockEvidenceList(previewScope(scope, preview)));
}
