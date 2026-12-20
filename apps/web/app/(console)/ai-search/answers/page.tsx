import type { Metadata } from "next";
import { Suspense } from "react";
import { StatusSkeleton } from "@/components/evidence/states";
import { AnswersView } from "@/features/ai-search/answers/answers-view";

export const metadata: Metadata = { title: "Answers" };

/** The filters are in the address, which is only known in the browser. */
export default function Page() {
  return (
    <Suspense fallback={<StatusSkeleton label="Loading answers" />}>
      <AnswersView />
    </Suspense>
  );
}
