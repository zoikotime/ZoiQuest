import { comparisonsSchema, type CompareWith } from "@/lib/comparison";
import type { Scope } from "@/lib/scope";
import { previewScope, simulateDelay, type PreviewState } from "@/lib/service";
import { mockComparisons } from "@/mocks/comparison";

export const comparisonFetcher = (compareWith: CompareWith) => async (scope: Scope, preview: PreviewState, signal?: AbortSignal) => {
  await simulateDelay(preview, signal);
  return comparisonsSchema.parse(mockComparisons(previewScope(scope, preview), compareWith));
};
