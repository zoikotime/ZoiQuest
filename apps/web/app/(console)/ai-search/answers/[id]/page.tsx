import type { Metadata } from "next";
import { AnswerView } from "@/features/ai-search/answers/answer-view";

export const metadata: Metadata = { title: "Answer" };

/** Whether the answer exists, and may be seen, is decided by the service. */
export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <AnswerView id={id} />;
}
