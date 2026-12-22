import type { Metadata } from "next";
import { CrawlView } from "@/features/website/crawl-view";

export const metadata: Metadata = { title: "Website analysis" };

export default async function Page({ params }: { params: Promise<{ siteId: string; crawlId: string }> }) {
  const { siteId, crawlId } = await params;
  return <CrawlView siteId={siteId} crawlId={crawlId} />;
}
