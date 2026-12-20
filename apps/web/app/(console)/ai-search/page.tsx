import type { Metadata } from "next";
import { AiSearchView } from "@/features/ai-search/ai-search-view";

export const metadata: Metadata = { title: "AI Search Intelligence" };

export default function Page() {
  return <AiSearchView />;
}
