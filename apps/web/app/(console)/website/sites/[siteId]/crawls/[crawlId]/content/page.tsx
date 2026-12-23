import type { Metadata } from "next";
import { ContentView } from "@/features/website/content-view";

export const metadata: Metadata = { title: "Content intelligence" };

export default async function Page({ params }: { params: Promise<{ siteId: string; crawlId: string }> }) {
  const { siteId, crawlId } = await params;
  return <ContentView siteId={siteId} crawlId={crawlId} />;
}
