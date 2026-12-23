import type { Metadata } from "next";
import { HistoryView } from "@/features/website/audit-view";

export const metadata: Metadata = { title: "Crawl history" };

export default async function Page({ params }: { params: Promise<{ siteId: string; crawlId: string }> }) {
  const { siteId, crawlId } = await params;
  return <HistoryView siteId={siteId} crawlId={crawlId} />;
}
