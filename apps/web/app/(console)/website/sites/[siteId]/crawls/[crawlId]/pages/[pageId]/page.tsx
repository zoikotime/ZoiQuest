import type { Metadata } from "next";
import { PageView } from "@/features/website/pages-view";

export const metadata: Metadata = { title: "Page" };

export default async function Page({ params }: { params: Promise<{ siteId: string; crawlId: string; pageId: string }> }) {
  const { siteId, crawlId, pageId } = await params;
  return <PageView siteId={siteId} crawlId={crawlId} pageId={pageId} />;
}
