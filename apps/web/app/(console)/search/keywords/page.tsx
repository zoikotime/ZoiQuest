import type { Metadata } from "next";
import { KeywordsView } from "@/features/search/keywords-view";

export const metadata: Metadata = { title: "My keywords" };

export default function Page() {
  return <KeywordsView />;
}
