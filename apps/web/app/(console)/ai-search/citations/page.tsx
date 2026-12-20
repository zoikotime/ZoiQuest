import type { Metadata } from "next";
import { CitationsView } from "@/features/ai-search/answers/analysis-view";

export const metadata: Metadata = { title: "Citations" };

export default function Page() {
  return <CitationsView />;
}
