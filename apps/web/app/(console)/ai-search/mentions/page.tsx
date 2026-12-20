import type { Metadata } from "next";
import { MentionsView } from "@/features/ai-search/answers/analysis-view";

export const metadata: Metadata = { title: "Mentions" };

export default function Page() {
  return <MentionsView />;
}
