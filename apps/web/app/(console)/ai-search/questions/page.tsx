import type { Metadata } from "next";
import { QuestionsView } from "@/features/ai-search/answers/analysis-view";

export const metadata: Metadata = { title: "Questions" };

export default function Page() {
  return <QuestionsView />;
}
