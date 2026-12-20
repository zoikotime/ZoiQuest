import { analysisSchema, answerResponseSchema, answersSchema, type AnswerQuery } from "@/lib/answers";
import type { Scope } from "@/lib/scope";
import { previewScope, simulateDelay, type PreviewState } from "@/lib/service";
import { mockAnalysis, mockAnswer, mockAnswers } from "@/mocks/ai-answers";

/** The only place that knows where answers come from. FastAPI connects here. */
export const answersFetcher = (query: AnswerQuery) => async (scope: Scope, preview: PreviewState, signal?: AbortSignal) => {
  await simulateDelay(preview, signal);
  return answersSchema.parse(mockAnswers(previewScope(scope, preview), query));
};

export const answerFetcher = (id: string) => async (scope: Scope, preview: PreviewState, signal?: AbortSignal) => {
  await simulateDelay(preview, signal);
  return answerResponseSchema.parse(mockAnswer(previewScope(scope, preview), id));
};

export async function fetchAnalysis(scope: Scope, preview: PreviewState, signal?: AbortSignal) {
  await simulateDelay(preview, signal);
  return analysisSchema.parse(mockAnalysis(previewScope(scope, preview)));
}
