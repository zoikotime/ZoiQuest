import type { Metadata } from "next";
import { HistoryView } from "@/features/search/history-view";

export const metadata: Metadata = { title: "History" };

export default function Page() {
  return <HistoryView />;
}
