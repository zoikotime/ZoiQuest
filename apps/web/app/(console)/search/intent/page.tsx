import type { Metadata } from "next";
import { IntentView } from "@/features/search/intent-view";

export const metadata: Metadata = { title: "Search intent" };

export default function Page() {
  return <IntentView />;
}
