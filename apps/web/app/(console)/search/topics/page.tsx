import type { Metadata } from "next";
import { TopicsView } from "@/features/search/topics-view";

export const metadata: Metadata = { title: "Topics" };

export default function Page() {
  return <TopicsView />;
}
